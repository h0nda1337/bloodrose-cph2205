"""Generate and verify two isolated RAM-preview graphics images with the base location feature."""
import argparse
from contextlib import contextmanager
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
BASE = ROOT / 'ui-radio-profile-01'
PIN = {'vm': '4764518adf101445843bc030485005675926768ca0f62fbf49cc0b1b3ea863c7',
       'physical': 'cbe344088bb806a8b79a99a764849cc1be0003e369db6bb15387c03b98933fa4'}
UUID = {'vm': 'eb597577-fd11-52ac-846d-762a243a1b26',
        'physical': '6707ad86-efc6-5177-a029-73e076ae3771'}
HELPER = '452567d882221b6b42fe9ad705d7e0a4715d68f32255ebe80cf949d86f628b71'
XML = 'etc/sysconfig/bloodrose-location.xml'
FEATURE = b'<permissions>\n    <feature name="android.hardware.location"/>\n</permissions>\n'
SHA = 'b68036acfa70cb3fdb2856128b261120e8e43e639ee168e9e7b7ef9550e9f468'

def require(condition, why):
    if not condition:
        raise ValueError(why)

def digest(data):
    return sha256(data).hexdigest()

helper = BASE / 'erofs-physical/build.py'
require(helper.resolve() == helper and digest(helper.read_bytes()) == HELPER, 'Wrong radio builder')
import importlib.util
spec = importlib.util.spec_from_file_location('radio_physical_builder', helper)
radio = importlib.util.module_from_spec(spec)
spec.loader.exec_module(radio)
IMAGE, REPORT, DIR, PREV = radio.IMAGE, radio.REPORT, radio.FOLDER, radio.XML
pinned, ui, inventory, file_hash = radio.pinned, radio.ui, radio.inventory, radio.file_hash
ELF = radio.ELF


def private():
    require(os.geteuid() == 0 and 'microsoft' in os.uname().release.lower() and os.nice(0) == 19
            and os.readlink('/proc/self/ns/mnt') != os.readlink('/proc/1/ns/mnt'),
            'Require a private WSL namespace, nice -n 19')
    os.environ['TMPDIR'] = str(HERE)


@contextmanager
def mounted(image, pin):
    private()
    pinned(image, pin)
    subprocess.run(['fsck.erofs', '--extract', image], check=True, stdout=subprocess.DEVNULL)
    with TemporaryDirectory(dir=HERE) as d:
        subprocess.run(['mount', '-n', '-t', 'erofs', '-o', 'ro,loop,nosuid,nodev,noexec', image, d], check=True)
        try:
            flags = os.ST_RDONLY | os.ST_NOSUID | os.ST_NODEV | os.ST_NOEXEC
            require(os.statvfs(d).f_flag & flags == flags, 'Unsafe mount')
            yield Path(d)
        finally:
            subprocess.run(['umount', '-n', d], check=True)


def parent(branch):
    path = BASE / ('erofs-' + branch) / 'overlay'
    info = json.loads(pinned(path / REPORT, PIN[branch]))
    require(info['verified'] and info['fsck_verified'] and info['comparison']['verified']
            and info['image'] == IMAGE and info['radio_config']['sha256'] == radio.XML_PIN
            and info['entries_checked'] == 91, 'Unexpected radio control')
    return path, info


def expected(old, p):
    radio.check_tree(old, 91)
    e = old['entries']
    require({n for n in e if n.startswith(DIR+'/')} == {PREV}
            and e[PREV]['sha256'] == radio.XML_PIN and e[ELF]['sha256'] == p['composer_sha256']
            and e[DIR]['size'] == 58 and digest(FEATURE) == SHA, 'Wrong input')
    loc = e[PREV] | dict(size=len(FEATURE), sha256=SHA)
    require(loc['type'] == 'regular' and loc['mode'] == '0444' and loc['uid'] == loc['gid'] == 0 and
            loc['nlink'] == 1 and loc['selinux'] == radio.LABEL and not loc['capability_present'], 'Bad mode')
    # A regular file adds one EROFS dirent and the basename without changing the parent link count.
    return old | dict(entries=e | {DIR:e[DIR] | dict(size=58 + 12 + len(Path(XML).name)), XML:loc})


def audit(before, target, current):
    radio.check_tree(current, 92)
    full = radio.compare(target, current)
    original = radio.compare(before, current, allow_add=XML)
    require(full['verified'] and original['verified'] and current['entries'] == target['entries']
            and current['entries'][PREV] == before['entries'][PREV]
            and current['entries'][ELF] == before['entries'][ELF], 'Unexpected inventory changes')
    original.update(changed_encoded_sizes={DIR:[58, current['entries'][DIR]['size']]},
                    unchanged_original_files=True)
    return full, original


def volume_info(p, image, sha):
    selected = ui._roles(image, sha)
    with image.open('rb') as f:
        ui.validate_stream(selected[3], f)
    manifest = ui.manifest_for(selected)
    volumes = {v.name:dict(sha256=v.sha, bytes=v.size) for v in selected}
    require([k for k in p['volumes'] if p['volumes'][k] != volumes[k]] == ['graphics'],
            'Only graphics may differ')
    return dict(volumes=volumes, bundle_bytes=manifest['bundle_bytes'], bundle_sha256=manifest['bundle_sha256'])


