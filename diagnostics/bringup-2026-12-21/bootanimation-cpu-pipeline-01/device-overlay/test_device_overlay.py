"""Offline checks for the isolated CPH2205 #22 bundle. No device access."""
from copy import deepcopy
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import build_device_overlay as device
from build_device_overlay import br

OUT = device.HERE/'image-01'
PIN = '32541786e256db3f495777d95e9958603345d3313b48641af1806c0161926384'


class DeviceOverlay(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.proof = device.read(OUT/'verification.json', PIN)
        cls.parent = device.read(br.PRIVATE/'verification.json', br.RECEIPT)
        cls.before = tuple(br.load_manifest(device.CONTROL/'manifest.json', device.MANIFEST))
        cls.after = tuple(br.load_manifest(OUT/'manifest.json', cls.proof['manifest_sha256']))

    def test_physical_guard_and_abi(self):
        build, libs = device.producer()
        self.assertEqual((build['guard_kernel'],build['sha256']), (device.KERNEL_PIN,device.ELF_PIN))
        self.assertNotEqual(build['vm_pie_sha256'], build['sha256'])
        self.assertEqual(libs, self.proof['needed'])
        self.assertEqual(build['sha256'],self.proof['entries']['bootanimation']['sha256'])
        self.assertEqual(self.proof['arm'],'movie-player')
        self.assertEqual(self.proof['control_arm'],'movie-sched')
        self.assertFalse(self.proof['physical_execution'])

    def test_wrong_variant_and_control(self):
        with patch.object(device, 'PLAYER', br.PLAYER), self.assertRaises(ValueError):
            device.producer()
        with patch.object(device, 'KERNEL_PIN', '0'*64), self.assertRaises(ValueError):
            device.producer()
        with patch.object(device, 'MANIFEST',br.MANIFEST), self.assertRaises(ValueError):
            device.control()

    def test_bundle(self):
        self.assertEqual(self.before[:4],self.after[:4])
        self.assertEqual(self.after[4].path, OUT/br.IMAGE)
        self.assertEqual(self.before[4].sha, br.CONTROL)
        self.assertNotEqual(self.before[4].sha,self.after[4].sha)
        self.assertEqual(self.proof['volumes'],br.metadata(self.after))
        self.assertEqual(self.proof['bundle_sha256'],br.bundle_digest(self.after))
        self.assertEqual(self.after[4].sha,br.hash_file(OUT/br.IMAGE))
        self.assertEqual(self.proof['bundle_bytes'],sum(v.size for v in self.after))

    def test_single_entry_and_negative_changes(self):
        inv = br.load_tool('inventory_erofs')
        old = dict(entries=self.parent['entries'],complete=True,hardlink_groups=[])
        new = dict(entries=self.proof['entries'],complete=True,hardlink_groups=[])
        item = self.proof['metadata']
        self.assertEqual((item['uid'],item['gid'],item['mode'],item['selinux'],item['capability_present']),
                         (0,2000,'0755','u:object_r:bootanim_exec:s0',False))
        result = br.compare(inv, old, new, item)
        self.assertEqual(result[1]['added'],['bootanimation'])
        self.assertEqual(result[2],{'.':[67,92]})
        for mutate in (
            lambda m:m['entries']['bootanimation'].update(mode='0777'),
            lambda m:m['entries']['bootanimation'].update(selinux='u:object_r:system_file:s0'),
            lambda m:m['entries']['bootanimation'].update(xattrs={}),
            lambda m:m['entries']['bootanimation'].update(capability_present=True),
            lambda m:m['entries'].pop('surfaceflinger'),
            lambda m:m['entries'].update(extra=item),
            lambda m:m['entries']['hw/bloodrose-libgui.so'].update(sha256='0'*64),
            lambda m:m['hardlink_groups'].append(['surfaceflinger','bootanimation'])):
            sample = deepcopy(new)
            mutate(sample)
            with self.subTest(line=mutate.__code__.co_firstlineno), self.assertRaises(ValueError):
                br.compare(inv,old,sample,item)

    @unittest.skipUnless(os.environ.get('BR_REBUILD') == '1','Needs private WSL mount namespace')
    def test_rebuild(self):
        with TemporaryDirectory(dir=device.HERE) as tmp, patch.object(device,'HERE',Path(tmp)):
            replica = Path(tmp)/'image-01'
            device.run(replica)
            self.assertEqual((replica/br.IMAGE).read_bytes(),(OUT/br.IMAGE).read_bytes())
            proof = json.loads((replica/'verification.json').read_bytes())
            manifest = device.read(replica/'manifest.json', proof['manifest_sha256'])
            manifest['volumes'][4]['path'] = (OUT/br.IMAGE).relative_to(device.ROOT).as_posix()
            self.assertEqual(manifest,device.read(OUT/'manifest.json',self.proof['manifest_sha256']))
            proof['manifest_sha256'] = self.proof['manifest_sha256']
            self.assertEqual(proof,self.proof)


if __name__ == '__main__':
    unittest.main(verbosity=2)
