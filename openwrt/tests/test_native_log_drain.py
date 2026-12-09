"""Execute native log service definitions and drain isolated FIFO channels.

The FIFOs model spool read/EOF. This does not claim hardware CP reset acceptance.
"""
import os
from pathlib import Path
import shlex
import subprocess
import tempfile
import time
import unittest

TOP = next(p for p in Path(__file__).resolve().parents if (p/'installer').is_dir())
E5 = (TOP/'openwrt/luci-app-t551m').is_dir()
SERVICE = 'e5-modem-log' if E5 else 'mu300-modem-log'
SOURCE = TOP/('openwrt/overlay/etc/init.d/' if E5 else 'devices/u30pro/overlay/etc/init.d/')/SERVICE


def instances():
    stub = '''
procd_open_instance() { printf 'instance %s\n' "$1"; }
procd_set_param() { printf 'param'; printf ' %s' "$@"; printf '\n'; }
procd_close_instance() { echo end; }
'''
    result = subprocess.run(['sh','-ec',stub+SOURCE.read_text()+'\nstart_service'],
                            capture_output=True,text=True,check=True)
    rows = {}
    for line in result.stdout.splitlines():
        fields = shlex.split(line)
        if fields[0] == 'instance':
            current = rows[fields[1]] = {}
        elif fields[0] == 'param':
            current[fields[1]] = fields[2:]
    return rows


class NativeLogs(unittest.TestCase):
    def test_actual_service_dispatch_and_restart_contract(self):
        rows = instances()
        self.assertEqual(set(rows), {'slog_nr','slog_phy'})
        for name, row in rows.items():
            self.assertEqual(row['command'], ['/bin/dd','if=/dev/'+name,'of=/dev/null','bs=4096'])
            self.assertEqual(row['respawn'], ['3600','2','0'])
        text = '\n'.join(line for line in SOURCE.read_text().splitlines() if not line.lstrip().startswith('#'))
        self.assertIn('USE_PROCD=1', text)
        self.assertIn('STOP=08', text)
        for unwanted in ('while ', 'mknod ', 'stty_nr', 'AT+', 'sleep '):
            self.assertNotIn(unwanted, text)

    def test_concurrent_blocking_drain_eof_restart_and_stop(self):
        rows = instances()
        with tempfile.TemporaryDirectory() as directory:
            paths = {name:Path(directory)/name for name in rows}
            for path in paths.values(): os.mkfifo(path)
            # Reuse the real command argv, substituting only the input device
            # with our FIFO. No host or physical modem nodes are accessed.
            for cycle in range(6):
                readers = {}
                writers = {}
                try:
                    for name, row in rows.items():
                        command = [arg if not arg.startswith('if=') else 'if='+str(paths[name])
                                   for arg in row['command']]
                        readers[name] = subprocess.Popen(command,stderr=subprocess.PIPE)
                        writers[name] = os.open(paths[name], os.O_WRONLY)
                    # Each channel exceeds normal pipe capacity. A dead reader
                    # would block this writer; the outer test runner has a limit.
                    payload = bytes(range(256))*4096
                    for fd in writers.values():
                        for offset in range(0,len(payload),4096): os.write(fd,payload[offset:offset+4096])
                    before = {n:Path('/proc/%d/stat'%p.pid).read_text().split()[13:15] for n,p in readers.items()}
                    time.sleep(.08)
                    for name, process in readers.items():
                        after = Path('/proc/%d/stat'%process.pid).read_text().split()[13:15]
                        self.assertLessEqual(sum(map(int,after))-sum(map(int,before[name])),1)
                        self.assertIsNone(process.poll())
                    if cycle % 2:
                        for process in readers.values(): process.terminate()
                    for fd in writers.values(): os.close(fd)
                    writers.clear()
                    for process in readers.values():
                        _, error = process.communicate(timeout=3)
                        self.assertEqual(process.returncode, -15 if cycle % 2 else 0, error)
                finally:
                    for fd in writers.values(): os.close(fd)
                    for process in readers.values():
                        if process.poll() is None: process.kill(); process.wait()

    def test_full_image_and_shutdown_delivery(self):
        if E5:
            build = (TOP/'openwrt/build-rootfs.sh').read_text()
            self.assertIn('e5-modemd e5-modem-log', build)
            self.assertIn('K08e5-modem-log',build)
            self.assertIn('chmod 0755 $R/etc/init.d/e5-modem-log',build)
            # Execute the incremental prepare path's actual link block against
            # an old base without rc.d, then refresh its existing links.
            import ast
            prepare = TOP/'devices/m8/prepare-root.py'
            tree = ast.parse(prepare.read_text())
            block = next(node for node in ast.walk(tree) if isinstance(node,ast.For)
                         and isinstance(node.iter,ast.Tuple)
                         and any(isinstance(v,ast.Constant) and v.value=='S23e5-modem-log' for v in node.iter.elts))
            code = compile(ast.Module(body=[block],type_ignores=[]),str(prepare),'exec')
            with tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                for iteration in range(2):
                    exec(code,{'root':root})
                    for name in ('S23e5-modem-log','K08e5-modem-log'):
                        self.assertEqual(os.readlink(root/'etc/rc.d'/name),'../init.d/e5-modem-log')
            unit = (TOP/'rootfs/overlay/etc/systemd/system/e5-modem-log@.service').read_text()
            self.assertIn('ExecStart=/bin/dd if=/dev/%i of=/dev/null bs=4096',unit)
            for source in ('rootfs/configure-rootfs.sh','rootfs/device-finalize.sh'):
                for channel in ('slog_nr','slog_phy'):
                    self.assertIn('e5-modem-log@'+channel,(TOP/source).read_text())
        else:
            build = (TOP/'tools/u30pro-package.py').read_text()
            self.assertIn("'mu300-modem-log'",build)
            # Exercise the actual S/K builder without executing package main.
            import ast
            tree = ast.parse(build)
            function = next(n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name=='enable_service')
            namespace = {'os':os,'re':__import__('re')}
            exec(compile(ast.Module(body=[function],type_ignores=[]),str(TOP/'tools/u30pro-package.py'),'exec'),namespace)
            with tempfile.TemporaryDirectory() as directory:
                root = Path(directory); target=root/'etc/init.d'/SERVICE
                target.parent.mkdir(parents=True);target.write_bytes(SOURCE.read_bytes())
                namespace['enable_service'](root,SERVICE)
                namespace['enable_service'](root,SERVICE)
                self.assertEqual(sorted(p.name for p in (root/'etc/rc.d').iterdir()),['K08'+SERVICE,'S92'+SERVICE])
                self.assertTrue(target.stat().st_mode & 0o111)
            gate = (TOP/'devices/u30pro/overlay/etc/init.d/u30pro-charge-mode').read_text()
            self.assertIn('START=09',gate) # blocks rcS before our S92 reader


if __name__ == '__main__': unittest.main(verbosity=2)
