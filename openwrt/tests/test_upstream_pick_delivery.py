"""Exercise actual OTA apply/rollback for every regexp helper and log service."""
from pathlib import Path
import sys
import unittest

TOP=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(TOP/'openwrt/tests'))
import test_ucode_whole_match as scan

source=TOP/'openwrt/tests/traffic-policy-delivery.py'
text=source.read_text().replace("path = 'openwrt/' + APP + '/' + rel",'path = rel')

# Include the service enable links, as the tracked root builders do. Exercise
# first introduction, replacement and rollback with actual symlink descriptors.
LINKS = {'etc/rc.d/S23e5-modem-log': '../init.d/e5-modem-log', 'etc/rc.d/K08e5-modem-log': '../init.d/e5-modem-log', 'etc/systemd/system/multi-user.target.wants/e5-modem-log@slog_nr.service': '../e5-modem-log@.service', 'etc/systemd/system/multi-user.target.wants/e5-modem-log@slog_phy.service': '../e5-modem-log@.service'}
SERVICE = 'etc/init.d/e5-modem-log'
text=text.replace('    parents = set()', '    parents = set()\n    if SERVICE in files: parents.update(str(Path(n).parent) for n in LINKS)')
text=text.replace('        for name, data in files.items():', '''        if SERVICE in files:
            for name, target in LINKS.items():
                item=tarfile.TarInfo(name);item.type=tarfile.SYMTYPE;item.mode=0o777
                item.linkname=target;tar.addfile(item)
        for name, data in files.items():''')
text=text.replace("                # The updater exposes only its latest transaction.", '''                for name, target in LINKS.items():
                    self.assertTrue((live/name).is_symlink(),name)
                    self.assertEqual(os.readlink(live/name),target)
                # The updater exposes only its latest transaction.''')
namespace={'__name__':'backport_delivery','__file__':str(source), 'LINKS':LINKS, 'SERVICE':SERVICE}
exec(compile(text,str(source),'exec'),namespace)
files={target:'openwrt/luci-app-t551m/'+rel for target,rel in namespace['FILES'].items()}
for name,text in scan.ucode_sources():
    if not scan.HELPER.search(text):continue
    for prefix in ['rootfs/overlay/','openwrt/overlay/','openwrt/luci-app-t551m/root/']:
        if name.startswith(prefix):files[name[len(prefix):]]=name;break
for source, target in {
 'base/api.uc':'usr/share/e5-infoscreen/api.uc',
 'base/settings.uc':'usr/share/e5-infoscreen/settings.uc',
 'base/updates.uc':'usr/share/e5-infoscreen/updates.uc',
 'output-power.uc':'usr/libexec/e5-infoscreen/output-power',
 'phone/backend.uc':'usr/share/e5-infoscreen/www/plugins/phone/backend.uc',
 'phone/voice.uc':'usr/share/e5-infoscreen/www/plugins/phone/voice.uc',
}.items(): files[target]='devices/common/infoscreen/'+source
files['etc/init.d/e5-modem-log']='openwrt/overlay/etc/init.d/e5-modem-log'
files['etc/systemd/system/e5-modem-log@.service']='rootfs/overlay/etc/systemd/system/e5-modem-log@.service'
namespace['FILES']=files
namespace['SOURCE']=TOP
# Reuse the real generator/applier scenarios with the complete backport payload;
# the original suite separately checks the package's ordinary-update contracts.
class Delivery(namespace['Delivery']):
    def test_tracked_full_and_ordinary_update_delivery(self):
        self.assertGreaterEqual(len(files),30)
        for target, source in files.items():
            self.assertTrue((TOP/source).is_file(), source)


def ordinary_suite():
    import io
    import os
    import shutil
    import subprocess
    import tarfile
    import tempfile
    e5=(TOP/'openwrt/luci-app-t551m').is_dir()
    if e5:
        class Ordinary(unittest.TestCase):
            def test_ordinary_config_migration_keeps_new_service_and_helpers(self):
                script=(TOP/'openwrt/device-install-image.sh').read_text()
                start=script.index('keep_config() {')
                function=script[start:script.index('\n}\n',start)+3]
                with tempfile.TemporaryDirectory() as directory:
                    base=Path(directory);old=base/'old';new=base/'new'
                    saved={'etc/config/wireless':b'user wifi','etc/unisoc-modem/traffic/sim1/state.json':b'user SIM 2'}
                    current={name:(TOP/source).read_bytes() for name,source in files.items()}
                    for root,payload in [(old,saved),(new,current)]:
                        for name,data in payload.items():
                            p=root/name;p.parent.mkdir(parents=True,exist_ok=True);p.write_bytes(data)
                    for iteration in range(2):
                        for name,target in LINKS.items():
                            p=new/name;p.parent.mkdir(parents=True,exist_ok=True)
                            if not p.is_symlink():p.symlink_to(target)
                        code=function.replace('/tmp/e5-img.',str(base/'migration.'))
                        subprocess.run(['sh','-ec',code+'\nkeep_config "$1" "$2"','test',str(old),str(new)],check=True,capture_output=True)
                        for name,data in dict(current,**saved).items():self.assertEqual((new/name).read_bytes(),data,name)
                        for name,target in LINKS.items():self.assertEqual(os.readlink(new/name),target)
        return Ordinary('test_ordinary_config_migration_keeps_new_service_and_helpers')
    from test_update import Update
    class Ordinary(Update):
        def test_service_and_helpers_replace_old_code_in_two_ordinary_updates(self):
            current={name:(TOP/source).read_bytes() for name,source in files.items()}
            saved={'etc/config/wireless':b'user wifi','etc/unisoc-modem/traffic/sim1/state.json':b'user SIM 2'}
            for shell in self.each_shell():
                old,_=self.vendor_update_fixture()
                for name,data in saved.items():
                    p=old/name;p.parent.mkdir(parents=True,exist_ok=True);p.write_bytes(data)
                p=old/SERVICE;p.parent.mkdir(parents=True,exist_ok=True);p.write_text('# previous inactive MU300 init')
                for iteration in range(2):
                    content=dict(current,**{'sbin/init':b'#!/bin/sh\n'})
                    content[SERVICE]+=b'\n'*iteration
                    with tarfile.open(self.disk/'.mu300-update/mu300-openwrt-rootfs.tar.gz','w:gz') as tar:
                        for name,data in content.items():
                            item=tarfile.TarInfo(name);item.size=len(data);item.mode=0o755;tar.addfile(item,io.BytesIO(data))
                        for name,target in LINKS.items():
                            item=tarfile.TarInfo(name);item.type=tarfile.SYMTYPE;item.mode=0o777;item.linkname=target;tar.addfile(item)
                    result=self.up(shell,'sync() { :; }; is_root() { false; }; apply_one openwrt log-regexp')
                    self.assertEqual(result.returncode,0,result.stdout+result.stderr)
                    for name,data in dict(content,**saved).items():self.assertEqual((old/name).read_bytes(),data,name)
                    for name,target in LINKS.items():self.assertEqual(os.readlink(old/name),target)
                    shutil.rmtree(self.disk/'openwrt.old')
                shutil.rmtree(old)
    return Ordinary('test_service_and_helpers_replace_old_code_in_two_ordinary_updates')


def load_tests(loader,tests,pattern):
    return unittest.TestSuite([loader.loadTestsFromTestCase(Delivery),ordinary_suite()])


if __name__=='__main__':unittest.main(verbosity=2)
