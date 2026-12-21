"""Audit and assemble a local, account-free RAM preview vendor image for CPH2205."""
import argparse
from contextlib import contextmanager
from hashlib import file_digest, sha256
from importlib.util import module_from_spec, spec_from_file_location
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
BASE = ROOT / 'ui-location-profile-01/physical/overlay'
PEER = ROOT / 'ui-keymint-profile-01/overlay'
OUT = HERE / 'overlay'
POLICY = ROOT / 'drm-cadence-01/policy-01/cadence.policy30'
PHYSICAL_PIN = 'cfd8cab1e8af5b07d6e3dd621906945913987f7c1fd3db3ea1d511e7b87a742f'
VM_PIN = '42abdfb71945083f1f5549c5b0fc79c42fadc9934d7a92f86668950593389f6c'
COMPOSER = 'bin/hw/android.hardware.graphics.composer3-service.ranchu'
E_PIN = '80dc399e427aca67c313b73d142a809938af345f0527e7a4c6653b192ab7c8cd'
UUID = '04a11be4-5527-5197-9e1d-6e9b83ec4a9e'
VM_RECIPE = 'ui-keymint-profile-01/build.py'
HELPERS = {
    VM_RECIPE: '5a6707dd0cb4119a6712d506a3d3f086a4b51e0e559a16a37487ee9ab7c658be',
    'physical-ui-capacity-01/ui_volumes.py': '42102eb8de6195ef3e855d8ba1eb1af074fdbda82ce116f28b9228956b1de20f',
    'drm-cadence-01/check_access.py': 'd8ffdd17068de192136c6cd0b51ca2092753267ded354eaaf21e3b0afafc93b7',
    'drm-cadence-01/policy.py': 'dde26cb4bd999993dc931888ebab755b7e92bf6c3662c71d8459952262c56d4c',
    'recovery-volume-bundle-01/handoff/audit_policy.py': '547206f7abfd2bb6591af5ee9d8eeb219a90ad55e182e5e39cab827ae58bb932',
    'hwservicemanager-vm-01/check_policy.py': '49e25c91ccddee1bcc41651a406cfe05a910ee97efcfbbb936c6db111aecdbb3',
    'software-hwc-cuttlefish-01/build_graphics_jit_policy.py': '4940ca8ce9ce1564e4200366212b7a2a662ab8d1a0ed7a5fe234c6c14ce05d85',
    'software-hwc-cuttlefish-01/build_simpledrm_graphics_policy.py': '902577ca8ca5a89bd8be8a2031b5fa0b0b2a05ccdd6428218945ec67e7617831',
}


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def digest(p):
    require(p.resolve() == p and p.is_file(), 'Unexpected file path ' + str(p))
    with p.open('rb') as f:
        return file_digest(f, 'sha256').hexdigest()


for path, pin in HELPERS.items():
    require(digest(ROOT / path) == pin, 'Unexpected helper ' + path)

# Use only the common inventory, SDK and EROFS checks. Keep all temporary
# mountpoints and build outputs under HERE, independent of the VM work tree.
spec = spec_from_file_location('vm_keymint', ROOT / VM_RECIPE)
vm = module_from_spec(spec)
spec.loader.exec_module(vm)
sys.path[:0] = [str(ROOT / d) for d in ('drm-cadence-01', 'physical-ui-capacity-01')]
from check_access import query
import ui_volumes as ui


@contextmanager
def mounted(image, pin):
    require(digest(image) == pin, 'Unexpected image ' + str(image))
    kind, opts = 'erofs', 'ro,loop,nodev,nosuid,noexec'
    if image == vm.SDK:
        kind, opts = 'ext4', opts + ',noload'
    else:
        subprocess.run(['fsck.erofs', '--extract', image], check=True, stdout=subprocess.DEVNULL)
    with TemporaryDirectory(dir=HERE) as d:
        subprocess.run(['mount', '-n', '-t', kind, '-o', opts, image, d], check=True)
        try:
            safe = os.ST_RDONLY | os.ST_NOEXEC | os.ST_NOSUID | os.ST_NODEV
            require(os.statvfs(d).f_flag & safe == safe, 'Unexpected mount options')
            yield Path(d)
        finally:
            subprocess.run(['umount', '-n', d], check=True)


