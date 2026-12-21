"""Offline checks for the header and the six heap properties."""
import json
import sys
import unittest

sys.dont_write_bytecode = True
import generate_heap as gen

SUFFIX = (b'dalvik.vm.heapstartsize=16m\n'
          b'dalvik.vm.heapgrowthlimit=256m\n'
          b'dalvik.vm.heapsize=512m\n'
          b'dalvik.vm.heaptargetutilization=0.5\n'
          b'dalvik.vm.heapminfree=8m\n'
          b'dalvik.vm.heapmaxfree=32m\n')


class HeapAssets(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.base, cls.parent, cls.rc = gen.inputs()
        cls.header = gen.OUTPUT.read_bytes()
        cls.result = gen.decode(cls.header)
        cls.report = gen.REPORT.read_bytes()
        cls.info = json.loads(cls.report)

    def test_exact_suffix_and_bytes(self):
        self.assertEqual(gen.extract(self.rc), SUFFIX)
        self.assertEqual(self.result[gen.PROP], self.base[gen.PROP] + SUFFIX)
        self.assertEqual(len(self.result[gen.PROP]), 416)
        self.assertEqual(list(self.base), list(self.result))
        self.assertEqual([k for k in self.base if self.result[k] != self.base[k]], [gen.PROP])
        self.assertTrue(all(b'ddrsize.range' not in value and b'init.md.rc' not in value
                            for value in self.result.values()))

    def test_reproducible(self):
        self.assertEqual(gen.build(), (self.header, self.report))
        self.assertEqual(gen.encode(self.result), self.header)
        self.assertEqual(self.info['assets'], gen.inventory(self.result))
        self.assertEqual(self.info['header_sha256'], gen.digest(self.header))
        self.assertEqual(self.info['header_bytes'], len(self.header))
        self.assertEqual(self.info['parent_sha256'], self.parent['header_sha256'])
        self.assertEqual(self.info['heap_profile']['suffix_sha256'], gen.digest(SUFFIX))

    def test_preserved_mounts_and_policy(self):
        for key in ('required_file_bindings_from_graphics', 'graphics_evidence_sha256',
                    'graphics_source_sha256', 'imports', 'audio_module', 'fstab_selector',
                    'physical_policy_sha256'):
            self.assertEqual(self.info[key], self.parent[key])
        self.assertEqual(len(self.info['required_file_bindings_from_graphics']), 6)

    def test_reject_wrong_profile(self):
        rows = self.rc.splitlines()
        for i, line in ((1101, b''), (1102, rows[1103]), (1103, rows[1103].replace(b'256m', b'192m')),
                        (1104, rows[1104] + b' 1'), (1107, b''), (1108, b'  setprop extra 1')):
            with self.subTest(row=i+1), self.assertRaises(ValueError):
                gen.extract(b'\n'.join(rows[:i] + [line] + rows[i+1:]))

    def test_reject_profile_drift(self):
        for bad in (SUFFIX[:-1], SUFFIX + b'\n', SUFFIX + SUFFIX, SUFFIX.replace(b'\n', b'\r\n'),
                    SUFFIX + b'ro.boot.ddrsize.range=[6144,)\n', SUFFIX + b'ro.hardware=other\n'):
            with self.subTest(suffix=bad), self.assertRaises(ValueError):
                gen.validate(self.base, self.result | {gen.PROP: self.base[gen.PROP] + bad}, self.rc)
        for key in ('bloodrose/zygote.rc', 'bloodrose/init.rc', 'vendor/etc/init/init.md.rc'):
            with self.subTest(key=key), self.assertRaises(ValueError):
                gen.validate(self.base, self.result | {key: b'\n'}, self.rc)

    @unittest.skipUnless(sys.platform == 'linux', 'libsepol check runs in WSL')
    def test_physical_property_permissions(self):
        sys.path.insert(0, str(gen.ROOT / 'drm-cadence-01'))
        from check_access import query
        target = 'object_r:dalvik_config_prop'
        rules = [(d, target, 'property_service', 'set') for d in ('init', 'vendor_init')]
        rules += [(d, target, 'file', 'open read getattr map') for d in ('zygote', 'system_server')]
        answers = query(gen.POLICY, rules)
        self.assertEqual(len(answers), 10)
        self.assertTrue(all(answers.values()), answers)


if __name__ == '__main__':
    unittest.main(verbosity=2)
