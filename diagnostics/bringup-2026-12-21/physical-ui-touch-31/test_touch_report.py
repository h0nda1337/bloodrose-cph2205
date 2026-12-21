"""Offline, no serial device or Android image needed."""
from unittest import TestCase
from tempfile import TemporaryDirectory
from pathlib import Path
from touch_report import HEAD, LIMIT, capture, decode
import json

def sample(**changes):
    data=[HEAD,2,1,0,110,97,12,11,1,1,1,71,0,1,30,5]
    for key,value in changes.items():
        data[int(key[1:])]=value
    return ('BRTCH/2 '+' '.join(map(str,data))+'\n').encode()

class Capture(TestCase):
    def test_counts(self):
        result=decode(sample())
        self.assertEqual(result['counters']['presses'],1)
        self.assertEqual(result['stop_reason'],'none')
        self.assertEqual(decode(sample(w12=1))['stop_reason'],'report')
        self.assertEqual(decode(b'BRTCH/2 unavailable\n'),{'status':'unavailable'})
    def test_reject(self):
        for raw in (b'',b' '*200,sample()[:-1],sample()+b'x',sample(w0=1),sample(w1=1),
                    sample(w4=40001),sample(w3=-1),sample(w2=2**32),sample(w5=101),
                    sample(w12=7),sample(w13=2),sample(w14=98),sample(w15=31),sample().replace(b"BRTCH/2",b"BRTCH/1"),sample(w7=13),sample(w8=12)):
            with self.assertRaises(ValueError):
                decode(raw)
    def test_read_once(self):
        calls=[]
        def read(conn,end,limit):
            calls.append(limit)
            return sample()
        with TemporaryDirectory() as d:
            p=Path(d)
            value=capture(None,p,read)
            self.assertEqual(value,json.loads((p/'touch.json').read_bytes()))
            self.assertEqual(value,decode((p/'touch-wire.bin').read_bytes()))
            self.assertEqual(calls,[LIMIT])
    def test_no_untrusted_log(self):
        with TemporaryDirectory() as d:
            p=Path(d)
            self.assertEqual(capture(None,p,lambda *a,**kw:b'unexpected\n')['status'],'missing-or-invalid')
            self.assertFalse((p/'touch-wire.bin').exists())
            self.assertNotIn('unexpected',(p/'touch.json').read_text())