def physical_access(base, audit):
    # Evaluate existing rules in memory against the physical policy, not the VM policy.
    policy = base['physical_selinux']
    require(digest(POLICY) == policy['policy_sha256'], 'Wrong offline policy')
    rules = []
    for key in audit['policy']['individual_allow_checks']:
        domain, dest, perm = key.split()
        target, kind = dest.split(':')
        role = 'r' if kind in ('process', 'binder') else 'object_r'
        rules.append((domain, role + ':' + target, kind, perm))
    rules.extend([('hal_keymint_default', 'object_r:vendor_file', 'file', 'read map execute getattr open'),
                  ('hal_keymint_default', 'r:servicemanager', 'binder', 'call')])
    checked = query(POLICY, rules)
    require(len(checked) == 17 and all(checked.values()), 'Missing permission in physical policy')
    return policy | dict(checked_keymint=checked)


def only_composer(physical, peer, count):
    require(len(physical) == len(peer) == count and physical.keys() == peer.keys(),
            'Different entry sets')
    require([n for n in physical if physical[n] != peer[n]] == [COMPOSER]
            and physical[COMPOSER] == peer[COMPOSER] | dict(sha256=E_PIN, size=8516424),
            'Expected only the physical composer E')


def controls():
    p = vm.record(BASE / vm.REPORT, PHYSICAL_PIN)
    ref = vm.record(PEER / vm.REPORT, VM_PIN)
    before = vm.record(vm.BASE / vm.REPORT, vm.PARENT_PIN)
    proof = vm.record(vm.AUDIT, vm.AUDIT_PIN)
    require(not p['vm_only'] and p['comparison_to_vm_location']['verified'] and ref['vm_only']
            and ref['tmpfs_required'] and not ref['keymint_hal']['gatekeeper_included']
            and p['vm_location_receipt_sha256'] == ref['parent_receipt_sha256'] == vm.PARENT_PIN
            and ref['builder_sha256'] == HELPERS[VM_RECIPE]
            and ref['keymint_hal']['audit_sha256'] == vm.AUDIT_PIN
            and ref['keymint_hal']['evidence'] == proof['evidence']
            and proof['evidence']['implementation'] == 'PureSoftKeymasterContext'
            and p['composer_sha256'] == E_PIN and p['inventory'][COMPOSER] == p['installed_composer'],
            'Invalid input profiles')
    for profile in (p, ref, before):
        require(profile['verified'] and profile['fsck_verified'] and profile['comparison']['verified']
                and profile['image'] == vm.IMAGE and profile['sdk_sha256'] == proof['sdk_sha256']
                and profile['volumes']['graphics'] == dict(bytes=profile['image_bytes'],
                                                           sha256=profile['image_sha256']), 'Profile mismatch')
    only_composer(p['inventory'], before['inventory'], 92)
    with mounted(PEER / vm.IMAGE, ref['image_sha256']) as peer:
        actual = vm.inventory(peer)
        vm.check_tree(actual, 109)
        vm.endpoints(peer, proof, True)
        require(actual['entries'] == ref['inventory'], 'VM image differs from VM receipt')
    return p, ref, proof


def assemble(work, image, p, proof, ref, verify):
    archive = work / 'vendor.tar'
    with mounted(BASE / vm.IMAGE, p['image_sha256']) as src, mounted(vm.SDK, proof['sdk_sha256']) as sdk:
        old = vm.inventory(src)
        vm.check_tree(old, 92)
        vm.endpoints(src, proof, False)
        require(old['entries'] == p['inventory'], 'Unexpected physical location profile')
        added = vm.inputs(src, sdk, proof, old)
        require(added == ref['keymint_hal']['entries'], 'SDK content differs from VM profile')
        expected, sizes = vm.target(old, added)
        only_composer(expected['entries'], ref['inventory'], 109)
        if not verify:
            with archive.open('xb') as f:
                vm.write_tar(f, expected['entries'], lambda n: (sdk if n in added else src) / n)
    if not verify:
        subprocess.run(['mkfs.erofs', '--tar=f', '-b4096', '-zlz4hc,9', '-C4096',
                        '--preserve-mtime', '-U'+UUID, '-E^xattr-name-filter', image, archive],
                       check=True, stdout=subprocess.DEVNULL,
                       env=dict(os.environ, SOURCE_DATE_EPOCH='1702768060'))
    sha = digest(image)
    with mounted(image, sha) as dest:
        fresh = vm.inventory(dest)
        vm.check_tree(fresh, 109)
        vm.endpoints(dest, proof, True)
        exact, delta = vm.compare(expected, fresh), vm.compare(old, fresh)
        require(exact['verified'] and fresh['entries'] == expected['entries']
                and delta['added'] == sorted(added) and not delta['removed'] and not delta['mismatches']
                and delta['hardlink_groups_preserved'], 'Unexpected EROFS delta')
        delta.update(verified=True, changed_encoded_sizes=sizes, unchanged_original_files=True)
        require(delta == ref['comparison_to_parent'], 'Physical and VM deltas differ')
        only_composer(fresh['entries'], ref['inventory'], 109)
    return sha, fresh['entries'], exact, delta


