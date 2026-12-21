"""Package the CPH2205 #22 CPU producer as a local private-graphics EROFS only."""
import argparse
from dataclasses import replace
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
PIPELINE = HERE.parent
ROOT = PIPELINE.parent
HELPER = PIPELINE / 'overlay/build_overlay.py'
HELPER_PIN = '4d29fa399cc88adffb5ed8b7b4ce59460ad1bea0d5d18fd1c0293b1eb7fa1744'
if HELPER.resolve() != HELPER or sha256(HELPER.read_bytes()).hexdigest() != HELPER_PIN:
    raise ValueError('Unrecognized EROFS helper')
sys.path.insert(0, str(HELPER.parent))
import build_overlay as br
from volumes import pins_header

require, checked = br.require, br.checked
CONTROL = ROOT / 'drm-cadence-01/graphics-vector-01'
MANIFEST = '3961c2a8a61fbeee75827f843deea797cd2c797be5e36a22c7277d90b32bb6f2'
VECTOR = '2d637c9367673cdc4e2aa97e4ce0e49deaee8404281d5c5e03e719cf73e977de'
PACK = ROOT / 'physical-kernel22-movie-sched-01/package/pack-summary.json'
PACK_PIN = '880a31b7020a40e57dda1c43cfdfb04980d1ad3fee599cf9ad78e7c53f6335d7'
LAUNCHER = ROOT / 'drm-cpu-observer-01/launcher-01'
PLAYER = PIPELINE / 'device-01/bootanimation'
ELF_PIN = 'b77a93d5ce4f3953a003aa7ed587d59df4d2f30f5d54a29892f80e252973e9ce'
BUILD_PIN = '8ccbb12cf13f5c668124f0f5d99796ee6825cc37221ca9c84658708be5585f46'
KERNEL_PIN = 'aa5a2c66ce9fbcc2aa5ba4af1a860c5001c9eb251bad7b8a63a4c899512dd29c'
RELEASE = '6.6.89-cph2205-lab-gebbf6177d5ae-dirty'
VERSION = '#22 SMP PREEMPT Thu Jan 1 00:00:00 UTC 1970'
KERNEL = ROOT / 'kernel-build/kernel22-display-cpu-01/Image'
UUID = '76b79025-b889-50b4-b7b1-2211817bc7e0'


def read(path, pin):
    return json.loads(checked(path, pin).read_bytes())


def producer():
    build = read(PLAYER.parent/'build.json', BUILD_PIN)
    with patch.object(br, 'PLAYER', PLAYER):
        size, needed = br.player(ELF_PIN)
    require(build['sha256'] == ELF_PIN and build['bytes'] == size == 26968 and
            build['guard_kernel'] == KERNEL_PIN and build['output'] == br.NAME and
            build['release'] == RELEASE and build['version'] == VERSION and
            needed == sorted(build['dependencies']), 'Wrong physical CPU producer')
    for name,pin in build['sources'].items():
        checked(PIPELINE/name, pin)
    checked(PLAYER.parent/'surface.cpp', build['adapter_sha256'])
    kernel = checked(KERNEL, KERNEL_PIN).read_bytes()
    binary = PLAYER.read_bytes()
    desc = subprocess.check_output(['aarch64-linux-gnu-readelf', '-Wd', '--dyn-syms', PLAYER],
                                   env=dict(os.environ,LC_ALL='C'))
    require(all((s+'\0').encode() in binary and (s+'\0').encode() in kernel for s in (RELEASE, VERSION)) and
            b'bloodrose_virt' not in binary and b'uname@LIBC' in desc and b'BIND_NOW' in desc and
            b'BRPLAYER/1 stage=start' in binary, 'Kernel version guard or dynamic linking changed')
    vm = read(br.RAM/'candidate-33-cpu-player/run.json', build['vm_run_sha256'])
    require(vm['passed'] and vm['rgb_verification']['correlated_exact_count'] >= 10 and
            vm['rgb_verification']['cpu_producer']['elf_sha256'] == build['vm_pie_sha256'] != ELF_PIN,
            'Unexpected CPU producer reference')
    return build, needed


