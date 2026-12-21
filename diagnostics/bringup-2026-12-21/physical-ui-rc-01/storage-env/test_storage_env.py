"""Offline checks for the storage variables and aliases in the physical RC."""
import json
import sys
import unittest

sys.dont_write_bytecode = True
import generate_storage_env as gen


class StorageEnv(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.base, cls.parent, cls.env, cls.rc = gen.inputs()
        cls.header = gen.HEADER.read_bytes()
        cls.report = gen.REPORT.read_bytes()
        cls.info = json.loads(cls.report)
        cls.result = gen.decode(cls.header)
        cls.old = cls.base[gen.INIT]
        cls.new = cls.result[gen.INIT]

    def test_exact_changes(self):
        exports = b'    export ANDROID_STORAGE /storage\n    export EXTERNAL_STORAGE /sdcard\n'
        links = (b'    symlink /storage/self/primary /mnt/sdcard\n'
                 b'    symlink /mnt/user/0/primary /mnt/runtime/default/self/primary\n')
        self.assertEqual(gen.storage(self.env, self.rc), (exports, links))
        self.assertEqual(self.new.count(gen.EARLY + exports), 1)
        self.assertEqual(self.new.count(gen.VOLUME + links + b'    start vold\n'), 1)
        self.assertEqual(self.new.replace(exports, b'').replace(links, b''), self.old)
        self.assertEqual(len(self.new) - len(self.old), 184)
        self.assertEqual(self.info['storage_env']['exports_and_aliases_sha256'], gen.digest(exports + links))
        self.assertNotIn(b'symlink /storage/self/primary /sdcard\n', self.new)

    def test_roundtrip(self):
        self.assertEqual(gen.build(), (self.header, self.report))
        self.assertEqual(gen.encode(self.result), self.header)
        self.assertEqual(self.info['assets'], gen.inventory(self.result))
        self.assertEqual(self.info['header_sha256'], gen.digest(self.header))
        self.assertEqual(self.info['header_bytes'], len(self.header))
        self.assertEqual(self.info['parent_sha256'], self.parent['header_sha256'])

    def test_same_mirror_and_security(self):
        self.assertEqual(list(self.result), list(self.base))
        self.assertEqual([k for k in self.base if self.result[k] != self.base[k]], [gen.INIT])
        for key in ('required_file_bindings_from_graphics', 'heap_profile', 'physical_policy_sha256',
                    'graphics_evidence_sha256', 'data_mirror', 'audio_module', 'imports', 'fstab_selector'):
            self.assertEqual(self.info[key], self.parent[key])
        self.assertEqual(self.info['storage_env']['launcher_requires_symlink'],
                         {'/sdcard': '/storage/self/primary'})

    def test_reject_anchor_and_source_drift(self):
        for raw in (self.old.replace(gen.VOLUME, b''), self.old.replace(gen.EARLY, b''),
                    self.old + gen.VOLUME, self.old + gen.EARLY, self.new):
            with self.assertRaises(ValueError):
                gen.change(raw, self.env, self.rc)
        with self.assertRaises(ValueError):
            gen.storage(self.env.replace(b'/sdcard', b'/mnt/sdcard'), self.rc)
        with self.assertRaises(ValueError):
            gen.storage(self.env, self.rc.replace(b'/mnt/user/0/primary', b'/mnt/user/1/primary'))

    def test_reject_other_changes(self):
        for key, data in [(gen.INIT, self.new.replace(b'/mnt/sdcard', b'/mnt/extra')),
                          (gen.INIT, self.new + b'    start vold\n'),
                          ('vendor/build.prop', b''), ('bloodrose/storage.rc', b'')]:
            with self.assertRaises(ValueError):
                gen.validate(self.base, self.result | {key: data}, self.env, self.rc)

    @unittest.skipUnless(sys.platform == 'linux', 'VM module import requires WSL')
    def test_matches_vm_function(self):
        path = gen.ROOT / 'recovery-volume-bundle-01/handoff/ram14/framework-advance-01'
        sys.path.insert(0, str(path))
        import vm_storage_env
        self.assertEqual(vm_storage_env.change(self.old), self.new)
        self.assertEqual(vm_storage_env.storage(self.env, self.rc), gen.storage(self.env, self.rc))


if __name__ == '__main__':
    unittest.main(verbosity=2)
