"""Add the donor product ExtServices RRO to the verified brightness test volume."""

import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import struct
import subprocess
import sys
from tempfile import TemporaryDirectory
import zipfile

from build_vendor_overlay import hash_file, load_tool, readonly_erofs

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT / 'brightness-donor-rro-01'))
from inspect_overlay import children, chunk, entry_offsets, manifest_elements, read_value, strings_at, u32

IMAGE = 'cf14-17088453-simpledrm-vendor.erofs.img'
BASE = HERE / 'simpledrm-palette03-brightness-probe-01'
BASE_SHA = '931ebf9903a1e501ae69e2a647af457b3b8043feeba4edcd3b8bc6767649e8bb'
RECEIPT_SHA = '053514df9b2c60f1f478407d7727622bd57c35b6f1dd8a29eaaf0b326fca7387'
DONOR = ROOT / 'donor/product_a.img'
PRODUCT_SHA = '329f3328bc58cbaea34a7b7b393d8a180bffe6586e1cc97ebb5269d09c0bbe39'
FILENAME = 'GoogleExtServicesConfigOverlay.apk'
APK_SHA = 'f5e66a6fb9d04e1fd738d259cb01d3ead567795dcfc04a00c0bd3cb2e95a33c2'
LABEL = 'u:object_r:system_file:s0'
DIRECTORY = 'product-overlay'


def identity(apk):
    with zipfile.ZipFile(apk) as z:
        manifest = {node['name']: node['attributes'] for node in manifest_elements(z.read('AndroidManifest.xml'))}
        data = z.read('resources.arsc')
        signatures = {name: sha256(z.read(name)).hexdigest() for name in z.namelist() if name.endswith('.RSA')}
    _, head, end = chunk(data, 0)
    values = {}
    for at, kind, header, size in children(data, head, end):
        if kind == 1:
            pool = strings_at(data, at)
        if kind != 0x0200:
            continue
        keys = strings_at(data, at + u32(data, at + 276))
        for table, kind, hd, _ in children(data, at + header, at + size):
            if kind != 0x0201:
                continue
            for _, entry in entry_offsets(data, table, hd, data[table + 9], u32(data, table + 12)):
                pos = table + u32(data, table + 16) + entry
                entry_size, flags, key = struct.unpack_from('<HHI', data, pos)
                if flags or any(data[table + 24:table + hd]) or keys[key] in values:
                    raise ValueError('Expected one default scalar value per RRO resource')
                values[keys[key]] = read_value(data, pos + entry_size, pool)
    expected = 'com.google.android.ext.services'
    if (manifest['manifest']['package'] != 'com.google.android.overlay.modules.ext.services' or
            manifest['overlay'] != {'priority': 0, 'targetPackage': 'android', 'isStatic': True} or
            manifest['application']['hasCode'] or values.get('config_servicesExtensionPackage') != expected or
            not signatures):
        raise ValueError('Unexpected donor RRO package or resource')
    return {'manifest': manifest, 'default_resources': values, 'certificate_files_sha256': signatures}


def build(destination):
    if hash_file(BASE / IMAGE) != BASE_SHA or hash_file(BASE / 'verification.json') != RECEIPT_SHA or hash_file(DONOR) != PRODUCT_SHA:
        raise ValueError('Framework brightness baseline or product image changed')
    receipt = json.loads((BASE / 'verification.json').read_bytes())
    inv = load_tool('inventory_erofs')
    new_apk = f'{DIRECTORY}/{FILENAME}'
    with TemporaryDirectory(prefix='br-product-rro-') as tmp:
        work = Path(tmp)
        image, tar = work / IMAGE, work / 'vendor.tar'
        with readonly_erofs(BASE / IMAGE, work / 'base') as old, readonly_erofs(DONOR, work / 'product') as product:
            before = inv.inventory(old)
            overlays = inv.inventory(product / 'overlay')
            if not before['complete'] or before['hardlink_groups'] or not overlays['complete'] or (product / 'overlay/config').exists():
                raise ValueError('Unexpected inventory or product partition overlay configuration')
            folder, apk = overlays['entries']['.'], overlays['entries'][FILENAME]
            if (folder['type'] != 'directory' or apk['type'] != 'regular' or apk['nlink'] != 1 or
                    apk['sha256'] != APK_SHA or apk['selinux'] != LABEL or folder['selinux'] != LABEL or
                    DIRECTORY in before['entries']):
                raise ValueError('Unexpected donor APK identity, label or overlay directory')
            parsed = identity(product / 'overlay' / FILENAME)
            entries = before['entries'] | {DIRECTORY: folder | {'nlink': 2}, new_apk: apk}
            entries['.'] = entries['.'] | {'nlink': entries['.']['nlink'] + 1}
            with tar.open('xb') as stream:
                load_tool('rebuild_erofs_vndk31_tar').write_tar(stream, entries,
                    lambda name: product / 'overlay' / FILENAME if name == new_apk else old / name)
        subprocess.run(['mkfs.erofs', '--tar=f', '--preserve-mtime', '-b4096', '-zlz4hc,9', '-C4096',
                        '-T1230768000', '-U3bab92d2-3c05-543a-a066-14c89abffa71', '-E^xattr-name-filter',
                        str(image), str(tar)], check=True, capture_output=True)
        subprocess.run(['fsck.erofs', '--extract', str(image)], check=True, capture_output=True)
        with readonly_erofs(image, work / 'verify') as mounted:
            comparison = inv.compare(before | {'entries': entries}, inv.inventory(mounted))
            if not comparison['verified'] or identity(mounted / new_apk) != parsed:
                raise ValueError('Product RRO or unrelated graphics files failed readback')
        info = {'scope': 'QEMU framework product ExtServices overlay', 'verified': True,
                'base_image_sha256': BASE_SHA, 'base_receipt_sha256': RECEIPT_SHA, 'image': IMAGE,
                'image_sha256': hash_file(image), 'image_bytes': image.stat().st_size,
                'replacements': receipt['replacements'], 'stock_composer_control': False,
                'framework_overlay': receipt['framework_overlay'], 'comparison': comparison,
                'product_overlay': {'partition_sha256': PRODUCT_SHA, 'path': f'/product/overlay/{FILENAME}',
                                    'source_path': new_apk, 'apk_sha256': APK_SHA, 'selinux': LABEL,
                                    'metadata': apk, 'decoded': parsed}}
        destination.mkdir()
        shutil.copyfile(image, destination / IMAGE)
        (destination / 'verification.json').write_text(json.dumps(info, indent=2) + '\n')
        print(json.dumps({key: info[key] for key in ('image_sha256', 'image_bytes', 'scope')}))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('destination', type=Path)
    output = parser.parse_args().destination.resolve()
    if (output.parent != HERE or output.exists() or os.geteuid() or
            os.readlink('/proc/self/ns/mnt') == os.readlink('/proc/1/ns/mnt')):
        parser.error('Use a fresh local fixture directory and a private WSL mount namespace')
    build(output)
