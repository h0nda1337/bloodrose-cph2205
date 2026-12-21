"""Repack the VM-only private graphics fixture with the matched transaction callback writer."""

import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT / 'software-hwc-cuttlefish-01'))
from build_vendor_overlay import hash_file, load_tool, readonly_erofs

BASE = ROOT / 'software-egl-cuttlefish-01/surfaceflinger-private-libgui-ab-fixture-02/surfaceflinger-private-libgui.erofs.img'
BASE_SHA = '05a790faddcab0df51af2299da31545243dc1a49a2c466ddadc9946dd7030d3c'
PRIVATE = 'hw/bloodrose-libgui.so'
ORIGINAL = '7acddb1763164ab77f6470fff3c229e390961020414230676e82e14cd8d9f986'
WRITER = 'a97768dbe5e14c88ad3988a1325e47194212fb257199e6cab88c42c92d006c52'
SF = 'ac7a9a89cad7c765f45d79ed825efa3de289478b8ae2ff0fb4516ec763df07d7'


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('output', type=Path)
    args = parser.parse_args()
    if os.geteuid() or os.readlink('/proc/self/ns/mnt') == os.readlink('/proc/1/ns/mnt'):
        parser.error('Use a private root mount namespace')
    if args.output.exists():
        parser.error('Use a fresh output directory')
    payload = HERE / 'artifacts-01/bloodrose-libgui.so'
    if hash_file(BASE) != BASE_SHA or hash_file(payload) != WRITER:
        raise ValueError('Private fixture or writer identity differs')
    inventory = load_tool('inventory_erofs')
    tar_writer = load_tool('rebuild_erofs_vndk31_tar')
    with TemporaryDirectory(prefix='bloodrose-private-callback-') as temp:
        work = Path(temp)
        image = work / BASE.name
        pax = work / 'input.tar'
        with readonly_erofs(BASE, work / 'original') as mounted:
            expected = inventory.inventory(mounted)
            old = expected['entries'][PRIVATE]
            if (not expected['complete'] or expected['entries']['surfaceflinger']['sha256'] != SF or
                    old['sha256'] != ORIGINAL or old['selinux'] != 'u:object_r:system_lib_file:s0' or
                    old['size'] != payload.stat().st_size):
                raise ValueError('Unexpected private fixture payload or SELinux metadata')
            expected['entries'][PRIVATE] = old | {'sha256': WRITER}
            with pax.open('xb') as stream:
                tar_writer.write_tar(stream, expected['entries'], lambda name: payload if name == PRIVATE else mounted / name)
        subprocess.run(['mkfs.erofs', '--tar=f', '--preserve-mtime', '-b4096', '-zlz4hc,9', '-C4096',
                        '-T1230768000', '-U33517180-0bcc-59f7-80d0-793ce564da56', '-E^xattr-name-filter',
                        str(image), str(pax)], check=True, capture_output=True)
        subprocess.run(['fsck.erofs', '--extract', str(image)], check=True)
        with readonly_erofs(image, work / 'readback') as mounted:
            actual = inventory.inventory(mounted)
        comparison = inventory.compare(expected, actual)
        if not comparison['verified']:
            raise ValueError(f'EROFS readback differed: {comparison}')
        receipt = {
            'verified': True, 'comparison': comparison, 'image': image.name, 'image_bytes': image.stat().st_size,
            'image_sha256': hash_file(image), 'baseline_sha256': BASE_SHA, 'unchanged_surfaceflinger_sha256': SF,
            'replacement': {'path': PRIVATE, 'before_sha256': ORIGINAL, 'sha256': WRITER, 'selinux': old['selinux']},
            'entries': actual['entries'],
        }
        args.output.mkdir()
        shutil.copyfile(image, args.output / image.name)
        (args.output / 'verification.json').write_text(json.dumps(receipt, indent=2, sort_keys=True) + '\n')
        print(receipt['image_sha256'], receipt['image_bytes'])


if __name__ == '__main__':
    main()
