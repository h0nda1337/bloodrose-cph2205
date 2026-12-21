"""Build or verify the isolated VM-only KeyMint SOFTWARE vendor profile."""
import argparse
from contextlib import contextmanager
from hashlib import file_digest, sha256
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from tempfile import TemporaryDirectory
from xml.etree import ElementTree as ET

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
BASE = ROOT / 'ui-location-profile-01/vm/overlay'
SDK = ROOT / 'software-hwc-cuttlefish-01/sdk34-vendor.raw'
AUDIT = ROOT / 'vm-keymint-audit-01/receipt-01.json'
OUTPUT = HERE / 'overlay'
IMAGE = 'cf14-17088453-simpledrm-vendor.erofs.img'
REPORT = 'verification.json'
PARENT_PIN = '0e47c1a54b73326d4789c1f4aefb0ab14be61d50187bdf3334c39785380676c6'
AUDIT_PIN = '844681cef7c7b9d91af8ef621b9624ce0f0152b4e89a8fbc01c1e4078f1479c8'
UUID = '29907220-1a10-55e5-8465-c0934a29ea1a'
SERVICE = 'vendor.keymint-default'
ELF = 'bin/hw/android.hardware.security.keymint-service'
RC = 'etc/init/android.hardware.security.keymint-service.rc'
HELPERS = {
    'tools/inventory_erofs.py': '0d681a1857cb30ef69e8fc0169a04d1d3485939261deb06e1df289c3b6d61665',
    'tools/rebuild_erofs_vndk31.py': '446bcf07018482b20c83e2ac0811477f9a2eb15ba792fd7da1fa90fe734a5e06',
    'tools/rebuild_erofs_vndk31_tar.py': '9e380123f6a5e79971461bb53ae6f8d41a1acd776fd63acf50db7d06c10e7c4d',
    'recovery-volume-bundle-01/volumes.py': '119d502ed33b49655ba43b9f42e3ed4095b30d90470166f7c2bde35220081f8d',
}


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def digest(p):
    require(p.resolve() == p and p.is_file(), 'Unexpected path ' + str(p))
    with p.open('rb') as f:
        return file_digest(f, 'sha256').hexdigest()


def record(p, pin):
    require(digest(p) == pin, 'Input receipt mismatch ' + str(p))
    return json.loads(p.read_bytes())


for name, pin in HELPERS.items():
    require(digest(ROOT / name) == pin, 'Unknown helper ' + name)
sys.path[:0] = [str(ROOT / sub) for sub in ['tools', 'recovery-volume-bundle-01']]
from inventory_erofs import inventory, compare
from rebuild_erofs_vndk31_tar import write_tar
from volumes import Volume, bundle_digest, validate_stream


@contextmanager
def mounted(image, pin):
    require(digest(image) == pin, 'Image mismatch ' + str(image))
    kind, options = 'erofs', 'ro,loop,nodev,noexec,nosuid'
    if image == SDK:
        kind, options = 'ext4', options + ',noload'
    else:
        subprocess.run(['fsck.erofs', '--extract', image], check=True, stdout=subprocess.DEVNULL)
    with TemporaryDirectory(dir=HERE) as tmp:
        subprocess.run(['mount', '-n', '-t', kind, '-o', options, image, tmp], check=True)
        try:
            safe = os.ST_RDONLY | os.ST_NODEV | os.ST_NOSUID | os.ST_NOEXEC
            require(os.statvfs(tmp).f_flag & safe == safe, 'Unexpected mount flags')
            yield Path(tmp)
        finally:
            subprocess.run(['umount', '-n', tmp], check=True)


def inputs(guest, sdk, proof, old):
    require(proof['executable'] == '/' + ELF and proof['evidence']['static_level_name'] == 'SOFTWARE'
            and proof['evidence']['static_level'] == 0 and not proof['missing_strong_imports_in_union']
            and len(proof['sdk']) == 13 and len(proof['services']) == 4
            and all(proof['policy']['individual_allow_checks'].values()), 'Incomplete static evidence')
    files, external = {}, set()
    for name, entry in (proof['sdk'] | proof['services']).items():
        rel = name[1:] if name.startswith('/') else 'lib64/' + name
        path = sdk / rel
        require(rel not in old['entries'] and rel not in files and path.resolve() == path and path.is_file()
                and not (guest / rel).exists(), 'Collision or invalid SDK entry ' + rel)
        obj = inventory(path)
        item = obj['entries']['.']
        group, mode = (2000, '0755') if rel == ELF else (0, '0644')
        label = 'hal_keymint_default_exec' if rel == ELF else (
            'vendor_configs_file' if rel.startswith('etc/') else 'vendor_file')
        require(obj['complete'] and item['type'] == 'regular' and item['nlink'] == 1
                and (item['uid'], item['gid'], item['mode']) == (0, group, mode)
                and item['selinux'] == entry['label'] == 'u:object_r:' + label + ':s0'
                and list(item['xattrs']) == ['security.selinux'] and not item['capability_present']
                and item['sha256'] == entry['sha256'], 'SDK metadata mismatch ' + rel)
        if name in proof['sdk']:
            elf = subprocess.check_output(['readelf', '-hWd', path], text=True)
            needed = re.findall(r'Shared library: \[([^\]]+)\]', elf)
            require('ELF64' in elf and 'AArch64' in elf and needed == entry['needed']
                    and item['size'] == entry['bytes'], 'ELF mismatch ' + rel)
            external.update(set(needed) - proof['sdk'].keys())
        files[rel] = item
    require(external == proof['boundary_names'].keys() and len(files) == 17
            and not any('lib64/' + k in old['entries'] for k in external), 'Unexpected vendor resolution')
    return files


