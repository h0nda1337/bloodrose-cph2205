#!/usr/bin/env python3
"""Add the donor's exact static power RRO to the sealed Palette03 VM fixture."""

import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory

from build_vendor_overlay import hash_file, load_tool, readonly_erofs


HERE = Path(__file__).resolve().parent
IMAGE_NAME = 'cf14-17088453-simpledrm-vendor.erofs.img'
PALETTE = HERE / 'simpledrm-bloodrose-palette-overlay-03'
PALETTE_SHA = 'da651fd16bc7e18d92cbbe4d1a8ef60966c9ff4913286ae83ff0b8229ee7cdb1'
PALETTE_RECEIPT_SHA = 'bb0fb2ae3d0ca019f76109076afd67725064a18cdb9cae875426b861d3995409'
DONOR = HERE.parent / 'donor/vendor_a.img'
DONOR_SHA = '6e5644a6bcbfc590140a94f4349774a5bbd03f1e370e5de03decab06ca06a9a2'
RRO_NAME = 'unisoc_overlay_power_qogirl6.apk'
RRO_PATH = f'overlay/{RRO_NAME}'
RRO_SHA = '572221642d8a76105c3112b6830e72e03e805af119ab325d5cb17536604c3e2f'


def build(destination):
    base = PALETTE / IMAGE_NAME
    receipt = PALETTE / 'verification.json'
    if hash_file(base) != PALETTE_SHA or hash_file(receipt) != PALETTE_RECEIPT_SHA or hash_file(DONOR) != DONOR_SHA:
        raise ValueError('Palette03, its receipt, or the donor vendor image differs from its pin')
    verified = json.loads(receipt.read_bytes())
    inv = load_tool('inventory_erofs')
    tar_writer = load_tool('rebuild_erofs_vndk31_tar')
    with TemporaryDirectory(prefix='br-brightness-probe-') as folder:
        work = Path(folder)
        pax, image = work / 'vendor.pax.tar', work / IMAGE_NAME
        with readonly_erofs(base, work / 'palette') as palette, readonly_erofs(DONOR, work / 'donor') as donor:
            baseline = inv.inventory(palette)
            original = inv.inventory(donor / 'overlay')
            entries = original['entries']
            additions = {'overlay': entries['.'], RRO_PATH: entries[RRO_NAME]}
            if (not baseline['complete'] or baseline['hardlink_groups'] or not original['complete'] or
                    'config' in entries or set(additions) & baseline['entries'].keys() or
                    additions['overlay']['type'] != 'directory' or
                    additions[RRO_PATH]['type'] != 'regular' or additions[RRO_PATH]['nlink'] != 1 or
                    additions[RRO_PATH]['sha256'] != RRO_SHA or
                    any(value['selinux'] != 'u:object_r:vendor_overlay_file:s0' for value in additions.values())):
                raise ValueError('Unexpected resource overlay, metadata, or donor overlay configuration')
            fixture = baseline['entries'] | additions
            fixture['.'] = fixture['.'] | {'nlink': fixture['.']['nlink'] + 1}
            fixture['overlay'] = fixture['overlay'] | {'nlink': 2}
            expected = baseline | {'entries': fixture}
            with pax.open('xb') as stream:
                tar_writer.write_tar(stream, expected['entries'],
                                     lambda name: donor / name if name in additions else palette / name)
        subprocess.run(['mkfs.erofs', '--tar=f', '--preserve-mtime', '-b4096', '-zlz4hc,9', '-C4096',
                        '-T1230768000', '-U8c839cbb-f257-5513-828b-5779a1f26a60', '-E^xattr-name-filter',
                        str(image), str(pax)], check=True, capture_output=True, text=True)
        subprocess.run(['fsck.erofs', '--extract', str(image)], check=True, capture_output=True, text=True)
        with readonly_erofs(image, work / 'result') as mounted:
            comparison = inv.compare(expected, inv.inventory(mounted))
        if not comparison['verified']:
            raise ValueError(f'Derived EROFS differs from the exact two-entry addition: {comparison}')
        result = {'scope': 'QEMU framework brightness probe', 'verified': True, 'base_image_sha256': PALETTE_SHA,
                  'base_receipt_sha256': PALETTE_RECEIPT_SHA, 'image': image.name,
                  'image_sha256': hash_file(image), 'image_bytes': image.stat().st_size,
                  'replacements': verified['replacements'], 'stock_composer_control': False,
                  'framework_overlay': {'source_vendor_sha256': DONOR_SHA, 'path': RRO_PATH,
                                        'apk_sha256': RRO_SHA, 'entries': additions},
                  'comparison': comparison}
        destination.mkdir()
        shutil.copyfile(image, destination / image.name)
        (destination / 'verification.json').write_text(json.dumps(result, indent=2) + '\n', encoding='utf-8')
        return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('destination', type=Path)
    args = parser.parse_args()
    dest = args.destination.resolve()
    if os.geteuid() != 0 or os.readlink('/proc/self/ns/mnt') == os.readlink('/proc/1/ns/mnt'):
        parser.error('Run as root in a private WSL mount namespace')
    if dest.parent != HERE or dest.exists():
        parser.error('Choose a new output directory next to the builder')
    result = build(dest)
    print(json.dumps({'image_sha256': result['image_sha256'], 'image_bytes': result['image_bytes']}, indent=2))


if __name__ == '__main__':
    main()
