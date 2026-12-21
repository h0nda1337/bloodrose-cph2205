"""Read the two receipts and exercise guest.py's input checks only. No mounts or guest startup."""
from copy import deepcopy
from dataclasses import replace
from hashlib import sha256
import json
from unittest import TestCase, main
from unittest.mock import patch

import build_fast as b

OUTPUT = b.HERE/"image-01"
PIN = "69857dbfc4732891d78dbf139141948d63a06fdab90e033716ee364b266d73bd"
GUEST = "be76929bd309a5d426a2aa2754ef2785d4dad5e4403db3c1c0ce6f9c71bb69a7"


def pinned(path,pin):
    result = path.read_bytes()
    b.need(path.resolve() == path and sha256(result).hexdigest() == pin, "Bad pin "+str(path))
    return result


class Overlay(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.old = json.loads(pinned(b.OLD/"verification.json",b.PROOF33))
        cls.new = json.loads(pinned(OUTPUT/"verification.json", PIN))
        cls.build = json.loads(pinned(b.TRIAL/"build.json", b.BUILD))

    def test_exact_vm33_change(self):
        self.assertEqual(b.compare33(self.old, self.new, self.build), self.new["comparison_to_vm33"])
        self.assertEqual(self.old["image_bytes"], self.new["image_bytes"])
        self.assertEqual(self.old["bundle_bytes"], self.new["bundle_bytes"])
        self.assertEqual(self.new["metadata"]["size"]-self.old["metadata"]["size"], -1192)
        self.assertEqual(self.new["provider_check"]["libcrypto_sha256"], b.CRYPTO)
        self.assertEqual(self.new["provider_check"]["added_imports"], ["SHA256"])
        self.assertEqual(self.new["provider_check"]["removed_imports"], [])

    def test_reject_extra_changes(self):
        for key,field,value in (("bootanimation","size",1), ("bootanimation","uid",1000),
                                ("bootanimation","mtime_ns",0), ("bootanimation","xattrs",{}),
                                ("bootanimation","mode","0777"), ("bootanimation","selinux","other"),
                                ("surfaceflinger","sha256","0"*64), (".","size",0), ("hw","size",0),
                                ("hw/bloodrose-libgui.so","gid",1234)):
            with self.subTest(key=key,field=field), self.assertRaises(ValueError):
                new = deepcopy(self.new)
                new["entries"][key][field] = value
                b.compare33(self.old, new, self.build)
        for change in (lambda r:r["volumes"]["graphics"].update(bytes=1),
                       lambda r:r["needed"].remove("libcrypto.so"),
                       lambda r:r["needed"].append("libGLESv2.so"),
                       lambda r:r["entries"].pop("surfaceflinger"),
                       lambda r:r["entries"].update(unexpected={})):
            with self.subTest(mutation=change.__code__.co_firstlineno), self.assertRaises(ValueError):
                new = deepcopy(self.new)
                change(new)
                b.compare33(self.old, new, self.build)

    def test_original_guest_reader(self):
        # Load independently from the overlay builder. Their two 'transport' modules have different APIs.
        file = b.APP/"guest.py"
        pinned(file, GUEST)
        spec = b.spec_from_file_location("read_vm_inputs", file)
        guest = b.module_from_spec(spec)
        spec.loader.exec_module(guest)
        old = json.loads(pinned(b.OLD/"manifest.json",self.old["manifest_sha256"]))["volumes"]
        actual = json.loads(pinned(OUTPUT/"manifest.json",self.new["manifest_sha256"]))["volumes"]
        self.assertEqual(actual[:4],old[:4])
        source = tuple(replace(v, path=b.ROOT/row["path"],sha=row["sha256"],size=row["bytes"]) if i<4 else v
                       for i,(v,row) in enumerate(zip(guest.base.VOLUMES, old, strict=True)))
        with patch.multiple(guest, OVERLAY=OUTPUT, PIN=PIN, PIE=b.TRIAL/"bootanimation", NATIVE=b.PLAYER):
            previous, proof, image = guest.inputs()
            self.assertEqual(proof,self.new)
            self.assertEqual(image,OUTPUT/self.new["image"])
            self.assertEqual(previous["bundle_sha256"], self.old["control_bundle_sha256"])
            changed = guest.private(source)
            self.assertEqual(guest.base.bundle_digest(changed),proof["bundle_sha256"])
            for v,row in zip(changed,actual,strict=True):
                self.assertEqual((v.name,v.path,v.sha,v.size,v.witness),
                                 (row["name"],b.ROOT/row["path"],row["sha256"],row["bytes"],row["witness"]))
            with patch.object(guest, "PIN", b.PROOF33), self.assertRaises(ValueError):
                guest.inputs()


if __name__ == "__main__":
    main(verbosity=2)
