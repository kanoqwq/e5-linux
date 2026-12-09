"""Six offline rounds for the shared December log/ucode backports.

Run through tools/build-release.py run with existing host ucode tools. No device
access, downloads, release assembly, or changes to registered kernel caches.
"""
import argparse
import hashlib
import json
import os
import shutil
import tempfile
from pathlib import Path
import subprocess
import sys
import time

TOP = next(p for p in Path(__file__).resolve().parents if (p/'installer').is_dir())
E5 = (TOP/'openwrt/luci-app-t551m').is_dir()
TESTS = TOP/('openwrt/tests' if E5 else 'tests')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--host-ucode',type=Path,required=True)
    parser.add_argument('--feed-ucode',type=Path,required=True)
    parser.add_argument('--bus-tools',type=Path,required=True)
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--resume-after-general',action='store_true',help='Resume after fixing only the isolated Pro fixture; retain passed rounds 1, 2 and general owner tests')
    args = parser.parse_args()
    out = args.output.resolve(); out.mkdir(parents=True,exist_ok=True)
    os.chdir('/')
    env = dict(os.environ, MU300_TEST_UCODE=str(args.feed_ucode.resolve()),
               E5_TEST_UCODE=str(args.feed_ucode.resolve()),
               MU300_TEST_UBUS=str(args.bus_tools.resolve()/'ubus'),
               MU300_TEST_UBUSD=str(args.bus_tools.resolve()/'ubusd'),
               PATH=str(args.feed_ucode.resolve().parent)+':'+os.environ['PATH'],
               PYTHONPATH=str(TESTS),PYTHONUTF8='1')
    report = {'hardware_accessed':False,'state':'running','rounds':[]}
    if args.resume_after_general:
        previous=json.loads((out/'results.json').read_text())
        shutil.copyfile(out/'results.json',out/'results.before-native-fixture.json')
        accepted=[r for r in previous['rounds'] if r['round']<3 or r['label']=='round3-modem-owner-rpc-events']
        if {r['round'] for r in accepted}!={1,2,3} or any(r.get('returncode')!=0 for r in accepted):
            raise RuntimeError('Earlier unchanged rounds must have passed before native fixture repair')
        report['rounds']=accepted
    def save(): (out/'results.json').write_text(json.dumps(report,indent=2))
    def run(number,label,command):
        if args.resume_after_general and (number<3 or label=='round3-modem-owner-rpc-events'):return
        row = dict(round=number,label=label,command=list(map(str,command)),log=str(out/(label+'.log')))
        report['rounds'].append(row);save();started=time.monotonic()
        with open(row['log'],'w') as log:
            result=subprocess.run(command,cwd=TOP,env=env,stdout=log,stderr=subprocess.STDOUT,timeout=420)
        row.update(returncode=result.returncode,seconds=round(time.monotonic()-started,2));save()
        print(('PASS ' if result.returncode==0 else 'FAIL ')+str(number)+' '+label,flush=True)
        if result.returncode: raise RuntimeError('See '+row['log'])
        if 'skipped=' in Path(row['log']).read_text():
            raise RuntimeError('Skipped checks must not count as a passed round: '+label)
    def unit(number,label,*modules):
        run(number,label,[sys.executable,'-m','unittest','-v',*modules])
    app = TOP/'openwrt'/('luci-app-t551m' if E5 else 'luci-app-mu300')/'root'
    image = 'mu300-openwrt-ra-native:25.12.5'
    try:
        unit(1,'round1-compile-validation-log-lifecycle','test_ucode_whole_match','test_native_log_drain')
        if E5:
            unit(2,'round2-dashboard','native-dashboard','dashboard-sim-presence')
            for name in ('apn.uc','traffic-csv.uc'):
                run(2,'round2-'+name,[str(args.feed_ucode.resolve()),'-L',str(app/'usr/libexec/unisoc-modem/*.uc'),str(TESTS/name)])
        else:
            unit(2,'round2-original-controls','test_cellparse_ucode','test_registration_ucode','test_apn','test_hotspot','test_cpu_idle','test_usb_link')
            # General tests exercise the inherited MU300 transport; the three
            # native Pro cases need the actual platform marker in a private /etc.
            code="import unittest,test_modemd; load=unittest.defaultTestLoader; suites=load.loadTestsFromModule(test_modemd); chosen=[case for group in suites for case in group if '.test_pro_' not in case.id()]; result=unittest.TextTestRunner(verbosity=2).run(unittest.TestSuite(chosen)); raise SystemExit(not result.wasSuccessful())"
            run(3,'round3-modem-owner-rpc-events',[sys.executable,'-c',code])
            pro=['test_modemd.ModemdUbus.'+name for name in (
                'test_pro_shared_pool_publishes_the_requested_card',
                'test_pro_bearer_events_during_commands_and_idle',
                'test_pro_nr0_voice_reaches_forwarding_and_screen_through_owner')]
            native_code="import signal,unittest; signal.signal(signal.SIGTERM,signal.SIG_DFL); signal.signal(signal.SIGINT,signal.SIG_DFL); unittest.main(module=None)"
            with tempfile.TemporaryDirectory(prefix='pro-profile-') as directory:
                config=Path(directory)
                # ubusd resolves its local peer credentials through libc.
                for name in ('passwd','group','nsswitch.conf'):
                    shutil.copyfile(Path('/etc')/name,config/name)
                (config/'mu300').mkdir();(config/'mu300/platform').write_text('u30pro\n')
                run(3,'round3-native-pro-rpc-events',['unshare','--mount','--fork','--propagation','private',
                    'sh','-ec','mount --bind \"$1\" /etc; shift; exec \"$@\"',
                    'native-pro-test',directory,sys.executable,'-c',native_code,'-v',*pro])
        run(3,'round3-policy-rpc-events-faults',[sys.executable,str(TOP/'openwrt/tests/traffic-policy.py'),'--image',image,'--section','all'])
        run(4,'round4-real-ota-and-rollback',[sys.executable,str(TESTS/'test_upstream_pick_delivery.py')])
        run(4,'round4-existing-policy-delivery',[sys.executable,str(TOP/'openwrt/tests/traffic-policy-delivery.py')])
        if E5:
            for profile in ('e5','t551m','m8','t512n','yuanhang41s','k1','lym10k','changxing60','y60'):
                run(5,'round5-screen-'+profile,[sys.executable,str(TOP/'devices/common/infoscreen/tests/test_output_delivery.py'),'--profile',profile])
        else:
            unit(5,'round5-charger-and-screen','test_u30pro_charge_boot','test_u30pro_screen_traffic_delivery','u30pro_battery_history')
            # Both modified native modules retain provenance and source hashes.
            manifest=json.loads((TOP/'devices/u30pro/adaptations.json').read_text())
            for name in ('battery-log.uc','wallpaper.uc'):
                source='ui/native-control/overlay/usr/share/u30pro/'+name
                digest=hashlib.sha256((TOP/'devices/u30pro/native'/source).read_bytes()).hexdigest()
                if manifest[source]['sha256'] != digest: raise RuntimeError('Stale native provenance: '+source)
            (out/'native-adaptations.json').write_text(json.dumps(manifest,indent=2))
        unit(6,'round6-final-validation-log-lifecycle','test_ucode_whole_match','test_native_log_drain')
        run(6,'round6-policy-stress',[sys.executable,str(TOP/'openwrt/tests/traffic-policy.py'),'--image',image,'--section','stress'])
        for label,tool in [('legacy',args.host_ucode),('feed',args.feed_ucode)]:
            run(6,'round6-corpus-'+label,[sys.executable,str(TESTS/'ucode_validation_corpus.py'),'--ucode',str(tool.resolve())])
        import test_ucode_whole_match as scan
        report['files']={name:hashlib.sha256((TOP/name).read_bytes()).hexdigest()
                         for name,text in scan.ucode_sources() if scan.HELPER.search(text)}
        report['state']='complete';save()
    except BaseException as error:
        report.update(state='failed',error=str(error));save();raise


if __name__ == '__main__': main()
