"""Regression checks for the fixed status protocol. Does not touch the phone."""
from pathlib import Path
import json
import unittest
from tempfile import TemporaryDirectory
from unittest.mock import patch
import dispatch_report as dr
import input_flags as cfg

def wire(mask=511,a=1<<31,b=0):
    return f'BRINPUT/1 {dr.HEAD} {a} {b} {mask} 200 0 3 3\n'.encode()

class Tests(unittest.TestCase):
    def test_two_samples(self):
        got=dr.decode(wire(a=(1<<31)|1|(1<<27),b=(1<<31)|(1<<13)))
        self.assertEqual(sum(got["reader"].values()),9)
        self.assertTrue(got['android_a']['event_hub'])
        self.assertTrue(got['android_a']['indicator_enabled'])
        self.assertFalse(got['android_a']['dispatcher'])
        self.assertTrue(got['android_b']['dispatcher'])
        self.assertEqual(got['btn_down'],3)
        self.assertEqual(got['btn_up'],3)
        self.assertIsNone(dr.decode(wire())['android_b'])
        self.assertFalse(any(dr.decode(wire())['android_a'].values()))

    def test_invalid_records(self):
        for raw in (wire(a=1),wire(b=2**32),wire(b=9<<28),wire(mask=0),wire(mask=2),wire(mask=257),
                    wire(mask=512),wire()[:-1],wire()+b' ',wire().replace(b'200',b'0200'),
                    wire().replace(b'INPUT/1',b'INPUT/2'),wire()+wire(),b'hello\n'):
            with self.assertRaises(ValueError):
                dr.decode(raw)
        self.assertEqual(dr.decode(b'BRINPUT/1 unavailable\n'),dict(status='unavailable'))

    def test_bad_read_not_stored(self):
        with TemporaryDirectory() as tmp,patch('builtins.print'):
            dest=Path(tmp)
            result=dr.capture(None,dest,lambda *a,**kw:b'bad input\n')
            self.assertEqual(result['status'],'missing-or-invalid')
            self.assertEqual(list(dest.iterdir()),[dest/'input.json'])
            self.assertNotIn('bad input',(dest/'input.json').read_text())

    def test_valid_read(self):
        with TemporaryDirectory() as tmp,patch('builtins.print'):
            dest=Path(tmp)
            result=dr.capture(None,dest,lambda *a,**kw:wire())
            self.assertEqual(result,json.loads((dest/'input.json').read_bytes()))
            self.assertEqual((dest/'input-wire.bin').read_bytes(),wire())

    def test_shell(self):
        service=cfg.service()
        self.assertIn(b'    user shell\n',service)
        self.assertIn(b'    timeout_period 121\n',service)
        self.assertEqual(service.count(b'write /sys/kernel/bloodrose_input_status '),2)
        self.assertEqual(service.count(b'/system/bin/setprop debug.bloodrose.input.'),2)
        self.assertNotIn(b'cmd input',service)
        self.assertNotIn(b'/data/',service)
        self.assertNotIn(b'console console',service)
        self.assertEqual(len(set(k for k,_ in cfg.FLAGS)),28)

if __name__=='__main__':
    unittest.main()
