#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause
"""Offline rejection tests using in-memory copies of the resolved profile."""
import copy
import struct
import sys
from tempfile import TemporaryDirectory
from pathlib import Path
import unittest

sys.dont_write_bytecode = True
import prepare_touch_overlay as touch


class TestTouch(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.mux = touch.load(touch.REF / 'cph2205-ft3518-transport-02/verify_mux_overlay.py',
                             'f5569ed475cd98b962395bff11c5bb8a8f484e93d2022454ce3aa8b8045ce1f0')
        cls.dt = cls.mux.input_parser()
        base = cls.dt.table(touch.pin(cls.mux.DT04 / 'dtb.table', touch.DTB_SHA))[1][0][1]
        cls.bus = cls.mux.BUS
        cls.ft = cls.bus + '/Focaltech@38'
        with TemporaryDirectory(dir=touch.HERE) as tmp:
            path = Path(tmp)
            dtb, merged = path / 'base.dtb', path / 'merge.dtb'
            dtb.write_bytes(base)
            def merge(overlay):
                cls.mux.run('fdtoverlay', '-i', dtb, '-o', merged, overlay)
                return cls.dt.fdt(merged.read_bytes())
            cls.before = merge(cls.mux.OUTPUT)
            cls.after = merge(touch.OUTPUT)

    def test_scope(self):
        touch.verify_delta(self.before, self.after, self.ft)
        touch.check_pins(self.dt, self.mux, self.after)
        self.assertEqual([i for i in range(10) if self.dt.table(touch.TABLE.read_bytes())[1][i][1]
                          == touch.OUTPUT.read_bytes()], [9])

    def test_reject_unsafe_variants(self):
        for node, key, val in [
                (self.ft, 'interrupts', struct.pack('>4I', 1, 2, 1, 0)),
                (self.ft, 'interrupts-extended', b''),
                (self.ft, 'high_resolution_support_x8', b''),
                (self.ft, 'compatible', b'focaltech,fts\0'),
                (self.ft, 'status', b'disabled\0'),
                (self.ft, 'reset-gpio', struct.pack('>3I', 36, 58, 1)),
                (self.ft, 'vdd-supply', b'\0' * 4),
                (self.bus + '/gt1151@14', 'status', b'okay\0'),
                (self.bus, 'pinctrl-0', self.after[self.bus]['pinctrl-1']),
                (self.mux.MUX + '/pins_cmd_dat', 'pinmux', struct.pack('>2I', 0x3300, 0x3400))]:
            with self.subTest(node=node, key=key):
                changed = copy.deepcopy(self.after)
                changed[node][key] = val
                with self.assertRaises((ValueError, KeyError)):
                    touch.check_pins(self.dt, self.mux, changed)
                with self.assertRaises(ValueError):
                    touch.verify_delta(self.before, changed, self.ft)


if __name__ == '__main__':
    unittest.main()
