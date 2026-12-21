"""Cross-check mounted trees, load the VM receipt and test physical volume wiring offline."""
import json
import os
import sys
import unittest
from unittest.mock import patch
from xml.etree import ElementTree

sys.dont_write_bytecode = True
import importlib.util
from pathlib import Path
builder_spec = importlib.util.spec_from_file_location('location_builder', Path(__file__).with_name('build.py'))
b = importlib.util.module_from_spec(builder_spec)
builder_spec.loader.exec_module(b)

RECEIPT = {'vm': '0e47c1a54b73326d4789c1f4aefb0ab14be61d50187bdf3334c39785380676c6',
            'physical': 'cfd8cab1e8af5b07d6e3dd621906945913987f7c1fd3db3ea1d511e7b87a742f'}
FRAMEWORK = b.ROOT / 'recovery-volume-bundle-01/handoff/ram14/framework-advance-01'


def read_tree(folder, proof):
    items = {}
    with b.mounted(folder / b.IMAGE, proof['image_sha256']) as root:
        for path in [root, *root.rglob('*')]:
            st = path.lstat()
            attrs = {k: os.getxattr(path, k, follow_symlinks=False)
                     for k in os.listxattr(path, follow_symlinks=False)}
            data = (os.readlink(path) if path.is_symlink() else
                    b.digest(path.read_bytes()) if path.is_file() else None)
            items[path.relative_to(root).as_posix()] = dict(mode=st.st_mode, uid=st.st_uid, gid=st.st_gid,
                mtime=st.st_mtime_ns, size=st.st_size, nlink=st.st_nlink, attrs=attrs, content=data)
    return items


class Location(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        b.private()
        cls.records = {}
        cls.folders = {}
        cls.trees = {}
        cls.controls = {}
        for name, pin in RECEIPT.items():
            parent, prior = b.parent(name)
            cls.controls[name] = read_tree(parent, prior)
            folder = b.HERE / name / 'overlay'
            cls.folders[name] = folder
            info = json.loads(b.pinned(folder / b.REPORT, pin))
            cls.records[name] = info
            cls.trees[name] = read_tree(folder, info)

    def test_exact_delta(self):
        for branch, tree in self.trees.items():
            control = self.controls[branch]
            self.assertEqual(len(tree), 92)
            self.assertEqual(set(tree) - set(control), {b.XML})
            self.assertEqual(tree[b.XML], dict(mode=0o100444, uid=0, gid=0, mtime=1230768000000000000,
                size=77, nlink=1, attrs={'security.selinux':b'u:object_r:vendor_configs_file:s0'}, content=b.SHA))
            for k, old in control.items():
                self.assertEqual(tree[k], old | dict(size=92) if k == b.DIR else old, k)
            self.assertEqual(tree[b.PREV]['content'], b.radio.XML_PIN)
        root = ElementTree.fromstring(b.FEATURE)
        self.assertEqual((root.tag, root.attrib, len(root)), ('permissions', {}, 1))
        self.assertEqual((root[0].tag, root[0].attrib), ('feature', {'name':'android.hardware.location'}))

    def test_pair_and_sources(self):
        vm, hw = self.trees['vm'], self.trees['physical']
        self.assertEqual(vm | {b.ELF:hw[b.ELF]}, hw)
        self.assertEqual(hw[b.ELF], vm[b.ELF] | dict(content=b.radio.E_SHA, size=8516424))
        self.assertNotEqual(vm[b.ELF]['content'], hw[b.ELF]['content'])
        self.assertEqual(self.records['physical']['comparison_to_vm_location']['receipt_sha256'], RECEIPT['vm'])
        for branch, rec in self.records.items():
            _, prior = b.parent(branch)
            self.assertEqual(rec['builder_sha256'], b.file_hash(b.HERE / 'build.py'))
            self.assertEqual(rec['base_receipt_sha256'], b.PIN[branch])
            self.assertEqual(rec['radio_config'], prior['radio_config'])
            self.assertEqual(rec['location_config']['sha256'], b.SHA)
            self.assertEqual(rec['comparison_to_parent']['added'], [b.XML])
            self.assertTrue(rec['comparison_to_parent']['verified'])
            self.assertFalse(rec['physical_execution'] or rec['vm_started'])

    def test_vm_audio_input(self):
        sys.path.insert(0, str(FRAMEWORK))
        import vm_audio
        path = self.folders['vm']
        prior = json.loads((FRAMEWORK / 'candidate-52-ram-radio-erofs/prepared.json').read_bytes())
        with patch.multiple(vm_audio, RECEIPT=path / b.REPORT, IMAGE=path / b.IMAGE,
                            SOUND=path, VENDOR_SEAL=RECEIPT['vm']):
            result = vm_audio.sound_input(prior)
        self.assertEqual(result['sha256'], self.records['vm']['image_sha256'])
        self.assertEqual(result['receipt_sha256'], RECEIPT['vm'])

    def test_full_volumes(self):
        for branch, p in self.records.items():
            image = self.folders[branch] / b.IMAGE
            # Hash shared large inputs once, plus both distinct EROFS overlays.
            if branch == 'physical':
                selected = b.ui.prepare_volumes(image, p['image_sha256'])
            else:
                selected = b.ui._roles(image, p['image_sha256'])
                with image.open('rb') as stream:
                    b.ui.validate_stream(selected[3], stream)
            self.assertEqual({v.name:dict(bytes=v.size, sha256=v.sha) for v in selected}, p['volumes'])
            self.assertEqual(b.ui.bundle_digest(selected), p['bundle_sha256'])
            self.assertEqual(sum(v.size for v in selected), p['bundle_bytes'])
        self.assertEqual([k for k in self.records['physical']['volumes']
            if self.records['physical']['volumes'][k] != self.records['vm']['volumes'][k]], ['graphics'])


if __name__ == '__main__':
    unittest.main(verbosity=2)

