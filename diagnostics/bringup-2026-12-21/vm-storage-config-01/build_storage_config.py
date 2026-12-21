"""Add a single labeled tmpfs fstab to the health-enabled VM EROFS. Offline only."""
from argparse import ArgumentParser
from base64 import b64decode
from dataclasses import replace
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
RAM = ROOT / 'recovery-volume-bundle-01/handoff/ram14'
ADVANCE = RAM / 'framework-advance-01'
SOURCE = ADVANCE / 'prepare_storage.py'
SOURCE_SHA = '34a9118416aff174deb3fc41362ee46dd90cc90f5337be9325f3610b6ba129a1'
CONTROL = ROOT / 'health-donor-01/overlay'
IMAGE = 'cf14-17088453-simpledrm-vendor.erofs.img'
IMAGE_SHA = '2598775bfa0494539d0724891bb386d9204fa05f0bc01df285ccb1d98b7e8775'
RECEIPT = 'verification.json'
HEALTH_SHA = 'd55effbe48bc121606a5064e3a14bc8f3c6f77281867a7f5c1d6cf6b28be8dea'
FSTAB_SHA = '434df688db3af8e0cde20e2f015d5fc3c918f48903b79c03101d80f061643fd3'
FSTAB = 'etc/fstab.bloodrose_virt'
LABEL = 'u:object_r:vendor_configs_file:s0'
COMPOSER = 'bin/hw/android.hardware.graphics.composer3-service.ranchu'
CONTROLS = {
    'candidate-29-ram-storage-binder': 'd801b2bd91e52f4c4ffd7f5e1f2bcbe7edafcad7c4a8631c553facc1cae6c56a',
    'candidate-30-ram-zygote': '0fe119893c498680f2f67b87cf7a637e974e798cfe2ed26354d5941d64aea6f8',
}
UUID = 'ef28176d-13fc-58e3-86db-698084b606f4'

sys.path[:0] = [str(ADVANCE), str(RAM), str(ROOT / 'software-hwc-cuttlefish-01')]
from build_vendor_overlay import hash_file, load_tool, readonly_erofs


def require(condition, error):
    if not condition:
        raise ValueError(error)


def checked(path, digest):
    require(path.resolve() == path and path.is_file() and hash_file(path) == digest,
            'Unexpected input: ' + str(path))
    return path


def sources():
    checked(SOURCE, SOURCE_SHA)
    from prepare_storage import TABLE, FSTAB as basename, prep
    require(FSTAB == 'etc/' + basename and len(TABLE) == 133 and sha256(TABLE).hexdigest() == FSTAB_SHA and
            TABLE.count(b'\n') == 1 and TABLE.endswith(b'\n') and
            TABLE.split() == [b'tmpfs', b'/data', b'tmpfs', b'nosuid,nodev,mode=0771,uid=1000,gid=1000,'
                              b'size=192m,noswap,rootcontext=u:object_r:system_data_root_file:s0', b'defaults'],
            'Only the exact #29 RAM-only tmpfs table is supported')
    parent = json.loads(checked(CONTROL / RECEIPT, HEALTH_SHA).read_bytes())
    require(parent['image'] == IMAGE and parent['image_sha256'] == IMAGE_SHA and
            parent['verified'] and parent['comparison']['verified'], 'Unexpected health receipt')
    previous = None
    for name, pin in CONTROLS.items():
        receipt = json.loads(checked(ADVANCE / name / 'prepared.json', pin).read_bytes())
        volumes = prep.candidate_volumes(receipt)
        require(receipt['health_hal'] and receipt['full_product'] and receipt['product_services'] and
                receipt['graphics_overlay']['receipt_sha256'] == HEALTH_SHA and
                receipt['graphics_overlay']['composer_sha256'] == parent['replacements'][COMPOSER]['new_sha256']
                and [v.name for v in volumes] == ['system','system-ext','product','graphics','private-graphics']
                and volumes[3].path == CONTROL / IMAGE and volumes[3].sha == IMAGE_SHA and
                (previous is None or volumes == previous), 'Inconsistent controls')
        previous = volumes
    # Recheck the actual four other files, not just the prior archive manifest.
    for volume in volumes:
        require(checked(volume.path, volume.sha).stat().st_size == volume.size, volume.name)
    return parent, volumes, TABLE, prep.bundle_digest


def addition(baseline, table):
    entries = baseline['entries']
    require(baseline['complete'] and not baseline['hardlink_groups'] and FSTAB not in entries and
            entries['etc']['type'] == 'directory' and len(entries) == 52, 'Unexpected stock inventory')
    peer = entries['etc/init/allocator.rc']
    require(peer['type'] == 'regular' and peer['uid'] == peer['gid'] == 0 and
            peer['mode'] == '0644' and peer['nlink'] == 1 and peer['selinux'] == LABEL and
            not peer['capability_present'] and list(peer['xattrs']) == ['security.selinux'] and
            b64decode(peer['xattrs']['security.selinux']['base64']) == LABEL.encode(),
            'Missing exact vendor_configs_file metadata')
    return peer | {'mode': '0444', 'size': len(table), 'sha256': FSTAB_SHA}


