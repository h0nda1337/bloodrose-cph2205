"""Prepare the diskless VM #33 private-graphics EROFS and its five-volume manifest."""
import argparse
from base64 import b64decode
from dataclasses import replace
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from tempfile import TemporaryDirectory

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
PLAYER = HERE.parent / 'native-01/bootanimation'
PLAYER_BUILD = '96e359bea2a085c6a22e9aae0c07b7b27d3fcfb50622034cfba24c4f36c600ab'
RAM = ROOT / 'recovery-volume-bundle-01/handoff/ram14'
SOURCE = RAM / 'candidate-31-present-cost/prepared.json'
PREPARED = '581c051e2811628ff2c28358fe1930daff3582cc0c49b39be10b5fb66113270d'
INPUT = ROOT / 'drm-cadence-01/graphics-present-01/manifest.json'
MANIFEST = 'd07f5487373f1c0e8598d4d504cfb7b03612134d1ec061176bc0d2ec184102b5'
PRIVATE = ROOT / 'software-egl-cuttlefish-01/surfaceflinger-private-callback-compat-01'
CONTROL = '137ca3ec388eddfb79d275bcc399f160dc71881fd113c34666bb3c285e6c9b99'
RECEIPT = 'b9ff7fbf8c4ebf579320b63f8cdcbefbe6a7755b0d52c7fe285d7770751b040d'
STOCK = '2385c15c0d5dce6fc6ac68e66a5d4fd8bc3d184da83297c04a67b46a8583320b'
RC = b'service bootanim /system/bin/bootanimation'
IMAGE = 'surfaceflinger-private-libgui.erofs.img'
NAME = 'bootanimation'
ORIGINAL = 'system/bin/' + NAME
LABEL = 'u:object_r:bootanim_exec:s0'
UUID = '712e505c-7789-54f8-85e8-3052d38ac6ff'
sys.path[:0] = [str(ROOT / 'kernel14-physical-launcher-01'), str(ROOT / 'software-hwc-cuttlefish-01')]
from build_vendor_overlay import hash_file, load_tool, readonly_erofs
from transport import load_manifest
from volumes import bundle_digest, validate_stream


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def checked(path, pin):
    require(path.resolve() == path and path.is_file() and re.fullmatch('[a-f0-9]{64}', pin)
            and hash_file(path) == pin, 'Unknown input: ' + str(path))
    return path


def metadata(volumes):
    return {v.name: {'sha256': v.sha, 'bytes': v.size} for v in volumes}


def manifest(volumes):
    return {'bundle_sha256': bundle_digest(volumes), 'bundle_bytes': sum(v.size for v in volumes),
            'volumes': [{'name': v.name, 'path': v.path.relative_to(ROOT).as_posix(),
                         'bytes': v.size, 'sha256': v.sha, 'witness': v.witness} for v in volumes]}


def control():
    prepared = json.loads(checked(SOURCE, PREPARED).read_bytes())
    parent = json.loads(checked(PRIVATE / 'verification.json', RECEIPT).read_bytes())
    volumes = tuple(load_manifest(INPUT, MANIFEST))
    require(len(volumes) == 5 and volumes[0].name == 'system' and volumes[4].name == 'private-graphics'
            and volumes[4].path == PRIVATE / IMAGE and volumes[4].sha == parent['image_sha256'] == CONTROL
            and volumes[4].size == parent['image_bytes'] and volumes[4].witness == 'surfaceflinger'
            and parent['verified'] and parent['comparison']['verified']
            and parent['replacement']['sha256'] == prepared['callback_writer']
            and prepared['volumes'] == metadata(volumes)
            and prepared['bundle_sha256'] == bundle_digest(volumes)
            and prepared['bundle_bytes'] == sum(v.size for v in volumes)
            and prepared['profile'] == 'oppo-guest-palette'
            and not prepared.get('framework_probe') and not prepared.get('full_product')
            and prepared['graphics_overlay']['sha256'] == volumes[3].sha,
            'Mismatch between #31 and the private SurfaceFlinger control')
    for v in volumes:
        require(v.path == v.path.resolve() and v.path.is_file(), 'Expected regular EROFS file')
        with v.path.open('rb') as stream:
            validate_stream(v, stream)
    return volumes, parent


