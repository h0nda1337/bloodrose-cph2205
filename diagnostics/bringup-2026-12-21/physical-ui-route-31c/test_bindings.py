"""Independent, offline rejection cases for the private client bindings."""
from pathlib import Path
from hashlib import sha256
from tempfile import TemporaryDirectory
import json
import unittest
import profile31 as p
from client_volumes import ui, route, adapter

OLD=p.ROOT/'physical-ui-route-31b/launcher-01'
OLD_MANIFEST='6653d23c26baa47f77481ccee5aa83e9736dec0a0c1e0fa588c3aa84433f5129'

class Routes(unittest.TestCase):
    def setUp(self):
        self.selected=ui.load_pins(p.LAUNCHER/'manifest.json',p.MANIFEST31,p.LAUNCHER/'compile.json',p.COMPILE31)

    def test_old_profile_isolated(self):
        first=p.base.volumes.load_manifest(OLD/'manifest.json',OLD_MANIFEST)
        self.assertEqual([v.name for v,w in zip(first,self.selected,strict=True) if v!=w],['private-graphics'])
        self.assertEqual(first[4].sha,route.OLD)
        self.assertEqual(self.selected[4].sha,route.NEW)
        self.assertRaises(ValueError,ui.load_manifest,OLD/'manifest.json',OLD_MANIFEST)
        self.assertRaises(ValueError,p.base.volumes.load_manifest,p.LAUNCHER/'manifest.json',p.MANIFEST31)
        self.assertRaises(ValueError,route.select,self.selected)
        self.assertRaises(ValueError,route.select,first[::-1])

    def test_rehashed_wrong_overlay(self):
        # Even if a changed manifest's outer digest is supplied, the profile
        # still insists on the canonical private image, length and witness.
        with TemporaryDirectory(dir=p.HERE) as d:
            for i,(field,bad) in enumerate((('sha256',route.OLD),('bytes',5775360),('path','../unexpected'),
                    ('name','graphics'),('witness','client64.so'))):
                doc=ui.manifest_for(self.selected)
                doc['volumes'][4][field]=bad
                f=Path(d)/str(i)
                data=json.dumps(doc).encode()
                f.write_bytes(data)
                self.assertRaises(ValueError,ui.load_manifest,f,sha256(data).hexdigest())

    def test_old_storage_and_controls(self):
        old=json.loads((OLD/'compile.json').read_bytes())
        new=json.loads(p.read(p.LAUNCHER/'compile.json',p.COMPILE31))
        self.assertEqual(set(new)-set(old),{'private_route_proof_sha256'})
        self.assertEqual(new['private_route_proof_sha256'],route.PROOF)
        self.assertEqual({k for k,v in old.items() if v!=new[k]}, {'scope','pinned_source_sha256','elf_sha256',
                         'elf_bytes','manifest_sha256','provisional_bundle_sha256','provisional_bundle_bytes'})
        self.assertEqual({k for k,v in old['pinned_source_sha256'].items() if v!=new['pinned_source_sha256'][k]},
                         {'handoff/layout.h','volume_pins.h'})
        self.assertEqual(new['data_tmpfs_mib'],768)
        self.assertFalse(new['accounts_allowed'])

    def test_no_event_injection(self):
        compiled=json.loads(p.read(p.LAUNCHER/'compile.json',p.COMPILE31))
        elf=p.read(p.LAUNCHER/compiled['binary'],p.ELF31)
        for marker in (b'cmd input',b'BR_VM_LANGUAGE_',b'br-language-preview',b'BR_VM_INPUT_REPORT',b'input tap'):
            self.assertNotIn(marker,elf)
        for marker in (b'client64.so',b'client32.so',b'system/lib64/libgui.so',b'system/lib/libgui.so'):
            self.assertIn(marker,elf)

    def test_guest_bindings_only(self):
        old=(OLD/'source/handoff/layout.h').read_bytes()
        new=(p.LAUNCHER/'source/handoff/layout.h').read_bytes()
        self.assertEqual(adapter.layout(old),new)
        self.assertRaises(ValueError,adapter.layout,new)
        self.assertRaises(ValueError,adapter.layout,old+old)
        self.assertIn(b'unsigned long flags = MS_RDONLY | MS_NODEV',new)
        self.assertIn(b'stored.st_ino != input.st_ino',new)
        self.assertEqual(new.count(b'{4, "client'),2)

if __name__=='__main__':
    unittest.main()
