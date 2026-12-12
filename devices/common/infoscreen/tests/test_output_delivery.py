"""Actual shared staging, first/second OTA, rollback and image migration."""
import argparse
import hashlib
import importlib
import io
import json
from pathlib import Path
import runpy
import shutil
import subprocess
import sys
import tempfile
from types import SimpleNamespace
from unittest.mock import patch
import zipfile

TOP = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(TOP / 'installer'))
from backend.ota_engine import Engine, Patch, canonical, descriptor, atomic_json
from backend.ota_package import compare

stage = runpy.run_path(str(TOP / 'devices/common/infoscreen/stage.py'))['stage']
FILES = ('usr/libexec/e5-screen-output', 'usr/libexec/e5-infoscreen/output-power',
         'usr/libexec/e5-infoscreen/session', 'usr/libexec/t551m-screen-power', 'etc/init.d/e5-infoscreen',
         'etc/init.d/t551m-screen-power', 'usr/share/e5-infoscreen/www/app.js',
         'usr/share/e5-infoscreen/www/mobile.js', 'usr/share/e5-infoscreen/api.uc')
SLEEP_FILES=('usr/libexec/unisoc-modem/wifi-sleep','usr/libexec/unisoc-modem/wifi-sleep.uc',
             'usr/libexec/unisoc-modem/wifi-sleep-input.uc','usr/share/unisoc-wifi-sleep/keys',
             'etc/init.d/unisoc-wifi-sleep','etc/hotplug.d/input/90-unisoc-wifi-sleep',
             'etc/hotplug.d/power_supply/90-unisoc-wifi-sleep','etc/hotplug.d/extcon/90-unisoc-wifi-sleep',
             'etc/rc.d/S97unisoc-wifi-sleep','etc/rc.d/K01unisoc-wifi-sleep')
FILES+=SLEEP_FILES+('usr/share/e5-infoscreen/settings.uc',)
HISTORY_FILES=('usr/libexec/e5-call-history','usr/share/e5/call-history.uc',
    *('usr/share/e5-infoscreen/builtin/phone/'+name for name in ('index.html','phone.js','phone.css','backend.uc','manifest.json','voice.uc')))
PHONE_FILES=('usr/libexec/e5-voice-native','usr/libexec/unisoc-modem/call-notify',
    'usr/libexec/e5-infoscreen/plugin','usr/share/e5-infoscreen/www/mobile-phone.css')
FILES+=HISTORY_FILES+PHONE_FILES
BOOT = b'unchanged screen-only boot fixture'
parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('--profile', choices=('e5', 't551m', 't512n', 'lym10k', 'm8',
                    'k1', 'yuanhang41s', 'changxing60', 'y60'), default='yuanhang41s')
PROFILE = parser.parse_args().profile
SCALE = {'yuanhang41s': '2.0', 'changxing60': '1.25'}.get(PROFILE)


def put(root, name, data):
    p = root / name; p.parent.mkdir(parents=True, exist_ok=True); p.write_bytes(data)


def release(root, version):
    return SimpleNamespace(
        family='e5', source=str(root), packages={},
        meta=dict(profile=PROFILE, image_version=version, kernel_release='6.18.54-screen-test', openwrt='25.12.5'),
        entries={p.relative_to(root).as_posix(): descriptor(p) for p in root.rglob('*')},
        boot_name='boot.img', boot_digest=hashlib.sha256(BOOT).hexdigest(), open=lambda name: io.BytesIO(BOOT))


def delta(before, after, previous, version, target, tmp):
    runtime = importlib.import_module(compare.__module__.rsplit('.', 1)[0] + '.ota_runtime')
    with patch.object(runtime, 'build', return_value=({}, None, {})):
        plan, _ = compare(release(before, previous), release(after, version))
    assert plan['can_export'], plan['blockers']
    archive = tmp / (version + '.ota')
    with zipfile.ZipFile(archive, 'w') as z:
        z.writestr('manifest.json', canonical(plan['manifest']))
        included = set()
        for op in plan['manifest']['operations']:
            d = op['after']
            if d and d['kind'] == 'file' and d['sha256'] not in included:
                z.write(after / op['path'], 'blobs/' + d['sha256']); included.add(d['sha256'])
    with Patch(archive) as p:
        assert Engine(target).apply(p)['status'] == 'complete'
    return {op['path'] for op in plan['manifest']['operations']}


