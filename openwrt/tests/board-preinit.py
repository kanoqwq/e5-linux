"""Execute first-boot metadata recovery; never access the real device's files."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

TOP=Path(__file__).resolve().parents[2]
SCRIPT=TOP/'openwrt/overlay/usr/libexec/unisoc-board-preinit.uc'

@unittest.skipUnless(shutil.which('ucode'),'requires target-compatible ucode')
class BoardPreinit(unittest.TestCase):
    def run_case(self, original, symlink=False):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);etc=root/'etc';etc.mkdir()
            config=etc/'config';config.mkdir()
            user=config/'wireless';user.write_bytes(b'USER SSID AND PASSWORD\n')
            board=etc/'board.json'
            if original is not None:
                if symlink:
                    target=root/'custom.json';target.write_bytes(original);board.symlink_to(target)
                else:board.write_bytes(original)
            result=subprocess.run(['ucode',str(SCRIPT)],capture_output=True,text=True,
                env=dict(os.environ,UNISOC_BOARD_ROOT=str(root)),timeout=10)
            self.assertEqual(result.returncode,0,result.stderr)
            self.assertEqual(user.read_bytes(),b'USER SSID AND PASSWORD\n')
            return board.exists(),board.is_symlink(),board.read_bytes() if board.exists() else None,[p.read_bytes() for p in etc.glob('board.json.corrupt.*')]

    def test_empty_and_invalid_are_removed_before_config_generation(self):
        self.assertEqual(self.run_case(b''),(False,False,None,[]))
        for original in (b'{broken',b'[]',b'null'):
            self.assertEqual(self.run_case(original),(False,False,None,[original]))

    def test_valid_custom_board_and_symlink_are_preserved(self):
        original=json.dumps({'model':{'name':'custom'},'network':{'lan':{'protocol':'static'}}}).encode()
        self.assertEqual(self.run_case(original),(True,False,original,[]))
        self.assertEqual(self.run_case(b'{}',True),(True,True,b'{}',[]))

    def test_absent_board_is_left_to_openwrt(self):
        self.assertEqual(self.run_case(None),(False,False,None,[]))

    def test_hook_precedes_generation_and_only_fresh_defaults_set_dhcpv4(self):
        hook=TOP/'openwrt/overlay/lib/preinit/81_unisoc_board_json'
        self.assertIn('boot_hook_add preinit_main',hook.read_text())
        defaults=(TOP/'openwrt/overlay/etc/uci-defaults/90-e5').read_text()
        self.assertLess(defaults.index('[ -f /etc/e5/configured.network ] && exit 0'),defaults.index("set dhcp.lan.dhcpv4='server'"))

if __name__=='__main__':unittest.main(verbosity=2)
