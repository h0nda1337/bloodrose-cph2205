"""Offline checks for the #22 data mirror init actions."""
import json
import sys
import unittest

sys.dont_write_bytecode = True
import generate_mirror as gen


class MirrorAssets(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.base, cls.parent, cls.raw = gen.inputs()
        cls.header = gen.HEADER.read_bytes()
        cls.updated = gen.decode(cls.header)
        cls.report = gen.REPORT.read_bytes()
        cls.info = json.loads(cls.report)
        cls.block = gen.extract(cls.raw)

    def test_exact_lines(self):
        rows = self.raw.splitlines(keepends=True)
        expected = b'    mkdir /data/misc_ce 01771 system misc encryption=None\n    restorecon /data/misc_ce\n'
        expected += b''.join(rows[n-1] for n in [*range(1093, 1099), *range(1101, 1105),
                                                 *range(1110, 1114), *range(1116, 1120)])
        self.assertEqual(self.block, expected)
        self.assertEqual((len(expected), expected.count(b'\n')), (1086, 20))
        after = self.updated[gen.INIT]
        self.assertEqual(after.count(expected), 1)
        self.assertIn(gen.ANCHOR + expected + b'    start lmkd\n    start installd\n', after)
        self.assertEqual(after.replace(expected, b''), self.base[gen.INIT])

    def test_mount_order_and_sources(self):
        cmds = self.block.splitlines()
        self.assertEqual(cmds[2], b'    mount tmpfs tmpfs /data_mirror nodev noexec nosuid mode=0700,uid=0,gid=1000')
        binds = [cmd.split()[2:] for cmd in cmds if cmd.startswith(b'    mount none ')]
        self.assertEqual(binds, [[b'/data/' + source, b'/data_mirror/' + dest, b'bind', b'rec']
                         for source, dest in ((b'user', b'data_ce/null'), (b'user_de', b'data_de/null'),
                                              (b'misc_ce', b'misc_ce/null'), (b'misc_de', b'misc_de/null'),
                                              (b'misc/profiles/cur', b'cur_profiles'),
                                              (b'misc/profiles/ref', b'ref_profiles'))])
        before = self.updated[gen.INIT].split(self.block)[0] + self.block
        early = self.updated[gen.ZYGOTE].split(b'on property:apexd.status=activated\n', 1)[1].split(b'\non ', 1)[0]
        for src, dst, *_ in binds:
            self.assertIn(b'mkdir ' + src + b' ', early + before)
            self.assertLess(before.index(b'mkdir ' + dst + b' '), before.index(b'mount none ' + src + b' '))

    def test_identity(self):
        self.assertEqual(gen.build(), (self.header, self.report))
        self.assertEqual(gen.encode(self.updated), self.header)
        self.assertEqual(self.info['assets'], gen.inventory(self.updated))
        self.assertEqual(self.info['header_sha256'], gen.digest(self.header))
        self.assertEqual(self.info['header_bytes'], len(self.header))
        self.assertEqual(self.info['parent_sha256'], self.parent['header_sha256'])
        self.assertEqual(self.info['data_mirror']['inserted_sha256'], gen.digest(self.block))
        self.assertEqual(self.info['data_mirror']['launcher_requires_mountpoint'], '/data_mirror')

    def test_unchanged_logs_properties_bindings_and_policy(self):
        self.assertEqual(list(self.updated), list(self.base))
        self.assertEqual([k for k in self.base if self.updated[k] != self.base[k]], [gen.INIT])
        for key in ('required_file_bindings_from_graphics', 'graphics_evidence_sha256',
                    'graphics_source_sha256', 'imports', 'audio_module', 'fstab_selector',
                    'physical_policy_sha256', 'heap_profile'):
            self.assertEqual(self.info[key], self.parent[key])
        self.assertNotIn(b'logcat', self.block)
        self.assertNotIn(b'property:', self.block)

    def test_wrong_input(self):
        for source in (self.raw.replace(b'bind rec', b'bind'), self.raw.replace(gen.BEGIN, b''),
                       self.raw.replace(gen.END, b''), self.raw.replace(gen.MISC, b''),
                       self.raw.replace(b'\n', b'\r\n')):
            with self.assertRaises(ValueError):
                gen.extract(source)

    def test_reject_extra_or_missing_actions(self):
        init = self.updated[gen.INIT]
        for delta in (b'', self.block[:-1], self.block * 2, self.block.replace(b'0700', b'0755'),
                      self.block.replace(b'nodev ', b''), self.block.replace(b'bind rec', b'bind'),
                      self.block + b'    start bloodrose-framework-logcat\n'):
            with self.assertRaises(ValueError):
                gen.validate(self.base, self.updated | {gen.INIT: init.replace(self.block, delta)}, self.raw)
        for key in (gen.ZYGOTE, 'bloodrose/storage.rc', 'vendor/build.prop'):
            with self.assertRaises(ValueError):
                gen.validate(self.base, self.updated | {key: b'\n'}, self.raw)

    @unittest.skipUnless(sys.platform == 'linux', 'libsepol query runs in WSL')
    def test_physical_policy(self):
        sys.path.insert(0, str(gen.ROOT / 'drm-cadence-01'))
        from check_access import query
        rules = [('init', 'object_r:mirror_data_file', 'dir', 'mounton search getattr create add_name write relabelto'),
                 ('init', 'object_r:tmpfs', 'filesystem', 'mount'),
                 ('init', 'object_r:system_userdir_file', 'dir', 'search getattr create add_name write relabelto'),
                 ('zygote', 'object_r:mirror_data_file', 'dir', 'search getattr')]
        decisions = query(gen.POLICY, rules)
        self.assertEqual(len(decisions), 16)
        # The existing policy permits traversal but not reading the directory metadata.
        self.assertEqual({name for name, granted in decisions.items() if not granted},
                         {'zygote object_r:mirror_data_file:dir getattr'})


if __name__ == '__main__':
    unittest.main(verbosity=2)