def certify(inv, baseline, actual, item):
    expected = baseline | {'entries': baseline['entries'] | {FSTAB: item}}
    exact = inv.compare(expected, actual)
    delta = inv.compare(baseline, actual, allow_add=FSTAB)
    require(exact['verified'] and delta['verified'] and delta['added'] == [FSTAB] and
            actual['entries'].get(FSTAB) == item, 'Differences outside the sole fstab addition')
    # The one extra directory entry changes the encoded size of etc only.
    sizes = {n: [e['size'], actual['entries'][n]['size']] for n, e in baseline['entries'].items()
             if e['type'] == 'directory' and e['size'] != actual['entries'][n]['size']}
    require(set(sizes) <= {'etc'}, 'Unexpected encoded size change outside etc')
    return exact, delta, sizes


def run(output, verify_only):
    require('microsoft' in os.uname().release.lower() and os.geteuid() == 0 and
            os.readlink('/proc/self/ns/mnt') != os.readlink('/proc/1/ns/mnt'),
            'Use WSL in a private mount namespace')
    require(output.parent == HERE and output.resolve() == output and
            (output.is_dir() if verify_only else not output.exists()), 'Use a new local output or --verify')
    if verify_only:
        require({p.name for p in output.iterdir()} == {IMAGE, RECEIPT} and
                all(p.is_file() and not p.is_symlink() for p in output.iterdir()), 'Unexpected output layout')
    parent, volumes, table, bundle_digest = sources()
    inv = load_tool('inventory_erofs')
    tar = load_tool('rebuild_erofs_vndk31_tar')
    with TemporaryDirectory(prefix='br-vm-fstab-') as temp:
        work = Path(temp)
        archive = work / 'image.tar'
        image = (output if verify_only else work) / IMAGE
        with readonly_erofs(CONTROL / IMAGE, work / 'base') as base:
            baseline = inv.inventory(base)
            item = addition(baseline, table)
            require(all(baseline['entries'][n] == e for n, e in parent['health_hal']['entries'].items()),
                    'Health HAL inventory mismatch')
            if not verify_only:
                with archive.open('xb') as stream:
                    tar.write_tar(stream, baseline['entries'] | {FSTAB: item},
                                  lambda name: table if name == FSTAB else base / name)
        if not verify_only:
            subprocess.run(['nice','-n','10','mkfs.erofs','--tar=f','--preserve-mtime','-b4096','-zlz4hc,9',
                            '-C4096','-T1230768000','-U'+UUID,'-E^xattr-name-filter',image,archive],
                           check=True, stdout=subprocess.DEVNULL)
        subprocess.run(['fsck.erofs','--extract',image], check=True, stdout=subprocess.DEVNULL)
        with readonly_erofs(image, work / 'output') as mount:
            actual = inv.inventory(mount)
            exact, delta, sizes = certify(inv, baseline, actual, item)
            require((mount / FSTAB).read_bytes() == table, 'Table differs from prepare_storage.TABLE')
        new = replace(volumes[3], path=output / IMAGE, size=image.stat().st_size, sha=hash_file(image))
        changed = tuple(new if v.name == 'graphics' else v for v in volumes)
        receipt = parent | {
            'scope': 'Diskless Android VM with donor Health and one labeled tmpfs-only fstab.',
            'health_image_sha256': IMAGE_SHA, 'health_receipt_sha256': HEALTH_SHA,
            'image_sha256': new.sha, 'image_bytes': new.size, 'fsck_verified': True,
            'comparison': exact, 'comparison_to_health': delta,
            'storage_config': {'path': FSTAB, 'sha256': FSTAB_SHA, 'selinux': LABEL, 'metadata': item,
                               'source_sha256': SOURCE_SHA, 'source': SOURCE.relative_to(ROOT).as_posix(),
                               'comparison_to_health': delta, 'encoded_directory_bytes': sizes,
                               'controls': CONTROLS, 'baseline_entries': len(baseline['entries']),
                               'verified_entries': len(actual['entries'])},
            'identical_volumes': [v.name for v in volumes if v.name != 'graphics'],
            'volumes': {v.name: {'sha256': v.sha, 'bytes': v.size} for v in changed},
            'bundle_sha256': bundle_digest(changed), 'bundle_bytes': sum(v.size for v in changed)}
        raw = (json.dumps(receipt, indent=2) + '\n').encode()
        if verify_only:
            require(raw == (output / RECEIPT).read_bytes(), 'Verification receipt differs')
        else:
            with TemporaryDirectory(dir=HERE) as tmp:
                stage = Path(tmp) / 'result'
                stage.mkdir()
                shutil.copyfile(image, stage / IMAGE)
                checked(stage / IMAGE, new.sha)
                (stage / RECEIPT).write_bytes(raw)
                stage.rename(output)
        print(json.dumps({k:receipt[k] for k in ('image_sha256','image_bytes','bundle_sha256','bundle_bytes',
                                                'identical_volumes','comparison_to_health')} |
                         {'receipt_sha256':hash_file(output / RECEIPT), 'directory_bytes':sizes}))


if __name__ == '__main__':
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, default=HERE / 'overlay')
    parser.add_argument('--verify', action='store_true')
    args = parser.parse_args()
    run(args.output.absolute(), args.verify)
