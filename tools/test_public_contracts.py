#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause
# Copyright (c) 2026 h0nda1337
"""Synthetic offline identity, source-lineage, framing and cached-field checks."""
import copy
import importlib.util
import json
import os
from pathlib import Path
import re
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.dont_write_bytecode=True
ROOT=Path(__file__).resolve().parents[1]
DIAG=ROOT/'diagnostics'
sys.path.insert(0,str(DIAG))
from bloodrose_identity import HOST_TEST_SERIAL, load_identity, required_identity


def load_module(name,path):
    spec=importlib.util.spec_from_file_location(name,path)
    module=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class PublicContracts(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp=tempfile.TemporaryDirectory(prefix='bloodrose-public-unit-')
        cls.config=Path(cls.temp.name)/'identity.json'
        cls.config.write_text(json.dumps({'model':'CPH2205','serial':HOST_TEST_SERIAL,'host_test_only':True}))
        cls.env=patch.dict(os.environ,{'BLOODROSE_IDENTITY_CONFIG':str(cls.config)})
        cls.env.start()
        cls.inspector=load_module('public_observe_inspector',DIAG/'probe-source-v4-mt6360-observe/inspect_raw_reply.py')
    @classmethod
    def tearDownClass(cls):
        cls.env.stop();cls.temp.cleanup()

    def test_no_default_identity(self):
        with patch.dict(os.environ,{},clear=True):
            with self.assertRaises(RuntimeError):required_identity()

    def test_fixture_rejected_for_device_or_production(self):
        with self.assertRaises(ValueError):load_identity(self.config,allow_test=False)
        self.assertTrue(load_identity(self.config,allow_test=True)['host_test_only'])

    def test_fixture_blocks_all_packers_before_input_reads(self):
        for name,relative in [('legacy1','probe-source/build_probe.py'),('legacy2','probe-source-v2/build_probe.py'),
                              ('observe_template','probe-source-v4-mt6360-observe/build_probe_template.py'),
                              ('observe_pinned','probe-source-v4-mt6360-observe/build_probe.py')]:
            module=load_module('public_packer_'+name,DIAG/relative)
            with self.subTest(packer=name),self.assertRaisesRegex(ValueError,'Host fixture'):
                module.build(None)

    def test_wildcards_duplicates_and_wrong_model_rejected(self):
        path=Path(self.temp.name)/'bad.json'
        for raw in ['{"model":"CPH2205","serial":"*","host_test_only":false}',
                    '{"model":"OTHER","serial":"UNITTESTIDONLY","host_test_only":false}',
                    '{"model":"CPH2205","serial":"UNITTESTIDONLY","serial":"UNITTESTIDONLY","host_test_only":false}']:
            path.write_text(raw)
            with self.assertRaises(ValueError):load_identity(path)

    def test_four_programs_and_warm_repeat_preserved(self):
        source=(DIAG/'probe-source-v4-mt6360-observe/capture_init.c').read_text()
        parent=(DIAG/'history/collector-crc-security.c').read_text()
        reverse=source.replace('"/bin/mt6360-observe-sysfs"','"/bin/i2c-crc"').replace('"mt6360_observe"','"i2c_crc"').replace('mt6360_observe_skipped=','i2c_crc_skipped=')
        self.assertEqual(reverse,parent)
        labels=re.findall(r'run_fixed_command\(report, "([a-z0-9_]+)"',source)
        self.assertEqual(labels,['linker_help','warm_linker_help','toybox_uname','bpf_probe','mt6360_observe'])
        self.assertNotIn('gralloc-hmi',source)

    def test_synthetic_framing_and_no_header_resync(self):
        base=self.inspector.V1
        raw=base.BEGIN
        for name in base.NAMES:
            data=b'80\n' if name=='battery.txt' else b'HOST_SYNTHETIC_NOT_DEVICE_DATA'
            raw+=('FILE %s %d\n'%(name,len(data))).encode()+data+b'\n'
        raw+=base.END
        report,parts=base.inspect(raw)
        self.assertEqual(report['status'],'strict_frame_complete')
        self.assertEqual(set(parts),set(base.NAMES))
        broken=re.sub(rb'FILE runtime\.dtb [0-9]+\n',b'FILE runtime.dtb 29000\n',raw,count=1)
        report,_=base.inspect(broken)
        self.assertNotEqual(report['status'],'strict_frame_complete')

    def fields(self):
        text=(DIAG/'helpers/observe/expected-stdout.example.txt').read_text().splitlines()
        fields={}
        for line in text[1:]:
            key,value=line.split('=',1);key=key.removeprefix('mt6360_observe_')
            fields[key]=self.inspector.child_field_value('mt6360_observe',key,value)
        fields.update(exit_status=0,parent_kill_attempted='no')
        return fields

    def test_canonical_cached_values_are_accepted_as_mock_only(self):
        result=self.inspector.observe_outcome({'fields':self.fields()},True)
        self.assertTrue(result['successful_cached_observation'])
        self.assertEqual(result['userspace_I2C_transactions_performed_by_helper'],0)
        self.assertEqual([r['host_decoded_setting_microvolts'] for r in result['rails']],[3000000,2950000])

    def test_wrong_hex_counters_class_and_child_exit_are_rejected(self):
        variants=[('ldo_04_07','0080012D'),('ldo_0f','2'),('pmu_id','53'),('providers',3),
                  ('read_transactions',6),('denied_changes',1),('valid_ops_mask',1),
                  ('ldo5_class','regulator.10'),('exit_status',1),('parent_kill_attempted','yes'),
                  ('ldo3_nominal_microvolts',3300000),('sample','live')]
        for key,value in variants:
            fields=self.fields();fields[key]=value
            with self.subTest(key=key):
                self.assertFalse(self.inspector.observe_outcome({'fields':fields},True)['successful_cached_observation'])
        self.assertFalse(self.inspector.observe_outcome({'fields':self.fields()},False)['successful_cached_observation'])


if __name__=='__main__':
    unittest.main(verbosity=2)
