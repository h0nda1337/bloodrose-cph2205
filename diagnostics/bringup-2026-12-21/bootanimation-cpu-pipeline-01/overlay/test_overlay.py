"""Exercise the local VM-only image generator and rejection paths."""
from copy import deepcopy
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import build_overlay as br

OUTPUT = br.HERE / 'image-01'
PROOF = '6f714353cbe24403a1c93738fc200778298580af502242a70846b43b616a4d0d'


def read(path):
    return json.loads(path.read_bytes())


def report(record):
    return {'complete': True, 'entries': record['entries'], 'hardlink_groups': []}


class OverlayChecks(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.proof = read(br.checked(OUTPUT / 'verification.json', PROOF))
        cls.item = cls.proof['metadata']
        cls.inv = br.load_tool('inventory_erofs')
        cls.old = report(read(br.checked(br.PRIVATE / 'verification.json', br.RECEIPT)))
        cls.new = report(cls.proof)

    def test_identity(self):
        proof = self.proof
        self.assertEqual(br.player(proof['player_sha256']), (proof['player_bytes'], proof['needed']))
        br.checked(OUTPUT / br.IMAGE, proof['image_sha256'])
        source = br.load_manifest(br.INPUT, br.MANIFEST)
        after = br.load_manifest(OUTPUT / 'manifest.json', proof['manifest_sha256'])
        self.assertEqual(tuple(source[:4]), tuple(after[:4]))
        self.assertEqual(br.bundle_digest(after), proof['bundle_sha256'])
        self.assertEqual(br.metadata(after), proof['volumes'])
        self.assertEqual(after[4].path, OUTPUT / br.IMAGE)
        self.assertEqual(br.compare(self.inv, self.old, self.new, self.item),
                         (proof['comparison'], proof['comparison_to_control'], proof['encoded_directory_bytes']))

    def test_bad_elf_pin(self):
        with self.assertRaises(ValueError):
            br.player('0' * 64)

    def test_unexpected_metadata(self):
        for name, field, new in (
            ('bootanimation', 'mode', '0777'), ('bootanimation', 'uid', 1000), ('bootanimation', 'gid', 1000),
            ('bootanimation', 'selinux', 'u:object_r:system_file:s0'), ('bootanimation', 'xattrs', {}),
            ('bootanimation', 'mtime_ns', 1), ('bootanimation', 'size', 0), ('bootanimation', 'nlink', 2),
            ('bootanimation', 'capability_present', True), ('bootanimation', 'sha256', '0'*64),
            ('surfaceflinger', 'type', 'symlink'), ('hw/bloodrose-libgui.so', 'sha256', '0'*64),
            ('hw', 'size', 11), ('.', 'mode', '0777')):
            with self.subTest(name=name, field=field), self.assertRaises(ValueError):
                sample = deepcopy(self.new)
                sample['entries'][name][field] = new
                br.compare(self.inv, self.old, sample, self.item)

    def test_missing_added_linked_incomplete(self):
        for mutate in (
            lambda doc: doc['entries'].pop('bootanimation'),
            lambda doc: doc['entries'].pop('surfaceflinger'),
            lambda doc: doc['entries'].update({'extra': self.item}),
            lambda doc: doc['hardlink_groups'].append(['bootanimation', 'surfaceflinger']),
            lambda doc: doc.update(complete=False)):
            with self.subTest(line=mutate.__code__.co_firstlineno), self.assertRaises(ValueError):
                sample = deepcopy(self.new)
                mutate(sample)
                br.compare(self.inv, self.old, sample, self.item)

    @unittest.skipUnless(os.environ.get('BR_REBUILD') == '1', 'Set BR_REBUILD=1 in private WSL mount namespace')
    def test_reproducible(self):
        # Generate a second isolated image with the original pins. Only the path in
        # the temporary manifest (and hence its digest) is expected to differ.
        with TemporaryDirectory(dir=br.HERE) as workspace, patch.object(br, 'HERE', Path(workspace)):
            second = Path(workspace) / 'image-01'
            br.run(second, self.proof['player_sha256'])
            self.assertEqual((second / br.IMAGE).read_bytes(), (OUTPUT / br.IMAGE).read_bytes())
            replica = read(second / 'manifest.json')
            replica['volumes'][4]['path'] = (OUTPUT / br.IMAGE).relative_to(br.ROOT).as_posix()
            self.assertEqual(replica, read(OUTPUT / 'manifest.json'))
            receipt = read(second / 'verification.json')
            receipt['manifest_sha256'] = self.proof['manifest_sha256']
            self.assertEqual(receipt, self.proof)


if __name__ == '__main__':
    unittest.main(verbosity=2)