def reference(inv, system):
    path = system / ORIGINAL
    require(path.resolve() == path and path.is_file() and
            (system / 'system/etc/init/bootanim.rc').read_bytes().splitlines()[0] == RC,
            'Unexpected original service or path')
    report = inv.inventory(path)
    info = report['entries']['.']
    require(report['complete'] and info['type'] == 'regular' and info['nlink'] == 1 and
            info['uid'] == 0 and info['gid'] == 2000 and info['mode'] == '0755' and
            not info['capability_present'] and info['mtime_ns'] == 1230768000000000000 and
            info['sha256'] == STOCK and info['selinux'] == LABEL and list(info['xattrs']) == ['security.selinux']
            and b64decode(info['xattrs']['security.selinux']['base64']) == LABEL.encode(),
            'Unexpected original executable or metadata')
    return info


def baseline(inv, mount, parent):
    original = inv.inventory(mount)
    require(original['complete'] and not original['hardlink_groups'] and
            original['entries'] == parent['entries'] and NAME not in original['entries']
            and len(original['entries']) == 5, 'Unexpected private-graphics tree')
    return original


def player(pin):
    binary = checked(PLAYER, pin)
    size = binary.stat().st_size
    require(0 < size < 64 * 1024**2 and pin != STOCK, 'Unexpected CPU producer')
    header = binary.read_bytes()[:64]
    require(header[:6] == b'\x7fELF\x02\x01' and header[16:20] == b'\x03\x00\xb7\x00',
            'Expected a little-endian ARM64 ET_DYN executable')
    elf = subprocess.check_output(['aarch64-linux-gnu-readelf','-Wlds',binary],text=True,
                                  env=dict(os.environ,LC_ALL='C'))
    needed = sorted(re.findall(r'Shared library: \[(.*?)\]',elf))
    require('Requesting program interpreter: /system/bin/linker64]' in elf and
            'GNU_RELRO' in elf and 'GNU_STACK' in elf and not re.search(r'GNU_STACK.*RWE',elf) and
            re.search(r'\(FLAGS_1\).*\bPIE\b',elf) and
            not any(flag in elf for flag in ('(TEXTREL)', '(RUNPATH)', '(RPATH)')) and
            all(lib in needed for lib in ('libc.so','libnativewindow.so','libjnigraphics.so')) and
            all(re.fullmatch(r'lib[A-Za-z0-9_+.-]+\.so', name) for name in needed) and
            not set(needed) & {'libbootanimation.so','libbr_movie.so','libEGL.so','libGLESv2.so'} and
            all(symbol in elf for symbol in ('ANativeWindow_lock','ANativeWindow_unlockAndPost',
                                             'AImageDecoder_decodeImage')), 'Unexpected Android PIE or imports')
    return size, needed


def compare(inv, old, new, item):
    expected = old | {'entries': old['entries'] | {NAME: item}}
    exact = inv.compare(expected, new)
    delta = inv.compare(old, new, allow_add=NAME)
    require(exact['verified'] and delta['verified'] and delta['added'] == [NAME] and
            new['entries'].get(NAME) == item, 'Inventory changed beyond the new CPU player')
    sizes = {name: [entry['size'],new['entries'][name]['size']] for name,entry in old['entries'].items()
             if entry['type'] == 'directory' and entry['size'] != new['entries'][name]['size']}
    require(set(sizes) <= {'.'}, 'A directory outside the root changed size')
    return exact, delta, sizes


def json_bytes(record):
    return (json.dumps(record, indent=2) + '\n').encode()