def control():
    require(Path(br.__file__).resolve() == HELPER, 'Unexpected overlay implementation')
    pack = read(PACK, PACK_PIN)
    vector = read(CONTROL/'verification.json', VECTOR)
    launch = read(LAUNCHER/'compile.json', pack['compile_receipt_sha256'])
    volumes = tuple(br.load_manifest(checked(CONTROL/'manifest.json',MANIFEST), MANIFEST))
    parent = read(br.PRIVATE/'verification.json', br.RECEIPT)
    require(pack['arm'] == 'movie-sched' and pack['kernel_sha256'] == KERNEL_PIN and
            pack['manifest'] == str((CONTROL/'manifest.json').relative_to(ROOT)) and
            pack['volume_manifest_sha256'] == vector['manifest_sha256'] == MANIFEST and
            vector['fsck_verified'] and vector['comparison']['verified'] and
            tuple(v.name for v in volumes) == ('system','system-ext','bootmedia','graphics','private-graphics') and
            volumes[3].sha == vector['graphics_sha256'] and volumes[3].size == vector['graphics_bytes'] and
            volumes[3].path.parent == CONTROL and vector['bundle_sha256'] == br.bundle_digest(volumes) and
            volumes[4].path == br.PRIVATE/br.IMAGE and volumes[4].witness == 'surfaceflinger' and
            volumes[4].sha == parent['image_sha256'] == br.CONTROL and volumes[4].size == parent['image_bytes'] and
            parent['verified'] and parent['comparison']['verified'], 'Different #22 movie-sched control')
    expected = pins_header(volumes).encode('ascii')
    header = LAUNCHER/'source/volume_pins.h'
    require(launch['manifest_sha256'] == MANIFEST and launch['display_report']['kernel_build'] == 22 and
            launch['provisional_bundle_sha256'] == vector['bundle_sha256'] and
            launch['provisional_bundle_bytes'] == sum(v.size for v in volumes) and
            checked(header,launch['pinned_source_sha256']['volume_pins.h']).read_bytes() == expected,
            'Different physical volume pins')
    for v in volumes:
        require(v.path == v.path.resolve() and v.path.is_file(), 'Expected a regular EROFS volume')
        with v.path.open('rb') as source:
            br.validate_stream(v,source)
    return volumes, parent, pack, vector


def make_image(stage, temp, original, mount, item):
    stage.mkdir()
    tar = br.load_tool('rebuild_erofs_vndk31_tar')
    archive = temp / 'private.tar'
    with archive.open('xb') as out:
        tar.write_tar(out, original['entries'] | {br.NAME:item},
                      lambda name: PLAYER if name == br.NAME else mount/name)
    subprocess.run(['nice','-n','10','mkfs.erofs','--tar=f','--preserve-mtime','-b4096','-zlz4hc,9',
                    '-C4096','-T1230768000','-U'+UUID,'-E^xattr-name-filter',stage/br.IMAGE,archive],
                   check=True,stdout=subprocess.DEVNULL,env=dict(os.environ,TMPDIR=str(temp)))


