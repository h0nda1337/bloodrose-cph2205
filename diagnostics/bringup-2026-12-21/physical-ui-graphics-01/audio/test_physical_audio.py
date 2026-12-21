"""Check one-ELF replacement and reject mutated inventories without writing the source images."""
import os
from pathlib import Path
import unittest
import build_physical_audio as b

PIN='9c0fd5f7e9b92dead7ce24ad006d9c71ff5f71d7765702b145a242c502dbc4f5'


class IsolatedPhysicalAudio(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        b.require(os.geteuid()==0 and 'microsoft' in os.uname().release.lower() and os.nice(0)==19 and
                  os.readlink('/proc/self/ns/mnt')!=os.readlink('/proc/1/ns/mnt'), 'Private WSL namespace required')
        cls.proof=b.checked(b.HERE/b.REPORT,PIN)
        b.pinned(Path(b.__file__),cls.proof['builder_sha256'])
        cls.prior,cls.control,cls.previous,cls.policy,cls.volumes=b.sources()
        with b.mounted(b.BASE/b.NAME,b.BASE_IMAGE) as root:
            cls.old=b.inventory(root)
            cls.xml={name:(root/name).read_bytes() for name in b.XML}
        cls.goal=b.expected(cls.old,cls.prior,cls.control,cls.previous)
        with b.mounted(b.HERE/b.NAME,cls.proof['image_sha256']) as root:
            cls.new=b.inventory(root)
            cls.actual={name:(root/name).read_bytes() for name in b.XML}
            cls.table=(root/b.TABLE).read_bytes()
            cls.composer=(root/b.ELF).read_bytes()

    def certify(self,entries):
        return b.compare_to_39(self.old,self.new | dict(entries=entries),self.goal,self.previous)

    def reject(self,name,**changes):
        with self.assertRaises(ValueError):
            self.certify(self.new['entries'] | {name:self.new['entries'][name] | changes})

    def test_exact_elf(self):
        self.assertEqual(self.certify(self.new['entries']), (self.proof['comparison'],self.proof['comparison_to_vm39']))
        self.assertEqual(self.proof['inventory'],self.new['entries'])
        self.assertEqual(self.composer[:6],b'\x7fELF\x02\x01')
        self.assertEqual(self.composer[16:20],b'\x03\x00\xb7\x00')
        self.assertEqual(b.sha256(self.composer).hexdigest(),b.COMPOSER)
        self.assertNotIn(b'BRPRESENT',self.composer)
        self.assertNotIn(b'BRHWCOST',self.composer)
        self.reject(b.ELF,sha256=b.ORIGINAL)

    def test_preserved_xml_and_tmpfs(self):
        self.assertEqual(len(self.actual),5)
        self.assertEqual(self.actual,self.xml)
        self.assertEqual(self.table,self.control['source'][b.TABLE].encode())
        self.assertEqual(self.table.count(b'\n'),1)
        self.assertTrue(self.table.startswith(b'tmpfs /data tmpfs '))
        self.assertNotIn(b'/dev/',self.table)
        for name in b.XML+[b.TABLE]:
            self.reject(name,sha256='0'*64)
            self.reject(name,mode='0666')

    def test_xattrs_and_metadata_every_path(self):
        self.assertEqual(len(self.new['entries']),89)
        for name,e in self.new['entries'].items():
            with self.subTest(path=name):
                self.assertIn('security.selinux',e['xattrs'])
                self.reject(name,selinux=None)
                self.reject(name,xattrs={})
                self.reject(name,uid=e['uid']+1)
                self.reject(name,gid=e['gid']+1)
                self.reject(name,size=e['size']+1)
                self.reject(name,mtime_ns=e['mtime_ns']+1)
                self.reject(name,nlink=e['nlink']+1)
                self.reject(name,mode='0777' if e['mode']!='0777' else '0000')

    def test_no_added_or_deleted(self):
        current=self.new['entries']
        with self.assertRaises(ValueError):
            self.certify(current | {'bin/other':current[b.ELF]})
        with self.assertRaises(ValueError):
            self.certify({n:e for n,e in current.items() if n!=b.XML[0]})

    def test_policy_equivalence_with_known_limits(self):
        self.assertEqual(self.policy,self.proof['physical_selinux'])
        self.assertEqual(len(self.policy['checked_audio']),18)
        self.assertTrue(all(self.policy['checked_audio'].values()))
        self.assertFalse(self.policy['loaded_into_kernel'])
        for key,value in self.policy['audioserver_data_same_as_vm39'].items():
            self.assertEqual(value,key.startswith('init '))


if __name__=='__main__':
    unittest.main(verbosity=2)
