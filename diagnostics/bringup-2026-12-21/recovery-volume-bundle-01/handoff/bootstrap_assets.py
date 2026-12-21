"""Select the pinned Android RC and supporting metadata from the verified VM archive."""

import argparse
from hashlib import sha256
import json
from pathlib import Path
import stat
import sys


HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
VM19 = (ROOT / 'kernel-reference/selinux-qemu-kernel10-01/android-motorola-bootanim-19-sequence-capture'
        / 'initramfs-vm-only.cpio.gz')
VM19_SHA = 'fcc555b33f87dfad8e54343e33ff42085339ebde7fcf4962469a79fd77c43494'
ASSETS = (
    'bloodrose/init.rc', 'bloodrose/normal-apex.rc', 'bloodrose/zygote.rc', 'bloodrose/zygote-rlimit.rc',
    'bloodrose/fsverity.rc', 'bloodrose/stock-binder.rc', 'bloodrose/headless.rc', 'bloodrose/storage.rc',
    'bloodrose/hidl.rc', 'bloodrose/suspend.rc', 'bloodrose/surfaceflinger.rc', 'bloodrose/virtio-drm.rc',
    'vendor/build.prop', 'product/etc/build.prop', 'vendor/etc/selinux/plat_sepolicy_vers.txt',
    'vendor/etc/selinux/vendor_file_contexts', 'vendor/etc/selinux/vendor_property_contexts',
)


def assets_header(output):
    sys.path.insert(0, str(ROOT / 'reference-uefi/scripts'))
    from recovery_image import inflate_ramdisk, parse_newc

    sealed = VM19.read_bytes()
    if sha256(sealed).hexdigest() != VM19_SHA:
        raise RuntimeError('The verified VM #19 archive SHA-256 changed')
    files = {entry.name: entry for entry in parse_newc(inflate_ramdisk(sealed))}
    records = []
    lines = ['/* Generated from the pinned VM #19 archive. */']
    for index, name in enumerate(ASSETS):
        entry = files[name]
        mode = entry.fields[1]
        if not stat.S_ISREG(mode) or mode & 0o777 != 0o444 or entry.fields[2:4] != (0, 0) or not entry.data:
            raise RuntimeError(f'Unexpected archive ownership or mode: {name}')
        lines.append(f'static const unsigned char asset_{index}[] = {{')
        for pos in range(0, len(entry.data), 24):
            lines.append('    ' + ', '.join(f'0x{byte:02x}' for byte in entry.data[pos:pos + 24]) + ',')
        lines.append('};')
        records.append({'name': name, 'sha256': sha256(entry.data).hexdigest(), 'bytes': len(entry.data)})
    lines.append('static const struct bootstrap_asset bootstrap_assets[] = {')
    for index, entry in enumerate(records):
        lines.append(f'    {{"/{entry["name"]}", asset_{index}, sizeof(asset_{index}), "{entry["sha256"]}"}},')
    lines.append('};')
    output.write_text('\n'.join(lines) + '\n', encoding='ascii', newline='\n')
    return {'archive_sha256': VM19_SHA, 'assets': records}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(assets_header(args.output), indent=2))


if __name__ == '__main__':
    main()
