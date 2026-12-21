"""No hardware calls. Exercise manual mode even on a missing telemetry trailer."""
from unittest import TestCase, main
from unittest.mock import patch
from pathlib import Path
from tempfile import TemporaryDirectory
import json, hashlib, subprocess
import trial31 as t
import profile31 as p
from source_delta import changed, PINS, OBS as OBSERVER
SUP,MAIN=p.mode.SUP,p.mode.MAIN

class Manual(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.before=json.loads((p.ref.LAUNCHER/'compile.json').read_bytes())
        cls.after=json.loads((p.LAUNCHER/'compile.json').read_bytes())
        cls.control={k:(p.ref.LAUNCHER/'source'/k).read_bytes() for k in (*PINS,SUP,MAIN)}
    def test_control_must_be_exact(self):
        for name in PINS:
            with self.subTest(name=name),self.assertRaises(ValueError):
                changed({**self.control,name:self.control[name]+b' '})
        self.assertRaises(ValueError,changed,changed(self.control))
    def test_manual_metadata(self):
        p.validate_meta(self.after,self.before)
        for k,v in dict(observation_deadline_s=390,manual_exit=False,return_after_telemetry=True,
                        host_requested_reset=True,runtime_exit_returns_to_coloros=False,staging_limit_s=None,
                        handoff_guard_s=None,accounts_allowed=True,host_to_guest_command_channel=True,
                        captures_coordinates=True,captures_screenshots=True,diagnostic_max_after_barrier_ms=None,
                        flags_sha256="a"*64,immediate_parent_sha256='0'*64).items():
            with self.subTest(field=k),self.assertRaises(ValueError):
                p.validate_meta(self.after | {k:v},self.before)
    def test_no_new_channel(self):
        src=changed(self.control)
        self.assertNotEqual(src[OBSERVER],self.control[OBSERVER])
        self.assertIn(b"BRINPUT/2",src[OBSERVER])
        self.assertNotIn(b"BRINPUT/1",src[OBSERVER])
        self.assertEqual(src[MAIN],self.control[MAIN])
        self.assertEqual(src[SUP],self.control[SUP])
        self.assertNotIn(b'timerfd',src[SUP])
        self.assertNotIn(b'physical-observation-deadline',src[MAIN])
        self.assertIn(b'poll(events, 2, brcad.stopped ? -1 : 500)',src[OBSERVER])
        self.assertEqual([k for k,v in src.items() if v!=self.control[k]],list(PINS))
        for name in src:
            self.assertEqual((p.LAUNCHER/'source'/name).read_bytes(),src[name])
        for token in (b'read(',b'write(',b'reboot(',b'socket(',b'connect(',b'accept('):
            for name in (SUP,MAIN):
                self.assertEqual(self.control[name].count(token),src[name].count(token))
    def test_manual_fails_closed(self):
        with patch.object(subprocess,'Popen',side_effect=AssertionError('No USB or process in validation')):
            for name in ('../','physical-kernel31-client-20261220T033715Z','physical-kernel31-observe-x',''):
                self.assertRaises(ValueError,t.check_later,name)
            self.assertRaises(ValueError,p.launcher,31,p.ref.COMPILE31,p.ref.MANIFEST31)
    def test_no_return_on_telemetry(self):
        for rc in (0,1):
            with self.subTest(rc=rc),TemporaryDirectory(dir=p.HERE) as tmp, \
                 patch.object(subprocess,'Popen',side_effect=AssertionError('No subprocess in mock trial')), \
                 patch.object(t,'ROOT',Path(tmp)),patch.object(t,'dependencies') as deps, \
                 patch.object(t,'review'),patch.object(t,'only_coloros'),patch.object(t.runner,'preflight'), \
                 patch.object(t,'package',return_value={'candidate_sha256':'mock'}),patch.object(t,'recent'), \
                 patch.object(t.target,'read') as boot,patch.object(t,'wait_bootloader'), \
                 patch.object(t,'apply_once') as apply,patch.object(t,'bootloader_identity'), \
                 patch.object(t.installer,'query',return_value="Rebooting into recovery OKAY") as ask, \
                 patch.object(t,'confirm_return') as confirm,patch('builtins.print'):
                deps.return_value.validate31.return_value={'candidate_sha256':'mock'}
                deps.return_value.collect31.return_value=rc
                self.assertEqual(t.run_trial(),rc)
                apply.assert_called_once()
                boot.assert_called_once_with("reboot","bootloader")
                ask.assert_called_once_with("-s",t.SERIAL,"reboot","recovery")
                confirm.assert_not_called()
    def test_real_wait_receipt_when_available(self):
        file=p.HERE/'wait-405.json'
        if not file.is_file():
            self.skipTest('Run WSL test_wait.py --long')
        report=json.loads(file.read_bytes())
        self.assertFalse(report['physical'])
        self.assertTrue(report['linux_namespaces'])
        self.assertTrue(report['elapsed_beyond_old_limit'])
        self.assertGreaterEqual(report['duration_ms'],405000)
        self.assertEqual(report['requested_s'],405)
        self.assertEqual(report['child_status'],41)
        self.assertEqual(report['observer_stopped'],1)
        self.assertEqual(report['supervisor_sha256'],self.after['pinned_source_sha256'][SUP])
        self.assertEqual(report['observer_sha256'],self.after['pinned_source_sha256'][OBSERVER])
        self.assertEqual(report['test_sha256'],hashlib.sha256((p.MANUAL/'wait_test.c').read_bytes()).hexdigest())

if __name__=='__main__':
    main()
