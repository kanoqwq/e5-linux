"""SC2355 W2W metadata, frame preservation and shared build adapter regression."""
from pathlib import Path
import json
import runpy
import shutil
import subprocess
import tempfile
import unittest

HERE=Path(__file__).resolve().parent
TOP=HERE.parents[1]
RELATIVE=Path('drivers/unisoc_platform/sprd_wlan_combo/sc2355/rx.c')
api=runpy.run_path(str(HERE/'wifi-rx-forward.py'))


def branch(text):
    start=text.index('\tif ((vif->mode == SPRD_MODE_AP ||\n'
                     '\t     vif->mode == SPRD_MODE_P2P_GO) && msdu_desc->uc_w2w_flag)')
    return text[start:text.index('\n\t\t/* skb->data MUST point to ETH HDR */',start)]


def execute(text):
    helper=api['HELPER'] if api['HELPER'] in text else ''
    fixture=(TOP/'devices/fixtures/wifi_rx_metadata.c').read_text()
    with tempfile.TemporaryDirectory(prefix='e5-w2w-c-') as directory:
        root=Path(directory);source=root/'test.c';binary=root/'test'
        source.write_text(fixture.replace('/* HELPER */',helper).replace('/* BRANCH */',branch(text)))
        subprocess.run(['cc','-std=c11','-Wall','-Wextra','-Wno-unused-parameter',
                        '-Wno-unused-function','-fsanitize=address,undefined','-fno-pie','-no-pie',
                        str(source),'-o',str(binary)],check=True,capture_output=True)
        return subprocess.run([str(binary)],capture_output=True,text=True,timeout=10)


class RxForwarding(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(prefix='e5-w2w-patch-')
        self.root=Path(self.temp.name);self.path=self.root/RELATIVE
        self.path.parent.mkdir(parents=True)
        self.path.write_bytes((TOP/'devices/fixtures/sc2355-rx-w2w.c').read_bytes())

    def tearDown(self):self.temp.cleanup()

    @unittest.skipUnless(shutil.which('cc'),'host C compiler required')
    def test_actual_forwarding_reproduces_old_metadata_and_preserves_frames_after_fix(self):
        old=execute(self.path.read_text())
        self.assertEqual(old.returncode,1,old.stdout+old.stderr)
        self.assertIn('invalid forwarded metadata=336',old.stdout)
        api['apply'](self.root)
        new=execute(self.path.read_text())
        self.assertEqual(new.returncode,0,new.stdout+new.stderr)
        self.assertIn('invalid forwarded metadata=0',new.stdout)

    def test_idempotent_apply_and_incomplete_source_rejection(self):
        api['apply'](self.root);before=self.path.read_bytes()
        api['apply'](self.root);self.assertEqual(self.path.read_bytes(),before)
        self.path.write_bytes(before.replace(b'rx_skb_forward(ndev, tx_skb);',b'dev_queue_xmit(tx_skb);'))
        before=self.path.read_bytes()
        with self.assertRaises(ValueError):api['apply'](self.root)
        self.assertEqual(before,self.path.read_bytes())

    def test_every_registered_profile_uses_the_common_adapter(self):
        common=(TOP/'devices/wifi-common.py').read_text()
        self.assertIn("common') / 'wifi-rx-forward.py'",common)
        profiles=json.loads((TOP/'tools/build-layout.json').read_text())['profiles']
        config=json.loads((TOP/'tools/build-layout.json').read_text())
        workspace=Path('/home/kano/openwrt-build')
        lower=workspace/'sources/e5-kernel'/RELATIVE
        if not lower.is_file():self.skipTest('registered local common source unavailable')
        for model in profiles:
            with self.subTest(model=model):
                native=config.get('native_kernel_builds',{}).get(model)
                tree=Path(native['source'].format(workspace=workspace)) if native else workspace/'kernel-views'/model/'upper'
                original=tree/RELATIVE
                # Non-shadowed files are inherited from the registered common
                # lower tree. Only this file is copied into the test fixture.
                if not original.is_file():original=lower
                self.path.write_bytes(original.read_bytes());api['apply'](self.root)
                result=execute(self.path.read_text())
                self.assertEqual(result.returncode,0,result.stdout+result.stderr)
        # The registered common lower tree is read only: patch only this file
        # in a temporary root, never a prepared kernel or an entire source copy.
        if lower.exists():
            self.path.write_bytes(lower.read_bytes());api['apply'](self.root)
            self.assertIn(api['HELPER'],self.path.read_text())


if __name__=='__main__':unittest.main(verbosity=2)