def run(out, elf_sha=None, build_sha=None, verify=False, check_inputs=False):
    require('microsoft' in os.uname().release.lower() and os.geteuid() == 0 and
            os.readlink('/proc/self/ns/mnt') != os.readlink('/proc/1/ns/mnt'),
            'Use a private WSL mount namespace')
    if not check_inputs:
        require(out.parent == HERE and out.resolve() == out and
                (out.is_dir() if verify else not out.exists()), 'Use a fresh local image folder or --verify')
        if verify:
            require({p.name for p in out.iterdir()} == {IMAGE, 'verification.json', 'manifest.json'} and
                    all(p.is_file() and not p.is_symlink() for p in out.iterdir()), 'Unexpected output layout')
        size, needed = player(elf_sha)
        build = json.loads(checked(PLAYER.parent / 'build.json', build_sha or PLAYER_BUILD).read_bytes())
        require(build['sha256'] == elf_sha and build['bytes'] == size, 'Different player build')
    volumes, parent = control()
    inv = load_tool('inventory_erofs')
    tar = load_tool('rebuild_erofs_vndk31_tar')
    with TemporaryDirectory(dir=HERE) as temp:
        work = Path(temp)
        stage = out if verify else work/'result'
        image = stage / IMAGE
        archive = work/'private.tar'
        with readonly_erofs(volumes[0].path, work/'system') as system:
            original = reference(inv, system)
            if not check_inputs:
                for lib in needed:
                    if lib != 'libc.so':
                        checked(system / 'system/lib64' / lib, build['donor'][lib])
        with readonly_erofs(volumes[4].path, work/'control') as mount:
            before = baseline(inv, mount, parent)
            if check_inputs:
                print(json.dumps({'control':PREPARED,'private_entries':len(before['entries']),
                                  'bundle':bundle_digest(volumes),'source':original}))
                return
            item = original | {'sha256':elf_sha, 'size':size}
            if not verify:
                stage.mkdir()
                with archive.open('xb') as stream:
                    tar.write_tar(stream, before['entries'] | {NAME:item},
                                  lambda name: PLAYER if name == NAME else mount/name)
        if not verify:
            subprocess.run(['nice','-n','10','mkfs.erofs','--tar=f','--preserve-mtime','-b4096','-zlz4hc,9',
                            '-C4096','-T1230768000','-U'+UUID,'-E^xattr-name-filter',image,archive],
                           check=True, stdout=subprocess.DEVNULL, env=dict(os.environ,TMPDIR=temp))
        subprocess.run(['fsck.erofs','--extract',image], check=True, stdout=subprocess.DEVNULL,
                       env=dict(os.environ,TMPDIR=temp))
        with readonly_erofs(image, work/'new') as mount:
            actual = inv.inventory(mount)
            exact, delta, sizes = compare(inv, before, actual, item)
            checked(mount / NAME, elf_sha)
        checked(PLAYER, elf_sha)
        private = replace(volumes[4], path=out/IMAGE, size=image.stat().st_size, sha=hash_file(image))
        result = volumes[:4] + (private,)
        with image.open('rb') as stream:
            validate_stream(private, stream)
        bundled = manifest(result)
        content = json_bytes(bundled)
        proof = {
            'scope':'Diskless VM #33 only. CPU movie PIE in private-graphics. No guest or phone execution.',
            'vm_only':True,'verified':True,'image':IMAGE,'image_sha256':private.sha,'image_bytes':private.size,
            'baseline_sha256':CONTROL,'base_receipt_sha256':RECEIPT,'control_prepared_sha256':PREPARED,
            'control_manifest_sha256':MANIFEST,'control_bundle_sha256':bundle_digest(volumes),
            'stock_player_sha256':STOCK,'player_sha256':elf_sha,'player_bytes':size,
            'player_build_sha256':build_sha or PLAYER_BUILD,
            'needed':needed,'added_file':NAME,'metadata':item,'replacement':parent['replacement'],
            'unchanged_surfaceflinger_sha256':parent['unchanged_surfaceflinger_sha256'],
            'entries':actual['entries'],'comparison':exact,'comparison_to_control':delta,
            'encoded_directory_bytes':sizes,'fsck_verified':True,
            'identical_volumes':[v.name for v in volumes[:4]], 'volumes':metadata(result),
            'manifest_sha256':sha256(content).hexdigest(),'bundle_sha256':bundle_digest(result),
            'bundle_bytes':bundled['bundle_bytes']}
        for name, raw in [('manifest.json',content),('verification.json',json_bytes(proof))]:
            if verify:
                require((out/name).read_bytes() == raw, 'Receipt changed: ' + name)
            else:
                with (stage/name).open('xb') as file:
                    file.write(raw)
        require(tuple(load_manifest(stage/'manifest.json',proof['manifest_sha256'])) == result,
                'The manifest does not describe the new bundle')
        if not verify:
            stage.rename(out)
        print(json.dumps({k:proof[k] for k in ('image_sha256','image_bytes','manifest_sha256','bundle_sha256',
                                               'bundle_bytes','player_sha256','encoded_directory_bytes')} |
                         {'receipt_sha256':hash_file(out/'verification.json')}))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, default=HERE/'image-01')
    parser.add_argument('--elf-sha256')
    parser.add_argument('--build-sha256')
    parser.add_argument('--verify', action='store_true')
    parser.add_argument('--check-inputs', action='store_true')
    args = parser.parse_args()
    if args.check_inputs and (args.elf_sha256 or args.build_sha256 or args.verify):
        parser.error('--check-inputs only validates the reference files')
    if not (args.check_inputs or args.elf_sha256):
        parser.error('Supply the explicit SHA-256 of native-01/bootanimation')
    run(args.output.absolute(),args.elf_sha256,args.build_sha256,args.verify,args.check_inputs)