def run(out, verify=False):
    require('microsoft' in os.uname().release.lower() and os.geteuid() == 0 and
            os.readlink('/proc/self/ns/mnt') != os.readlink('/proc/1/ns/mnt'), 'Use private WSL mounts')
    require(out.parent == HERE and out.resolve() == out and not out.is_symlink() and
            (out.is_dir() if verify else not out.exists()), 'Expect a fresh isolated output or --verify')
    if verify:
        require({p.name for p in out.iterdir()} == {'manifest.json','verification.json',br.IMAGE} and
                all(p.is_file() and not p.is_symlink() for p in out.iterdir()), 'Unexpected output layout')
    build, needed = producer()
    volumes,parent,pack,vector = control()
    inv = br.load_tool('inventory_erofs')
    with TemporaryDirectory(dir=HERE) as temp:
        work = Path(temp)
        stage = out if verify else work/'result'
        image = stage/br.IMAGE
        with br.readonly_erofs(volumes[0].path,work/'system') as system:
            stock = br.reference(inv,system)
            for lib in needed:
                if lib != 'libc.so':
                    checked(system/'system/lib64'/lib,build['donor'][lib])
        item = stock | {'sha256':ELF_PIN,'size':build['bytes']}
        with br.readonly_erofs(volumes[4].path,work/'control') as mount:
            before = br.baseline(inv,mount,parent)
            if not verify:
                make_image(stage,work,before,mount,item)
        subprocess.run(['fsck.erofs','--extract',image],check=True,stdout=subprocess.DEVNULL,
                       env=dict(os.environ,TMPDIR=temp))
        with br.readonly_erofs(image,work/'new') as mount:
            actual = inv.inventory(mount)
            exact,delta,sizes = br.compare(inv,before,actual,item)
            checked(mount/br.NAME,ELF_PIN)
        checked(PLAYER,ELF_PIN)
        new = replace(volumes[4],path=out/br.IMAGE,size=image.stat().st_size,sha=br.hash_file(image))
        with image.open('rb') as stream:
            br.validate_stream(new,stream)
        result = volumes[:4] + (new,)
        bundled = br.manifest(result)
        original = read(CONTROL/'manifest.json',MANIFEST)
        require(bundled['volumes'][:4] == original['volumes'][:4] and new.sha != volumes[4].sha,
                'Unexpected nonprivate volume change')
        content = br.json_bytes(bundled)
        proof = dict(scope='CPH2205 #22 movie-player offline EROFS only. No recovery built or device accessed.',
                     arm='movie-player',model='CPH2205',kernel_build=22,kernel_sha256=KERNEL_PIN,
                     kernel_version=VERSION,kernel_release=RELEASE,physical_execution=False,vm_only=False,
                     control_arm=pack['arm'],control_pack_sha256=PACK_PIN,control_policy_sha256=pack['policy_sha256'],
                     control_manifest_sha256=MANIFEST,control_bundle_sha256=br.bundle_digest(volumes),
                     control_graphics_receipt_sha256=VECTOR,composer_sha256=vector['composer_sha256'],
                     helper_sha256=HELPER_PIN,baseline_sha256=br.CONTROL,base_receipt_sha256=br.RECEIPT,
                     verified=True,fsck_verified=True,image=br.IMAGE,image_sha256=new.sha,image_bytes=new.size,
                     stock_player_sha256=br.STOCK,player_sha256=ELF_PIN,player_bytes=build['bytes'],
                     player_build_sha256=BUILD_PIN,needed=needed,added_file=br.NAME,metadata=item,
                     unchanged_surfaceflinger_sha256=parent['unchanged_surfaceflinger_sha256'],
                     replacement=parent['replacement'],entries=actual['entries'],comparison=exact,
                     comparison_to_control=delta,encoded_directory_bytes=sizes,
                     identical_volumes=[v.name for v in volumes[:4]],volumes=br.metadata(result),
                     manifest_sha256=sha256(content).hexdigest(),bundle_sha256=bundled['bundle_sha256'],
                     bundle_bytes=bundled['bundle_bytes'])
        for name,raw in [('manifest.json',content),('verification.json',br.json_bytes(proof))]:
            if verify:
                require((out/name).read_bytes() == raw, 'Wrong receipt '+name)
            else:
                with (stage/name).open('xb') as stream:
                    stream.write(raw)
        require(tuple(br.load_manifest(stage/'manifest.json',proof['manifest_sha256'])) == result,
                'Mismatched output bundle')
        if not verify:
            stage.rename(out)
        print(json.dumps({k:proof[k] for k in ('image_sha256','image_bytes','manifest_sha256','bundle_sha256',
                                               'bundle_bytes','player_sha256','encoded_directory_bytes')} |
                         {'receipt_sha256':br.hash_file(out/'verification.json')}))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',type=Path,default=HERE/'image-01')
    parser.add_argument('--verify',action='store_true')
    options = parser.parse_args()
    run(options.output.absolute(), options.verify)
