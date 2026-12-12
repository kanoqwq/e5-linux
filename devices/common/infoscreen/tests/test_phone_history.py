"""Real ARM64 ucode recorder/backend, existing event relay and bounded replay."""
import importlib.machinery
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

TOP = Path(__file__).resolve().parents[4]
OVERLAY = TOP/'openwrt/overlay'
RELAY = TOP/'openwrt/luci-app-t551m/root/usr/libexec/unisoc-modem/call-notify'
loader = importlib.machinery.SourceFileLoader('history_relay', str(RELAY))
spec = importlib.util.spec_from_loader(loader.name, loader)
relay = importlib.util.module_from_spec(spec)
loader.exec_module(relay)


def call(state='ringing-in', card=1, identifier='8', direction='incoming', number='10010'):
    return dict(id=identifier, state=state, card=card, direction=direction, number=number)


def snapshot(calls=(), ready=True, session=':1.42'):
    return dict(observer_ready=ready, observer_session=session, calls=list(calls))


class History(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory(prefix='e5-phone-history-')
        cls.data = Path(cls.temp.name)
        mounts = [(TOP, '/repo'), (OVERLAY/'usr/libexec/e5-call-history', '/usr/libexec/e5-call-history'),
                  (OVERLAY/'usr/share/e5/call-history.uc', '/usr/share/e5/call-history.uc'),
                  (TOP/'devices/common/infoscreen/phone', '/usr/share/e5-infoscreen/www/plugins/phone')]
        cls.container = subprocess.check_output(['docker', 'run', '-d', '--rm', '--network', 'none',
            '--platform', 'linux/arm64', '-v', f'{cls.data}:/etc/e5',
            *[arg for source,dest in mounts for arg in ('-v', f'{source}:{dest}:ro')],
            'u30pro-rootfs:25.12.5', 'sleep', '600'], text=True).strip()

    @classmethod
    def tearDownClass(cls):
        subprocess.run(['docker', 'rm', '-f', cls.container], check=True, stdout=subprocess.DEVNULL)
        cls.temp.cleanup()

    def setUp(self):
        for name in ('call-history.json', 'call-history.json.new'):
            path=self.data/name
            if path.exists():path.unlink()

    def ucode(self, code, value=None):
        result = subprocess.run(['docker','exec','-i',self.container,'ucode','-e',code],
            input=json.dumps(value),text=True,capture_output=True,timeout=25)
        self.assertEqual(result.returncode,0,result.stdout+result.stderr)
        return json.loads(result.stdout)

    def reduce(self, events):
        return self.ucode('''import * as fs from 'fs';
const reduce=loadfile('/usr/share/e5/call-history.uc',{raw_mode:true})();
let state=null, i=0;
for(let row in json(fs.stdin.read('all'))) {
 state=reduce(state,row.event,{boot:row.boot??'boot-a',wall:1700000000+i*10,mono:100+i*10});i++;
}
print(sprintf('%J',state));''', events)

    def test_lifecycles_per_sim_unknown_and_held(self):
        state=self.reduce([{'event':snapshot([call(),call('dialing',0,'9','outgoing')])},
            {'event':snapshot([call('active'),call('active',0,'9','outgoing')])},
            {'event':snapshot([call('held')])},{'event':snapshot()}])
        self.assertEqual(len(state['records']),2)
        self.assertEqual({x['card'] for x in state['records']},{0,1})
        self.assertEqual([x['duration'] for x in state['records']],[20,10])
        self.assertTrue(all(x['result']=='answered' for x in state['records']))
        missed=self.reduce([{'event':snapshot([call(card=None,number='')])},{'event':snapshot()}])['records'][0]
        self.assertEqual(missed['result'],'missed');self.assertIsNone(missed['card'])
        partial=self.reduce([{'event':snapshot([call(direction='unknown')])},
            {'event':snapshot([call('unknown',direction='unknown')])},
            {'event':snapshot([call('active')])},{'event':snapshot()}])
        self.assertEqual(len(partial['records']),1)
        self.assertEqual(partial['records'][0]['result'],'answered')

    def test_unavailable_owner_restart_and_reused_call_id(self):
        events=[{'event':snapshot([call('active')])},
                {'event':snapshot(ready=False)},{'event':snapshot([call('active')])},
                {'event':snapshot([call()],session=':1.99')},{'event':snapshot(session=':1.99')}]
        records=self.reduce(events)['records']
        self.assertEqual([x['result'] for x in records],['missed','interrupted'])
        self.assertIsNone(records[1]['duration'])
        reboot=self.reduce([{'event':snapshot([call()])},{'event':snapshot(), 'boot':'boot-b'}])
        self.assertEqual(reboot['records'][0]['result'],'interrupted')

    def test_real_event_relay_dedup_failure_retry_and_private_store(self):
        owner=relay.History(); actual_run=subprocess.run
        def execute(argv, **kwargs):
            self.assertEqual(argv,['ucode','/usr/libexec/e5-call-history'])
            return actual_run(['docker','exec','-i',self.container,*argv],**kwargs)
        with patch.object(relay.subprocess,'run',side_effect=execute) as run:
            event=snapshot([call(number='sips:%2B4412345@ims.example;user=phone')])
            owner.observe(event); count=run.call_count
            before=(self.data/'call-history.json').stat().st_mtime_ns
            for _ in range(50):owner.observe({**event,'updated':999})
            self.assertEqual(run.call_count,count)
            self.assertEqual((self.data/'call-history.json').stat().st_mtime_ns,before)
            with patch.object(relay.subprocess,'run',side_effect=subprocess.TimeoutExpired('ucode',3)):
                with self.assertRaises(subprocess.TimeoutExpired):owner.observe(snapshot())
            owner.observe(snapshot())  # retry on a subsequent existing event
            owner.observe(snapshot())
        state=json.loads((self.data/'call-history.json').read_text())
        self.assertEqual(len(state['records']),1)
        self.assertEqual(state['records'][0]['card'],1)
        self.assertEqual(state['records'][0]['number'],'+4412345')
        mode=self.ucode("import * as fs from 'fs'; print(fs.stat('/etc/e5/call-history.json').mode & 0777);")
        self.assertEqual(mode,0o600)

    def test_rpc_reads_empty_history_and_rejects_corruption(self):
        code='''import * as fs from 'fs';
const routes=loadfile('/usr/share/e5-infoscreen/www/plugins/phone/backend.uc',{raw_mode:true})()({});
print(sprintf('%J',routes['GET /history']({})));'''
        self.assertEqual(self.ucode(code),{'records':[]})
        records=[dict(number='<script>',card=1,result='missed')]
        (self.data/'call-history.json').write_text(json.dumps(dict(version=1,records=records,active={})))
        self.assertEqual(self.ucode(code),{'records':records})
        (self.data/'call-history.json').write_text('broken data')
        self.assertEqual(self.ucode(code)['status'],500)
        result=subprocess.run(['docker','exec','-i',self.container,'ucode','/usr/libexec/e5-call-history'],
            input=json.dumps(snapshot()),text=True,capture_output=True)
        self.assertNotEqual(result.returncode,0)
        self.assertEqual((self.data/'call-history.json').read_text(),'broken data')

    def test_sustained_multi_call_replay_bounded_no_duplicate_records(self):
        events=[]
        for i in range(650):
            event=snapshot([call(card=i%2,identifier=str(i))])
            events.extend([{'event':event}]*3+[{'event':snapshot()}]*2)
        state=self.reduce(events)
        self.assertEqual(state['sequence'],650)
        self.assertEqual(len(state['records']),500)
        self.assertEqual(len({x['id'] for x in state['records']}),500)
        self.assertFalse(state['active'])

    def test_retained_plugin_cannot_shadow_firmware_phone(self):
        for name,version in (('builtin/phone','1.6'),('users/phone','old'),('users/third-party','1')):
            path=self.data/name;path.mkdir(parents=True,exist_ok=True)
            value=dict(id=path.name,version=version,api_version=2)
            if path.name=='phone':value['device_integration']='e5-phone-audio-v1'
            (path/'manifest.json').write_text(json.dumps(value))
        (self.data/'www/plugins').mkdir(parents=True,exist_ok=True)
        (self.data/'www/plugins/phone').symlink_to('../../builtin/phone')
        script=(TOP/'devices/common/infoscreen/base/plugin').read_text().replace(
            'WWW=/usr/share/e5-infoscreen/www/plugins','WWW=/etc/e5/www/plugins').replace(
            'USER_DIR=/etc/e5-infoscreen/plugins','USER_DIR=/etc/e5/users')
        (self.data/'plugin').write_text(script)
        subprocess.run(['docker','exec',self.container,'sh','/etc/e5/plugin','link'],check=True)
        value=self.ucode("import * as fs from 'fs'; print(sprintf('%J',{phone:fs.readlink('/etc/e5/www/plugins/phone'),third:fs.lstat('/etc/e5/www/plugins/third-party').type}));")
        self.assertEqual(value,dict(phone='../../builtin/phone',third='link'))
        self.assertEqual(json.loads((self.data/'www/plugins/phone/manifest.json').read_text())['version'],'1.6')


if __name__=='__main__':unittest.main()