def counterpart(current, volumes):
    vm = HERE / 'vm/overlay'
    proof = (vm/REPORT).read_bytes()
    p = json.loads(proof)
    require(p['base_receipt_sha256'] == PIN['vm'] and p['fsck_verified'] and
            p['builder_sha256'] == file_hash(Path(__file__)) and p['location_config']['sha256'] == SHA and
            p['composer_sha256'] == parent('vm')[1]['composer_sha256'], 'Wrong VM counterpart')
    with mounted(vm / IMAGE, p['image_sha256']) as tree:
        peer = inventory(tree)
    radio.check_tree(peer, 92)
    a, b = peer['entries'], current['entries']
    require(a == p['inventory'] and a | {ELF:b[ELF]} == b and a[ELF]['sha256'] == p['composer_sha256'] and
            b[ELF] == a[ELF] | dict(sha256=radio.E_SHA, size=8516424) and
            [k for k in volumes if volumes[k] != p['volumes'][k]] == ['graphics'], 'Not a compositor-only delta')
    return dict(verified=True, entries_checked=92, changed=[ELF], exact_other_entries=91,
                receipt_sha256=digest(proof), image_sha256=p['image_sha256'], bundle_sha256=p['bundle_sha256'])


def run(branch, verify):
    private()
    source, p = parent(branch)
    out = HERE / branch / 'overlay'
    require(out.resolve() == out and not out.is_symlink() and
            (out.is_dir() if verify else not out.exists()), 'New directory or --verify needed')
    out.parent.mkdir(exist_ok=True)
    with TemporaryDirectory(dir=HERE) as d:
        work = Path(d)
        stage = out if verify else work / 'overlay'
        if not verify:
            stage.mkdir()
        image, archive = stage / IMAGE, work / 'tree.tar'
        with mounted(source / IMAGE, p['image_sha256']) as tree:
            old = inventory(tree)
            wanted = expected(old, p)
            if not verify:
                with archive.open('xb') as f:
                    radio.write_tar(f, wanted['entries'], lambda n: FEATURE if n == XML else tree / n)
        if not verify:
            subprocess.run(['mkfs.erofs', '--tar=f', '--preserve-mtime', '-b4096', '-zlz4hc,9', '-C4096',
                            '-T1230768000', '-U'+UUID[branch], '-E^xattr-name-filter', image, archive],
                           check=True, stdout=subprocess.DEVNULL, env=dict(os.environ, TMPDIR=d))
        tag = file_hash(image)
        with mounted(image, tag) as tree:
            actual = inventory(tree)
            exact, delta = audit(old, wanted, actual)
            require((tree / XML).read_bytes() == FEATURE and (tree / PREV).read_bytes() == radio.xml_bytes(),
                    'Wrong XML content')
        records = volume_info(p, image, tag)
        entry = actual['entries'][XML]
        info = {k:p[k] for k in ('image','audio_hal','health_hal','framework_overlay','product_overlay',
            'health_image_sha256','health_receipt_sha256','storage_config','closure_sha256','sdk_sha256',
            'stock_composer_control','identical_volumes','replacements','composer_sha256','radio_config')}
        info.update(scope='Offline RAM preview with the generic Android location feature only.',
                    vm_only=branch == 'vm', vm_started=False, physical_execution=False, recovery_created=False,
                    verified=True, fsck_verified=True, image_sha256=tag, image_bytes=image.stat().st_size,
                    base_image_sha256=p['image_sha256'], base_receipt_sha256=PIN[branch],
                    parent_image_sha256=p['image_sha256'], parent_receipt_sha256=PIN[branch],
                    control_bundle_sha256=p['bundle_sha256'], builder_sha256=file_hash(Path(__file__)),
                    comparison=exact, comparison_to_parent=delta, inventory=actual['entries'], entries_checked=92,
                    location_config=dict(directory=DIR, path=XML, source=XML, target='vendor/'+XML,
                                         bytes=len(FEATURE), sha256=SHA, feature='android.hardware.location',
                                         metadata=entry, entries={k:actual['entries'][k] for k in (DIR,XML)}),
                    **records)
        if branch == 'physical':
            peer = counterpart(actual, info['volumes'])
            info.update(comparison_to_vm_location=peer, physical_selinux=p['physical_selinux'],
                        installed_composer=p['installed_composer'], vm_location_receipt_sha256=peer['receipt_sha256'],
                        vm39_image_sha256=p['base_image_sha256'], vm39_receipt_sha256=p['base_receipt_sha256'])
        raw = (json.dumps(info, indent=2) + '\n').encode()
        if verify:
            require((stage / REPORT).read_bytes() == raw, 'Report mismatch')
        else:
            with (stage / REPORT).open('xb') as f:
                f.write(raw)
            stage.rename(out)
        print(json.dumps({k:info[k] for k in ('image_sha256','image_bytes','bundle_sha256','bundle_bytes')}
                         | dict(receipt_sha256=digest(raw))))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('profile', choices=['vm','physical'])
    parser.add_argument('--verify', action='store_true')
    args = parser.parse_args()
    run(args.profile, args.verify)

