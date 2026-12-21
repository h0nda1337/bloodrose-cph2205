"""Run the original offline installer tests against the new RRO preview."""
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch
import json
import unittest
import themed
import test_trial25 as parent
from themed import assets, profile, COMPILE, MANIFEST


class Preview(parent.Offline):
    def test_live_format(self):
        with patch.multiple(parent.t,review=themed.review, package=themed.package, verify_image=themed.verify_image):
            # Select the new receiver once, before patching the host's own loader.
            receiver=themed.dependencies()
            with patch.object(parent.t, "dependencies", return_value=receiver):
                super().test_live_format()


class Palette(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.folder,cls.meta,cls.vol=profile.launcher(25,COMPILE,MANIFEST)
        cls.elf=(cls.folder/cls.meta["binary"]).read_bytes()

    def test_quota_only(self):
        old=(assets.PARENT/"source"/assets.TRANSITION).read_bytes()
        new=(self.folder/"source"/assets.TRANSITION).read_bytes()
        self.assertEqual(new, assets.change_transition(old))
        self.assertRaises(ValueError, assets.change_transition,new)
        self.assertEqual(new.count(assets.NEW),1)
        self.assertNotIn(assets.LIMIT,self.elf)

    def test_altered_launcher(self):
        for metadata in (dict(accounts_allowed=True),dict(data_tmpfs_mib=192),
                         dict(rro_sha256='a'*64),dict(composer_sha256='0'*64)):
            with self.assertRaises(ValueError):
                themed.validate_delta(self.meta|metadata,self.elf,self.vol)
        with self.assertRaises(ValueError):
            themed.validate_delta(self.meta,self.elf.replace(assets.NEW,assets.LIMIT),self.vol)
        with self.assertRaises(ValueError):
            themed.validate_delta(self.meta,self.elf,tuple(reversed(self.vol)))

    def test_only_new_apks(self):
        _,gpu=assets.inputs()
        self.assertEqual(len(gpu["inventory"]),111)
        self.assertEqual(gpu["rro"]["manifest_sha256"],assets.RRO_SHA)
        self.assertEqual(gpu["bundle_bytes"],themed.SIZE)
        self.assertEqual(gpu["bundle_sha256"],themed.BUNDLE)
        self.assertEqual(gpu["composer_sha256"],self.meta["composer_sha256"])

if __name__=='__main__':
    unittest.main()