with tempfile.TemporaryDirectory(prefix='e5-screen-output-delivery-') as temporary:
    tmp = Path(temporary)
    old, new, live, third = (tmp / n for n in ('old', 'new', 'live', 'third'))
    for root in (old, new):
        put(root, 'etc/e5/device-profile', (PROFILE + '\n').encode())
        put(root, 'etc/config/e5-infoscreen', b'user display/touch policy\n')
        put(root, 'etc/config/wireless', b'user AP credentials\n')
        put(root, 'etc/e5-infoscreen/wallpapers/desktop.png', b'user wallpaper')
        put(root, 'etc/e5-infoscreen/plugins/own/main.js', b'user app')
        put(root, 'etc/e5/contacts.json', b'[{"name":"Private contact","number":"10010"}]\n')
        put(root, 'etc/e5/call-history.json', b'{"version":1,"records":[{"number":"10010"}],"active":{}}\n')
        put(root, 'etc/config/e5-plugin-phone', b"config phone 'settings'\n option ring_vibrate '0'\n")
        stage(root, profile=PROFILE)
    for name in PHONE_FILES:
        data=(old/name).read_bytes()
        if name.endswith('.json'):
            value=json.loads(data);value['version']='1.5';data=json.dumps(value).encode()
        else:data=b'// previous phone implementation\n'
        put(old,name,data)
    # Real legacy installations link the web app into the retained /etc tree.
    legacy=old/'etc/e5-infoscreen/plugins/phone'
    web=old/'usr/share/e5-infoscreen/www/plugins/phone'
    shutil.copytree(web,legacy)
    (legacy/'phone.js').write_bytes(b'// retained old phone application\n')
    web.unlink()
    web.symlink_to('../../../../../etc/e5-infoscreen/plugins/phone')
    for name in HISTORY_FILES:(old/name).unlink()
    for name in SLEEP_FILES:(old/name).unlink()
    put(old,'usr/share/e5-infoscreen/settings.uc',b'// prior screen settings\n')
    (old / FILES[0]).unlink(); (old / FILES[1]).unlink()
    old_session = (Path(__file__).parent / 'reference/session-before-output').read_bytes()
    put(old, FILES[2], old_session)
    if SCALE:
        runpy.run_path(str(TOP / 'devices' / PROFILE / 'stage.py'))['stage_screen'](old)
    old_session = (old / FILES[2]).read_bytes()
    put(old, FILES[3], b'previous screen-power binary fixture')
    put(old, FILES[4], b'previous info-screen service fixture')
    put(old, FILES[5], b'previous monitor service fixture')
    old_app = b'// previous frame submission behavior fixture\n'
    put(old, FILES[6], old_app)
    old_mobile = b'// previous shell startup behavior fixture\n'
    put(old, FILES[7], old_mobile)
    old_api = b'// previous API without screen-unlock Wi-Fi wake\n'
    put(old, 'usr/share/e5-infoscreen/api.uc', old_api)
    stage(new, profile=PROFILE)  # repeated preparation is safe
    session = (new / FILES[2]).read_text()
    assert session.count('--scale=' + SCALE) == 1 if SCALE else '--scale=' not in session
    for name in (FILES[0], FILES[3]):
        data = (new / name).read_bytes()
        assert data[:6] == b'\x7fELF\x02\x01' and int.from_bytes(data[18:20], 'little') == 183
    for root, version in ((old, 'screen-old'), (new, 'screen-output')):
        put(root, 'etc/e5/release.json', json.dumps(release(root, version).meta).encode())
    shutil.copytree(old, live, symlinks=True)
    paths = delta(old, new, 'screen-old', 'screen-output', live, tmp)
    assert all(name in paths for name in FILES), set(FILES)-set(paths)
    assert all((live / name).read_bytes() == (new / name).read_bytes() for name in FILES)
    assert (live/'usr/share/e5-infoscreen/www/plugins/phone').readlink()==Path('../../builtin/phone')
    engine = Engine(live)
    assert engine.rollback_check()['available']
    journal = engine.state / 'journal.json'
    record = json.loads(journal.read_text()); record['status'] = 'rolling_back'; atomic_json(journal, record)
    with engine.lock():
        assert engine.recover()['status'] == 'rolled_back'
    assert all(not (live/name).exists() for name in SLEEP_FILES)
    assert all(not (live/name).exists() for name in HISTORY_FILES)
    assert all((live/name).read_bytes()==(old/name).read_bytes() for name in PHONE_FILES)
    assert (live/'usr/share/e5-infoscreen/www/plugins/phone').readlink()==Path('../../../../../etc/e5-infoscreen/plugins/phone')
    assert not (live / FILES[0]).exists() and not (live / FILES[1]).exists()
    assert (live / FILES[2]).read_bytes() == old_session
    assert (live / FILES[6]).read_bytes() == old_app
    assert (live / FILES[7]).read_bytes() == old_mobile
    assert (live / 'usr/share/e5-infoscreen/api.uc').read_bytes() == old_api
    delta(old, new, 'screen-old', 'screen-output', live, tmp)
    shutil.copytree(new, third, symlinks=True)
    p = third / FILES[1]; p.write_bytes(p.read_bytes() + b'\n// subsequent update fixture\n')
    for name in ('usr/share/e5-infoscreen/builtin/phone/phone.js',):
        path=third/name;path.write_bytes(path.read_bytes()+b'\n// subsequent phone update\n')
    put(third, 'etc/e5/release.json', json.dumps(release(third, 'screen-next').meta).encode())
    delta(new, third, 'screen-output', 'screen-next', live, tmp)
    assert (live / FILES[1]).read_bytes() == p.read_bytes()
    assert (live/'usr/share/e5-infoscreen/builtin/phone/phone.js').read_bytes()==(third/'usr/share/e5-infoscreen/builtin/phone/phone.js').read_bytes()
    delivered={name:(third/name).read_bytes() for name in FILES}
    script = (TOP / 'openwrt/device-install-image.sh').read_text()
    start = script.index('keep_config() {')
    keep = script[start:script.index('\n}\n', start) + 3].replace('/tmp/e5-img.', str(tmp / 'migration.'))
    subprocess.run(['sh', '-ec', keep + '\nkeep_config "$1" "$2"', 'test', str(old), str(third)], check=True)
    assert all((third/name).read_bytes()==data for name,data in delivered.items())
    for name in ('etc/config/e5-infoscreen', 'etc/config/wireless',
                 'etc/config/e5-plugin-phone','etc/e5/contacts.json','etc/e5/call-history.json',
                 'etc/e5-infoscreen/wallpapers/desktop.png', 'etc/e5-infoscreen/plugins/own/main.js'):
        assert (third / name).read_bytes() == (old / name).read_bytes()
        assert (live / name).read_bytes() == (old / name).read_bytes()
print('PASS:', PROFILE, 'staged ARM64 binaries/controller/session, first and second actual OTA, rollback/reapply, full-image config/app preservation')