def endpoints(tree, proof, installed):
    expected_rc = ['service ' + SERVICE + ' /vendor/' + ELF, 'class early_hal', 'user nobody']
    hits, names = [], []
    for path in sorted((tree / 'etc/init').glob('*.rc')):
        lines = [s.strip() for s in path.read_text().splitlines()]
        if any(s.split()[:2] == ['service', SERVICE] for s in lines):
            require(lines == expected_rc, 'Different service declaration')
            hits.append(path.relative_to(tree).as_posix())
    require(hits == ([RC] if installed else []), 'Duplicate or missing KeyMint RC')
    for path in sorted((tree / 'etc/vintf').rglob('*.xml')):
        manifest = ET.parse(path).getroot()
        for hal in manifest.findall('hal'):
            package = hal.findtext('name', '')
            if package.startswith('android.hardware.security.'):
                require(hal.attrib.get('format') == 'aidl' and len(hal.findall('fqname')) == 1
                        and not hal.findall('interface'), 'Unexpected security manifest')
                names.append((package + '.' + hal.findtext('fqname'), hal.findtext('version')))
    expected = [(s['service'], s['declared_version']) for entry in proof['services'].values()
                for s in entry.get('services', [])]
    require(len(expected) == 4 and sorted(names) == (sorted(expected) if installed else []),
            'Wrong AIDL services')


def check_tree(t, count):
    require(t['complete'] and not t['errors'] and not t['hardlink_groups']
            and len(t['entries']) == t['summary']['selinux_labeled_entries'] == count, 'Incomplete tree')


def target(t, added):
    # Each touched directory fits a single block, with one 12-byte dirent per basename.
    entries = t['entries'] | added
    changed = {}
    for name in added:
        parent, basename = name.rsplit('/', 1)
        base = entries[parent]
        size = base['size'] + 12 + len(basename.encode())
        require(base['type'] == 'directory' and size < 4096, 'Unexpected directory ' + parent)
        entries[parent] = base | dict(size=size)
        changed[parent] = [t['entries'][parent]['size'], size]
    require(set(changed) == {'bin/hw', 'etc/init', 'etc/vintf/manifest', 'lib64'}, 'Outside KeyMint scope')
    return t | dict(entries=entries), changed


def volumes(p, image, size, sha):
    names = ['system', 'system-ext', 'product', 'graphics', 'private-graphics']
    witnesses = ['system/build.prop', 'etc/build.prop', 'etc/build.prop', 'etc/vintf/manifest.xml', 'surfaceflinger']
    original = [Volume(n, Path('.'), p['volumes'][n]['bytes'], p['volumes'][n]['sha256'], w)
                for n, w in zip(names, witnesses, strict=True)]
    require(list(p['volumes']) == names and bundle_digest(original) == p['bundle_sha256']
            and sum(v.size for v in original) == p['bundle_bytes'], 'Invalid starting bundle')
    new = original.copy()
    new[3] = Volume('graphics', image, size, sha, witnesses[3])
    with image.open('rb') as fp:
        validate_stream(new[3], fp)
    return dict(volumes={v.name: dict(sha256=v.sha, bytes=v.size) for v in new},
                bundle_sha256=bundle_digest(new), bundle_bytes=sum(v.size for v in new),
                identical_volumes=[v.name for v in original if v.name != 'graphics'])


