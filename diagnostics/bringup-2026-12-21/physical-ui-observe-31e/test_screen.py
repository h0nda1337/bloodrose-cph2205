"""Exercise exact guest awk, window cases, local C report and host decoder. Linux-only."""
from pathlib import Path
from tempfile import TemporaryDirectory
from hashlib import sha256
import json, re, subprocess as sp, unittest, sys
from unittest.mock import patch
import screen_flags as flag
import screen_report as report

HERE=Path(__file__).resolve().parent
RAW=HERE.parent/'recovery-volume-bundle-01/handoff/ram14/framework-advance-01/candidate-93-ram-window-route-smp/guest-console.log'
RAW_SHA='204fc9d601cde99caeb30f1d062575a430b23e8e0e106a8e7bc37dc0ca33ba8e'
def parsed(text):
    raw=sp.check_output(['awk',flag.program()],input=text,timeout=6)
    if not re.fullmatch(rb'[01]{28}\n',raw):
        raise ValueError('Non-anonymous record')
    v=0x80000000 | int(raw.decode().strip()[::-1],2)
    return {k for k,seen in report.sample(v).items() if seen}

class TestProbe(unittest.TestCase):
    def test_real_emulated_input_dump(self):
        raw=RAW.read_bytes()
        self.assertEqual(sha256(raw).hexdigest(),RAW_SHA)
        self.assertEqual(parsed(raw),{'awake','resumed_wizard','focus_wizard','dispatch_enabled'})
    def test_no_display(self):
        self.assertEqual(parsed(b'BU1\nBD1\n  FocusedWindows: <none>\n  Displays: <none>\n  mWakefulness=Asleep\n'
                                b'  DispatchFrozen: true\n  Windows:\n    displayId=0, name=com.android.systemui\n'),
                         {'setup_complete','provisioned','no_focus','no_display','asleep','dispatch_frozen'})
    def test_launcher_foreground(self):
        src=b'BU1\nBD1\n  mWakefulness=Awake\n  mStayOn=true\n  DispatchEnabled: 1\n  DispatchFrozen: false\n' \
            b'  topResumedActivity=ActivityRecord{dead u0 com.motorola.launcher3/com.android.launcher3.QuickstepLauncher t4 d0}\n' \
            b"  FocusedWindows:\n    displayId=0, name='a2 com.motorola.launcher3/test'\n  Windows:\n" \
            b'BSF\nActivityRecordInputSink com.google.android.setupwizard/.WelcomeActivity\ncom.motorola.launcher3/test#43\n' \
            b'BLOG\nI/am_crash: [1,102,com.android.systemui]\n'
        self.assertEqual(parsed(src),{'setup_complete','provisioned','awake','staying_awake','dispatch_enabled',
            'resumed_launcher','focus_launcher','launcher_layer','systemui_failure'})
    def test_other_cases(self):
        self.assertEqual(parsed(b'BU0\nBD0\nBSF\ncom.google.android.setupwizard/.WelcomeActivity\ncom.android.systemui/test\n'
                           b'BLOG\nI/am_anr: [0,3,com.motorola.launcher3]\nI/am_crash: [0,2,com.google.android.setupwizard]\n'),
                         {'setup_incomplete','unprovisioned','wizard_layer','systemui_layer','launcher_failure','wizard_failure'})
        for prefix,name in [(b'com.android.settings/.FallbackHome','fallback'),(b'com.google.android.setupwizard/.foo','wizard'),
                (b'com.android.systemui/.foo','systemui'),(b'other/.foo','other')]:
            data=b'topResumedActivity=ActivityRecord{feat u0 '+prefix+b' t4 d0}\n  FocusedWindows:\n    displayId=0, name='+prefix
            self.assertEqual(parsed(data),{'focus_'+name,'resumed_'+name})
        self.assertEqual(parsed(b'BUunknown\nBDnull\n'),set())
    def test_shell(self):
        src=flag.service().decode()
        self.assertEqual(src.count('    oneshot'),1)
        self.assertEqual(src.count('    write /sys/kernel/bloodrose_input_status '),2)
        for token in ('cmd input','cmd battery','powerctl','reboot','screencap','/data/','/dev/','/sdcard/','/proc/'):
            self.assertNotIn(token,src)
        self.assertEqual(src.count('user_setup_complete'),2)
        self.assertIn('    timeout_period 340',src)
        self.assertEqual(src.count('"'),2)
        sp.run(['/bin/sh','-n','-c',src.split('"')[1]],check=True)
    def test_encoder(self):
        with TemporaryDirectory() as tmp:
            exe=Path(tmp)/'test'
            sp.run(['gcc','-O2','-std=gnu11','-Wall','-Wextra','-Werror','-Wno-unused-function',
                    '-I',str(HERE/'launcher-01/source'),str(HERE/'screen_test.c'),'-o',str(exe)],check=True)
            data=sp.check_output([exe],cwd=tmp,timeout=5)
        result=report.decode(data)
        self.assertEqual(result['packets'],26)
        self.assertEqual(result['btn_down'],3)
        self.assertEqual(result['btn_up'],3)
        self.assertEqual({k for k,v in result['android_a'].items() if v},{'setup_complete','resumed_wizard'})
        self.assertEqual({k for k,v in result['android_b'].items() if v},{'setup_complete','provisioned','resumed_launcher'})
        self.assertRaises(ValueError,report.decode,data.replace(b'BRINPUT/2',b'BRINPUT/1'))
        self.assertRaises(ValueError,report.decode,data+b'anything')
        self.assertRaises(ValueError,report.sample,0x90000000)
        self.assertIsNone(report.sample(0))
        self.assertEqual(report.decode(b'BRINPUT/2 unavailable\n'),dict(status='unavailable'))
    def test_round_trip_missing(self):
        with TemporaryDirectory() as tmp:
            d=Path(tmp)
            with patch('builtins.print'):
                a=report.capture(None,d,lambda *a,**k:f'BRINPUT/2 {report.HEAD} 0 0 0 0 0 0 0\n'.encode())
            self.assertIsNone(a['android_a'])
            self.assertIsNone(a['android_b'])
            self.assertFalse(any(a['reader'].values()))
        with TemporaryDirectory() as tmp:
            def missing(*a,**k):
                raise TimeoutError
            with patch('builtins.print'):
                a=report.capture(None,Path(tmp),missing)
            self.assertEqual(a,dict(status='missing-or-invalid',exception='TimeoutError'))
            self.assertFalse((Path(tmp)/'input-wire.bin').exists())

if __name__=='__main__':
    if sys.argv[1:] not in ([],['--save']):
        raise ValueError('Usage: test_screen.py [--save]')
    suite=unittest.defaultTestLoader.loadTestsFromTestCase(TestProbe)
    result=unittest.TextTestRunner(verbosity=2).run(suite)
    if not result.wasSuccessful() or result.skipped or result.testsRun!=7:
        raise SystemExit(1)
    doc=dict(profile='observe-31e',offline=True,recorded_vm_console_sha256=RAW_SHA,tests=result.testsRun,
             linux_native_c=True,android_physical=False,
             files={key:sha256((HERE/key).read_bytes()).hexdigest() for key in
              ['test_screen.py','screen_flags.py','screen_test.c','screen_report.py','screen_wait.h','launcher-01/source/handoff/ram14/observer.h']})
    dest=HERE/'screen-tests.json'
    if dest.is_file():
        if doc!=json.loads(dest.read_bytes()):
            raise ValueError('Changed evidence')
    elif len(sys.argv)>1:
        with dest.open('x') as fh:
            json.dump(doc,fh,indent=2)
            fh.write('\n')
