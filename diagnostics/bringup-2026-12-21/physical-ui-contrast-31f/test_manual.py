"""No hardware calls. Exercise manual mode even on a missing telemetry trailer."""
from unittest import TestCase, main
from unittest.mock import patch
from pathlib import Path
from tempfile import TemporaryDirectory
import json, hashlib, subprocess
import trial31 as t
import profile31 as p
from source_delta import OBS as OBSERVER
SUP,MAIN=p.mode.SUP,p.mode.MAIN

class Manual(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.before=json.loads((p.ref.LAUNCHER/'compile.json').read_bytes())
        cls.after=json.loads((p.LAUNCHER/'compile.json').read_bytes())
        cls.control={k:(p.ref.LAUNCHER/'source'/k).read_bytes() for k in cls.before['pinned_source_sha256']}
        cls.changed={k:(p.LAUNCHER/'source'/k).read_bytes() for k in cls.after['pinned_source_sha256']}
    def test_control_must_be_exact(self):
        p.check_delta(self.control,self.changed)
        for name in self.changed:
            with self.subTest(name=name),self.assertRaises(ValueError):
                p.check_delta(self.control,{**self.changed,name:self.changed[name]+b' '})
        self.assertRaises(ValueError,p.check_delta,self.control,self.control)
        self.assertRaises(ValueError,p.check_delta,self.control,self.changed | {'extra':b''})
    def test_new_graphics_only(self):
        _,_,before=p.ref.launcher(31,p.ref.COMPILE31,p.ref.MANIFEST31)
        _,_,after=p.launcher(31,p.COMPILE31,p.MANIFEST31)
        self.assertEqual([v.name for v,w in zip(before,after,strict=True) if v!=w],['graphics'])
        self.assertEqual(after[3].sha,p.GPU['image_sha256'])
        self.assertEqual(after[3].size,before[3].size+4096)
        self.assertEqual(self.before['idc_sha256'],p.GPU['idc_sha256'])
        self.assertEqual(p.volumes.pins_header(after).encode('ascii'),self.changed['volume_pins.h'])
        self.assertEqual(after[4].sha,p.ref.route.NEW)
        self.assertEqual(p.BUNDLE_BYTES,p.ref.BUNDLE_BYTES+4096)
    def test_manual_metadata(self):
        p.validate_meta(self.after,self.before)
        for k,v in dict(observation_deadline_s=390,manual_exit=False,return_after_telemetry=True,
                        host_requested_reset=True,runtime_exit_returns_to_coloros=False,staging_limit_s=None,
                        handoff_guard_s=None,accounts_allowed=True,host_to_guest_command_channel=True,
                        captures_coordinates=True,captures_screenshots=True,diagnostic_max_after_barrier_ms=None,
                        flags_sha256='a'*64,immediate_parent_sha256='0'*64,rro_sha256='b'*64,
                        graphics_evidence_sha256='c'*64,composer_sha256='d'*64,manifest_sha256=p.ref.MANIFEST31,
                        provisional_bundle_bytes=p.ref.BUNDLE_BYTES,graphics_changed_sources=[]).items():
            with self.subTest(field=k),self.assertRaises(ValueError):
                p.validate_meta(self.after | {k:v},self.before)
    def test_no_new_channel(self):
        src=self.changed
        self.assertEqual(src[OBSERVER],self.control[OBSERVER])
        self.assertIn(b"BRINPUT/2",src[OBSERVER])
        self.assertNotIn(b"BRINPUT/1",src[OBSERVER])
        self.assertEqual(src[MAIN],self.control[MAIN])
        self.assertEqual(src[SUP],self.control[SUP])
        self.assertNotIn(b'timerfd',src[SUP])
        self.assertNotIn(b'physical-observation-deadline',src[MAIN])
        self.assertIn(b'poll(events, 2, brcad.stopped ? -1 : 500)',src[OBSERVER])
        self.assertEqual([k for k,v in src.items() if v!=self.control[k]],['volume_pins.h'])
        for name in src:
            self.assertEqual((p.LAUNCHER/'source'/name).read_bytes(),src[name])
        for token in (b'read(',b'write(',b'reboot(',b'socket(',b'connect(',b'accept('):
            for name in (SUP,MAIN):
                self.assertEqual(self.control[name].count(token),src[name].count(token))
    def test_manual_fails_closed(self):
        with patch.object(subprocess,'Popen',side_effect=AssertionError('No USB or process in validation')):
            for name in ('../','physical-kernel31-client-20261220T033715Z','physical-kernel31-contrast-x',''):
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
        file=p.OBS_DIR/'wait-405.json'
        p.read(file,'f6c336c241dcbb2c0ebff2a0234e0bac7ee5b14593915e9f84c34e9374ec0c73')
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