def manifest(p, ref, image, sha, full):
    size = image.stat().st_size
    bundle = vm.volumes(p, image, size, sha)
    # Use the physical path and capacity checks, keeping the other four pins unchanged.
    roles = ui.prepare_volumes(image, sha) if full else ui._roles(image, sha)
    require(ui.bundle_digest(roles) == bundle['bundle_sha256']
            and sum(v.size for v in roles) == bundle['bundle_bytes']
            and {v.name: dict(bytes=v.size, sha256=v.sha) for v in roles} == bundle['volumes']
            and [v.name for v in roles if bundle['volumes'][v.name] != ref['volumes'][v.name]] == ['graphics'],
            'Physical bundle mismatch')
    return bundle


def run(verify, full):
    require(os.geteuid() == 0 and 'microsoft' in os.uname().release.lower() and os.nice(0) == 19
            and os.readlink('/proc/self/ns/mnt') != os.readlink('/proc/1/ns/mnt'),
            'Private WSL mount namespace and nice 19 required')
    require(OUT.resolve() == OUT and not OUT.is_symlink(), 'Unexpected output path')
    os.environ['TMPDIR'] = str(HERE)
    if verify:
        require({f.name for f in OUT.iterdir()} == {vm.IMAGE, vm.REPORT} and
                all(f.is_file() and not f.is_symlink() and f.stat().st_nlink == 1 for f in OUT.iterdir()),
                'Unexpected outputs')
    else:
        require(not OUT.exists(), 'Use --verify for existing results')
    p, ref, proof = controls()
    policy = physical_access(p, proof)
    with TemporaryDirectory(dir=HERE) as d:
        work = Path(d)
        stage = OUT if verify else work / 'overlay'
        if not verify:
            stage.mkdir()
        image = stage / vm.IMAGE
        sha, entries, exact, delta = assemble(work, image, p, proof, ref, verify)
        bundle = manifest(p, ref, image, sha, full)
        peer = dict(verified=True, entries_checked=109, changed=[COMPOSER], exact_other_entries=108,
                    receipt_sha256=VM_PIN, image_sha256=ref['image_sha256'], bundle_sha256=ref['bundle_sha256'])
        info = {k:p[k] for k in ('image','audio_hal','health_hal','framework_overlay','product_overlay',
            'health_image_sha256','health_receipt_sha256','storage_config','closure_sha256','sdk_sha256',
            'stock_composer_control','replacements','composer_sha256','radio_config','location_config',
            'installed_composer','vm_location_receipt_sha256','vm39_image_sha256','vm39_receipt_sha256')}
        info.update(scope='Offline and account-free CPH2205 RAM preview only. SDK34 SOFTWARE KeyMint.',
                    vm_only=False, tmpfs_required=True, disposable_data_required=True, offline_required=True,
                    accounts_allowed=False, real_credentials_allowed=False, vm_started=False,
                    physical_execution=False, recovery_created=False, verified=True, fsck_verified=True,
                    image_sha256=sha, image_bytes=image.stat().st_size,
                    base_image_sha256=p['image_sha256'], base_receipt_sha256=PHYSICAL_PIN,
                    parent_image_sha256=p['image_sha256'], parent_receipt_sha256=PHYSICAL_PIN,
                    control_bundle_sha256=p['bundle_sha256'], builder_sha256=digest(Path(__file__).resolve()),
                    helper_sha256=HELPERS | vm.HELPERS, comparison=exact, comparison_to_parent=delta,
                    comparison_to_vm_keymint=peer, vm_keymint_receipt_sha256=VM_PIN,
                    physical_selinux=policy, inventory=entries, entries_checked=len(entries),
                    keymint_hal=ref['keymint_hal'], **bundle)
        raw = (json.dumps(info, indent=2) + '\n').encode()
        if verify:
            require((stage / vm.REPORT).read_bytes() == raw, 'Receipt mismatch')
        else:
            with (stage / vm.REPORT).open('xb') as f:
                f.write(raw)
            stage.rename(OUT)
        print(json.dumps({k:info[k] for k in ('image_sha256','image_bytes','bundle_sha256','bundle_bytes',
            'builder_sha256','entries_checked')} | dict(receipt_sha256=sha256(raw).hexdigest(),
                                                       all_volumes_hashed=full)))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--verify', action='store_true')
    parser.add_argument('--full', action='store_true', help='Also stream and hash the four external images')
    args = parser.parse_args()
    run(args.verify, args.full)
