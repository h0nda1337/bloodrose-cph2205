"""Negative tests of the overlay comparison, using only synthetic entries."""
from copy import deepcopy
import unittest

from build_storage_config import certify, load_tool, FSTAB, LABEL


class StorageConfig(unittest.TestCase):
    def setUp(self):
        self.inv = load_tool('inventory_erofs')
        self.item = dict(type='regular', size=133, mode='0444', selinux=LABEL, uid=0, gid=0, nlink=1,
                         sha256='f'*64, xattrs={'security.selinux': {'bytes':len(LABEL)}})
        self.base = dict(complete=True, hardlink_groups=[], entries={
            '.': dict(type='directory', size=48), 'etc': dict(type='directory', size=60),
            'etc/link': dict(type='symlink', target='example'),
            'etc/peer': self.item | {'mode':'0644'}})
        self.after = deepcopy(self.base)
        self.after['entries']['etc']['size'] = 92
        self.after['entries'][FSTAB] = deepcopy(self.item)

    def test_exact(self):
        exact, delta, sizes = certify(self.inv, self.base, self.after, self.item)
        self.assertEqual(exact['added'], [])
        self.assertEqual(delta['added'], [FSTAB])
        self.assertEqual(sizes, {'etc':[60,92]})

    def test_tampering(self):
        for name, fields in (('etc/peer',{'mode':'0444'}), ('etc/peer',{'xattrs':{}}),
                             ('etc/link',{'target':'other'}), ('.',{'size':500}),
                             (FSTAB,{'mode':'0644'}), (FSTAB,{'type':'symlink'}),
                             (FSTAB,{'selinux':'u:object_r:rootfs:s0'}), (FSTAB,{'sha256':'e'*64})):
            with self.subTest(name=name,fields=fields), self.assertRaises(ValueError):
                bad = deepcopy(self.after)
                bad['entries'][name].update(fields)
                certify(self.inv, self.base, bad, self.item)

    def test_extra_missing_or_incomplete(self):
        for kind in ('extra','missing','incomplete','hardlink'):
            with self.subTest(kind=kind), self.assertRaises(ValueError):
                bad = deepcopy(self.after)
                if kind == 'extra':
                    bad['entries']['etc/other'] = self.item
                elif kind == 'missing':
                    del bad['entries']['etc/peer']
                elif kind == 'hardlink':
                    bad['hardlink_groups'] = [['etc/peer',FSTAB]]
                else:
                    bad['complete'] = False
                certify(self.inv, self.base, bad, self.item)


if __name__ == '__main__':
    unittest.main(verbosity=2)
