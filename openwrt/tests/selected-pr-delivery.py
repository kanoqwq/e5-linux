"""Real delta generation/application on tiny synthetic releases, preserving user data.

SELECTED_PR_REPO explicitly selects a sibling checkout when reviewing shared fixes.
No complete production rootfs, device, mount, partition or network is used.
"""
import gzip
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

TOP=Path(__file__).resolve().parents[2]
REPO=Path(os.environ.get('SELECTED_PR_REPO',str(TOP)))
sys.path[:0]=[str(TOP/'installer/tests'),str(TOP/'installer')]
from test_ota import mu_release,analyze,Patch,Engine

def release(root,version,files,is_e5):
    if not is_e5:
        mu_release(root,version,files)
        return
    tree=root/'tree'
    for name,raw in files.items():
        p=tree/name;p.parent.mkdir(parents=True,exist_ok=True);p.write_bytes(raw)
    out=root/'files';out.mkdir(parents=True)
    image=root/'fixture.ext4'
    subprocess.run(['mke2fs','-q','-t','ext4','-F','-b','4096','-d',str(tree),str(image),'4096'],
                   check=True,stdout=subprocess.DEVNULL,stderr=subprocess.PIPE)
    with image.open('rb') as source,gzip.open(out/'openwrt.ext4.gz','wb') as target:shutil.copyfileobj(source,target)
    image.unlink();shutil.rmtree(tree)
    (out/'boot.img').write_bytes(b'unchanged fixture boot')
    (out/'device-profile.json').write_text('{"id":"e5"}')
    (out/'RELEASE.json').write_text(json.dumps(dict(image_version=version,profile='e5',kernel_release='6.18.54',openwrt='25.12.5')))
    (out/'SHA256SUMS').write_text(''.join(hashlib.sha256(p.read_bytes()).hexdigest()+'  files/'+p.name+'\n' for p in out.iterdir()))

class Delivery(unittest.TestCase):
    def test_introduction_subsequent_update_failure_and_rollback_preserve_user_data(self):
        is_e5=(REPO/'openwrt/overlay/lib/preinit/81_unisoc_board_json').exists()
        if is_e5:
            mapping={
                'lib/preinit/81_unisoc_board_json':'openwrt/overlay/lib/preinit/81_unisoc_board_json',
                'usr/libexec/unisoc-board-preinit.uc':'openwrt/overlay/usr/libexec/unisoc-board-preinit.uc',
                'usr/libexec/unisoc-modem/cpu-idle.uc':'openwrt/luci-app-t551m/root/usr/libexec/unisoc-modem/cpu-idle.uc'}
        else:
            mapping={
                'lib/preinit/81_mu300_board_json':'openwrt/overlay/lib/preinit/81_mu300_board_json',
                'opt/mu300/bin/openwrt-board-check':'rootfs/overlay/opt/mu300/bin/openwrt-board-check',
                'usr/libexec/unisoc-modem/cpu-idle.uc':'openwrt/luci-app-mu300/root/usr/libexec/unisoc-modem/cpu-idle.uc',
                'usr/libexec/unisoc-modem/hotspot':'openwrt/luci-app-mu300/root/usr/libexec/unisoc-modem/hotspot'}
            panel=REPO/'devices/u30pro/overlay/usr/sbin/u30pro-panel-control'
            if panel.exists():mapping['usr/sbin/u30pro-panel-control']=str(panel.relative_to(REPO))
        current={name:(REPO/source).read_bytes() for name,source in mapping.items()}
        with tempfile.TemporaryDirectory() as tmp:
            base=Path(tmp);live=base/'live';live.mkdir()
            common={'usr/lib/fixture-marker':b'old'}
            versions=[('e5' if is_e5 else 'mu300')+'-fixture-r'+str(i) for i in range(3)]
            payloads=[common,{**common,**current},{**common,**{name:data+b'\n# delivery fixture revision\n' if not name.endswith('.uc') else data+b'\n// delivery fixture revision\n' for name,data in current.items()}}]
            for i,files in enumerate(payloads):release(base/str(i),versions[i],files,is_e5)
            for name,data in common.items():
                p=live/name;p.parent.mkdir(parents=True,exist_ok=True);p.write_bytes(data)
            idpath='etc/e5/release.json' if is_e5 else 'etc/mu300/release.json'
            meta=base/'0'/('files/RELEASE.json' if is_e5 else 'desktop/release.json')
            identity=live/idpath;identity.parent.mkdir(parents=True);identity.write_bytes(meta.read_bytes())
            user={'etc/config/wireless':b'USER SSID PASSWORD','etc/config/dhcp':b'USER DHCP STATIC LEASE',
                  'etc/unisoc-cpu-idle.json':b'{"version":1,"enabled":false}',
                  'etc/e5/contacts.json':b'USER CONTACTS','usr/lib/user-plugin':b'USER PLUGIN'}
            for name,data in user.items():
                p=live/name;p.parent.mkdir(parents=True,exist_ok=True);p.write_bytes(data)
            for revision in (1,2):
                patchpath=base/f'{revision}.ota'
                analyze(base/str(revision-1),base/str(revision),patchpath)
                with Patch(patchpath) as patch:Engine(live).apply(patch)
                for name,data in payloads[revision].items():self.assertEqual((live/name).read_bytes(),data,name)
                for name,data in user.items():self.assertEqual((live/name).read_bytes(),data,name)
            engine=TOP/'installer/runtime/luci-app-unisoc-ota/root/usr/lib/unisoc-ota/engine.py'
            result=subprocess.run([sys.executable,str(engine),'rollback','--root',str(live)],capture_output=True,text=True)
            self.assertEqual(result.returncode,0,result.stdout+result.stderr)
            for name,data in current.items():self.assertEqual((live/name).read_bytes(),data,name)
            for name,data in user.items():self.assertEqual((live/name).read_bytes(),data,name)
            # A failed second update must put every new program back and preserve user state.
            def stop(done,total,name):
                if name in current:raise RuntimeError('injected update interruption')
            with Patch(base/'2.ota') as patch,self.assertRaisesRegex(RuntimeError,'injected'):
                Engine(live).apply(patch,progress=stop)
            for name,data in current.items():self.assertEqual((live/name).read_bytes(),data,name)
            for name,data in user.items():self.assertEqual((live/name).read_bytes(),data,name)

if __name__=='__main__':unittest.main(verbosity=2)