def run(verify):
    require(os.geteuid() == 0 and 'microsoft' in os.uname().release.lower() and os.nice(0) == 19
            and os.readlink('/proc/self/ns/mnt') != os.readlink('/proc/1/ns/mnt'),
            'Requires a private WSL mount namespace at nice 19')
    os.environ['TMPDIR'] = str(HERE)
    require(OUTPUT.resolve() == OUTPUT and not OUTPUT.is_symlink(), 'Unsafe output directory')
    if verify:
        require({f.name for f in OUTPUT.iterdir()} == {IMAGE, REPORT} and
                all(f.is_file() and not f.is_symlink() and f.stat().st_nlink == 1 for f in OUTPUT.iterdir()),
                'Unexpected output files')
    else:
        require(not OUTPUT.exists(), 'Use --verify for existing output')
    p, proof = record(BASE / REPORT, PARENT_PIN), record(AUDIT, AUDIT_PIN)
    require(p['vm_only'] and p['verified'] and p['fsck_verified'] and p['comparison']['verified']
            and p['sdk_sha256'] == proof['sdk_sha256'] and p['image'] == IMAGE, 'Wrong location profile')
    with TemporaryDirectory(dir=HERE) as tmp:
        work = Path(tmp)
        stage = OUTPUT if verify else work / 'result'
        image, tar = stage / IMAGE, work / 'tree.tar'
        with mounted(BASE / IMAGE, p['image_sha256']) as tree, mounted(SDK, proof['sdk_sha256']) as sdk:
            old = inventory(tree)
            check_tree(old, 92)
            require(old['entries'] == p['inventory'], 'Unexpected VM content')
            endpoints(tree, proof, False)
            added = inputs(tree, sdk, proof, old)
            wanted, dir_sizes = target(old, added)
            if not verify:
                stage.mkdir()
                with tar.open('xb') as fp:
                    write_tar(fp, wanted['entries'], lambda n: (sdk if n in added else tree) / n)
        if not verify:
            subprocess.run(['mkfs.erofs', '--tar=f', '-b4096', '-zlz4hc,9', '-C4096',
                            '--preserve-mtime', '-U'+UUID, '-E^xattr-name-filter', image, tar],
                           check=True, stdout=subprocess.DEVNULL, env=dict(os.environ, SOURCE_DATE_EPOCH='1702768060'))
        sha, size = digest(image), image.stat().st_size
        with mounted(image, sha) as tree:
            fresh = inventory(tree)
            check_tree(fresh, 109)
            endpoints(tree, proof, True)
            exact, delta = compare(wanted, fresh), compare(old, fresh)
            require(exact['verified'] and fresh['entries'] == wanted['entries']
                    and delta['added'] == sorted(added) and not delta['removed']
                    and not delta['mismatches'] and delta['hardlink_groups_preserved'],
                    'Unexpected vendor change: ' + str(exact['mismatches'])[:450])
            delta.update(verified=True, changed_encoded_sizes=dir_sizes, unchanged_original_files=True)
        info = {k:p[k] for k in ('image','audio_hal','health_hal','framework_overlay','product_overlay',
            'health_image_sha256','health_receipt_sha256','storage_config','closure_sha256','sdk_sha256',
            'stock_composer_control','replacements','composer_sha256','radio_config','location_config')}
        info.update(scope='VM only. SDK34 reference SOFTWARE KeyMint for disposable tmpfs guests.',
                    vm_only=True, tmpfs_required=True, vm_started=False, physical_execution=False,
                    recovery_created=False, verified=True, fsck_verified=True, image_sha256=sha, image_bytes=size,
                    base_image_sha256=p['image_sha256'], base_receipt_sha256=PARENT_PIN,
                    parent_image_sha256=p['image_sha256'], parent_receipt_sha256=PARENT_PIN,
                    control_bundle_sha256=p['bundle_sha256'], builder_sha256=digest(Path(__file__).resolve()),
                    helper_sha256=HELPERS, comparison=exact, comparison_to_parent=delta,
                    inventory=fresh['entries'], entries_checked=len(fresh['entries']),
                    keymint_hal=dict(service=SERVICE, executable=ELF, rc=RC, service_class='early_hal',
                        user='nobody', type='aidl', audit_sha256=AUDIT_PIN, evidence=proof['evidence'],
                        manifest_files=sorted(k for k in added if k.endswith('.xml')),
                        boundary_names=proof['boundary_names'], services=proof['services'],
                        entries=added, dynamic_link_tested=False, gatekeeper_included=False),
                    **volumes(p, image, size, sha))
        raw = (json.dumps(info, indent=2) + '\n').encode()
        if verify:
            require((stage / REPORT).read_bytes() == raw, 'Receipt mismatch')
        else:
            with (stage / REPORT).open('xb') as fp:
                fp.write(raw)
            stage.rename(OUTPUT)
        print(json.dumps({k:info[k] for k in ('image_sha256','image_bytes','bundle_sha256','bundle_bytes',
            'builder_sha256','entries_checked')} | dict(receipt_sha256=sha256(raw).hexdigest())))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--verify', action='store_true')
    run(parser.parse_args().verify)
