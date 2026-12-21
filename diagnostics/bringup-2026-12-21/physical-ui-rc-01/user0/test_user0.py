"""Exercise the user-zero change separately from the launcher and verify the existing policy."""
import json
import sys
import unittest

sys.dont_write_bytecode = True
import generate_user0 as gen


class UserZero(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.base, cls.control = gen.inputs()
        cls.header = gen.HEADER.read_bytes()
        cls.report = gen.REPORT.read_bytes()
        cls.actual = gen.decode(cls.header)
        cls.block = gen.user.recipe()

    def test_reproducible(self):
        self.assertEqual(gen.build(), (self.header, self.report))
        self.assertEqual(json.loads(self.report)['assets'], gen.inventory(self.actual))
        self.assertEqual(len(self.actual), len(self.base))
        self.assertEqual(self.actual, self.base | {gen.INIT:gen.user.install(self.base[gen.INIT])})

    def test_only_empty_directories(self):
        lines = self.block.decode('ascii').splitlines()
        self.assertEqual(len(lines), 20)
        dirs = {}
        for mk, context in zip(lines[::2], lines[1::2]):
            cmd, path, *attrs = mk.split()
            self.assertEqual(cmd, 'mkdir')
            self.assertEqual(context.split(), ['restorecon', path])
            self.assertTrue(path.startswith('/data/'))
            dirs[path] = ' '.join(attrs)
        self.assertEqual(len(dirs), 10)
        self.assertEqual(dirs['/data/system/dropbox'], '0700 system system')
        self.assertEqual(dirs['/data/system_ce'], '0770 system system encryption=None')
        for scope in ('de', 'ce'):
            self.assertEqual(dirs['/data/system_'+scope+'/0'], '0770 system system')
            root = '/data/misc_'+scope+'/0'
            self.assertEqual(dirs[root], '01771 system misc')
            self.assertEqual(dirs[root+'/apexdata'], '0711 root root')
            self.assertEqual(dirs[root+'/apexdata/com.android.permission'], '0771 root system')
        self.assertEqual(self.actual[gen.INIT].replace(self.block,b''), self.base[gen.INIT])

    def test_rejected_changes(self):
        init = self.actual[gen.INIT]
        for extra in (b'', self.block*2, self.block.replace(b'0711 ', b'0755 '),
                      self.block+b'    setprop ro.hw_timeout_multiplier 4\n',
                      self.block+b'    start bloodrose-framework-logcat\n'):
            with self.assertRaises(ValueError):
                gen.validate(self.base, self.actual | {gen.INIT:init.replace(self.block, extra)})
        for key in ('bloodrose/storage.rc', 'vendor/build.prop', 'bloodrose/zygote.rc'):
            with self.assertRaises(ValueError):
                gen.validate(self.base, self.actual | {key:b'other'})

    @unittest.skipUnless(sys.platform == 'linux', 'Offline policy checks run under WSL')
    def test_existing_permissions(self):
        sys.path.insert(0, str(gen.ROOT / 'drm-cadence-01'))
        from check_access import query
        rules = [('init', 'object_r:'+name, 'dir', 'search getattr create add_name write setattr relabelto')
                 for name in ('system_userdir_file', 'system_data_file', 'apex_module_data_file',
                              'apex_system_server_data_file')]
        rules.extend([('system_server','object_r:apex_module_data_file','dir','search'),
                      ('system_server','object_r:apex_system_server_data_file','dir','create search write add_name'),
                      ('system_server','object_r:apex_system_server_data_file','file',
                       'create open read write rename unlink')])
        answers = query(gen.POLICY, rules)
        self.assertEqual(len(answers), 39)
        self.assertTrue(all(answers.values()))


if __name__ == '__main__':
    unittest.main(verbosity=2)

