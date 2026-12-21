"""Local read-only ELF and policy evidence for Motorola's existing frame logger."""
from argparse import ArgumentParser
from contextlib import ExitStack
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import subprocess
import sys

from prepare_timing import HERE, CONTROL, checkpoint, verify, require
ROOT = HERE.parent
sys.path[:0] = [str(ROOT/d) for d in ('drm-cadence-01','system-apexd-erofs-01','motorola-bootanimation-media-01',
                                     'bootanimation-audio-vm-01')]
from check_access import query, OLD, OLD_SHA
from build_system_apexd import erofs_mount
from verify_scanout import IMAGE, movie_archive, ZIP_SHA256
from verify_audio import asset

LIB = 'b406031576b8be9ee5fab5c7bb7b3c44b5a9f23bcab012bb614bc0eb4f57b9d9'
PLAYER = '2385c15c0d5dce6fc6ac68e66a5d4fd8bc3d184da83297c04a67b46a8583320b'
PROP = 'persist.sys.animation.log'
FORMAT = 'frameDuration=%ldms,this frame costs time=%ldms,delay=%ldms'


def code_checks(path):
    data = path.read_bytes()
    require(sha256(data).hexdigest() == LIB, 'Unknown libbootanimation')
    strings = {0xa5ad: PROP, 0xa855: 'false', 0xa995: FORMAT, 0xa9fb:'%d %d %d %d'}
    for pos, name in strings.items():
        require(data[pos:].startswith(name.encode()+b'\0'), 'Unexpected string at '+hex(pos))
    raw = subprocess.check_output(['aarch64-linux-gnu-objdump', '-dC', '--no-show-raw-insn', path], text=True)
    rows = {int(hexaddr,16):' '.join(text.split()) for hexaddr,text in
            re.findall(r'^\s*([0-9a-f]+):\s+(.+)$',raw,re.M)}
    # Match only the pinned player's relevant callsites, never patch or execute it.
    checks = {
        'property': {0x102ac:'adrp x0, a000',0x102b0:'add x0, x0, #0x5ad',
                     0x102b8:'add x2, x2, #0x855',0x102d0:'property_get@plt',
                     0x102d8:'mov w10, #0x7274',0x102e0:'movk w10, #0x6575',
                     0x10324:'strb w8, [x20, #1776]',0x10728:'property_get@plt'},
        'header': {0x15924:'add x4, sp, #0xa4',0x15934:'sscanf@plt',0x15948:'ldr w10, [sp, #164]',
                   0x15954:'str w10, [x19]',0x16b0c:'ldr w22, [x1]',0x16b88:'#0xca00',
                   0x16b94:'movk w8, #0x3b9a, lsl #16',0x16ba0:'sdiv w8, w8, w22',
                   0x16bcc:'sxtw x11, w8',0x16bec:'str x11, [sp, #216]'},
        'preload': {0x161fc:'createEntryFileMap',0x16280:'SortedVectorImpl::add'},
        'iteration': {0x16ccc:'stur wzr, [x29, #-240]',0x16d30:'ldur w8, [x29, #-240]',
                      0x16d34:'add w8, w8, #0x1',0x16d38:'stur w8, [x29, #-240]',
                      0x16f30:'add x23, x23, #0x1',0x17008:'systemTime@plt',
                      0x17010:'stur x0, [x29, #-224]',0x17018:'ldur w8, [x29, #-240]',
                      0x1701c:'cbz w8, 17030',0x17028:'glBindTexture@plt',0x1702c:'b 17068',
                      0x17038:'glGenTextures@plt',0x17044:'glBindTexture@plt',
                      0x17064:'BootAnimation::initTexture(android::FileMap*'},
        'first_pass': {0x114bc:'bl 11370',0x113a0:'AImageDecoder_createFromBuffer',
                       0x11424:'AImageDecoder_decodeImage',0x11430:'AImageDecoder_delete',
                       0x114c8:'FileMap::~FileMap',0x1159c:'glTexImage2D',0x1163c:'glTexImage2D',
                       0x11680:'glTexImage2D',0x116a8:'glTexSubImage2D'},
        'timing': {0x1726c:'glDrawArrays',0x17390:'ldr x20, [sp, #216]',0x173a8:'eglSwapBuffers',
                   0x173b0:'systemTime@plt',0x173b8:'ldrb w9, [x8, #1776]',
                   0x173bc:'ldur x8, [x29, #-224]',0x173c8:'sub x8, x0, x8',0x173cc:'sub x20, x20, x8',
                   0x173d0:'b.ne 17400',0x173ec:'add x2, x2, #0x995',0x173f0:'sdiv x4, x8, x9',
                   0x173f8:'sdiv x5, x20, x9',0x173fc:'__android_log_print',
                   0x17400:'cmp x20, #0x1',0x17404:'b.lt 1743c',0x1740c:'add x8, x20, x25',
                   0x17424:'mov w0, #0x1',0x17428:'mov w1, #0x1',0x17430:'clock_nanosleep',
                   0x17470:'cbz w0, 16f30'},
    }
    for group, details in checks.items():
        for pc, text in details.items():
            require(text in rows[pc], f'Unexpected {group} at {hex(pc)}')
    preload = [l for pc,l in rows.items() if 0x16000 <= pc < 0x164a0]
    require(not any(re.search('AImageDecoder|glTex|initTexture',l) for l in preload), 'Unexpected preload call')
    return {group:[hex(i) for i in details] for group,details in checks.items()}


def audit():
    require(os.readlink('/proc/self/ns/mnt') != os.readlink('/proc/1/ns/mnt'),
            'Use unshare --mount --propagation private')
    ref = checkpoint()
    manifest = json.loads((ROOT/'drm-cadence-01/graphics-cost-01/manifest.json').read_bytes())
    paths = {v['name']:ROOT/v['path'] for v in manifest['volumes']}
    physical = (ROOT/'physical-kernel21-movie-vector-01/capture/run.json').read_bytes()
    receipt = sha256(physical).hexdigest()
    require(receipt == 'b7e2dfa20f8cbd3886391e14b6ae5203cebdbb3d8fb944096ab858a0a065345b',
            'Unexpected archived physical run')
    run = json.loads(physical)
    require(run['kernel_build'] == 21 and run['movie_measurable'] and run['staged'] and
            paths['bootmedia'] == IMAGE, 'Unexpected physical #21 evidence')
    shared = {k:run['volume_sha256'][k] for k in ('system','system-ext','bootmedia')}
    require(all(v == ref['volumes'][k]['sha256'] for k,v in shared.items()), 'Different donors')
    with IMAGE.open('rb') as f:
        from hashlib import file_digest
        require(file_digest(f,'sha256').hexdigest() == shared['bootmedia'], 'Bootmedia changed')
    with ExitStack() as stack:
        mounted = {}
        for k in ('system','system-ext','graphics'):
            with paths[k].open('rb') as f:
                require(file_digest(f,'sha256').hexdigest() == ref['volumes'][k]['sha256'], k)
            mounted[k] = stack.enter_context(erofs_mount(paths[k]))
        system = mounted['system']/'system'
        require(sha256((system/'bin/bootanimation').read_bytes()).hexdigest() == PLAYER, 'Changed player')
        checks = code_checks(system/'lib64/libbootanimation.so')
        rc = (system/'etc/init/bootanim.rc').read_text()
        require('service bootanim /system/bin/bootanimation' in rc and 'task_profiles MaxPerformance' in rc, 'RC changed')
        context = []
        for volume in (system,mounted['system-ext'],mounted['graphics']):
            for path in (volume/'etc/selinux').glob('*property_contexts'):
                for line in path.read_text().splitlines():
                    if line.strip() and PROP.startswith(line.split()[0]):
                        context.append(line.split()[:2])
        generated = [name for name in ref['assets'] if name.endswith('property_contexts')]
        require(generated == ['vendor/etc/selinux/vendor_property_contexts'], 'Unexpected generated contexts')
        for name in generated:
            raw = asset(CONTROL,name)
            require(sha256(raw).hexdigest() == ref['assets'][name]['sha256'], 'Generated asset changed')
            for line in raw.decode().splitlines():
                if line.strip() and PROP.startswith(line.split()[0]):
                    context.append(line.split()[:2])
        require(context == [['persist.sys.', 'u:object_r:system_prop:s0']], 'Unexpected prop labels')
    require(sha256(OLD.read_bytes()).hexdigest() == OLD_SHA, 'Changed VM policy')
    access = query(OLD, [('init','object_r:system_prop','property_service','set'),
                         ('bootanim','object_r:system_prop','file','read open getattr map')])
    require(all(access.values()), 'Incompatible property permissions')
    with movie_archive() as movie:
        desc = movie.read('desc.txt').decode('ascii').splitlines()
        require(desc == ['720 1612 30','p 1 0 part0','p 0 0 part1'], 'Changed movie descriptor')
        counts = [sum(n.startswith(part+'/') and n.endswith('.png') for n in movie.namelist())
                  for part in ('part0','part1')]
        require(counts == [61,41], 'Changed frame count')
    fps = int(desc[0].split()[2])
    return {'scope':'Static inspection of VM #26 files and archived #21 receipts. No device or guest execution.',
            'physical_21_receipt_sha256':receipt,'shared_donor_volumes':shared,
            'generated_context_files':generated,
            'player_sha256':PLAYER, 'library_sha256':LIB, 'verified_offsets':checks,
            'descriptor':desc,'zip_sha256':ZIP_SHA256,'pictures_per_part':counts,
            'budget_ns':10**9//fps,'property':PROP,'default':'false','diagnostic':'true',
            'policy_sha256':OLD_SHA,'contexts':context,'access':access,'log_format':FORMAT,
            'prepared_example':verify(HERE/'local-launcher-01')}


if __name__ == '__main__':
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args()
    report=audit()
    with args.output.open('x') as f:
        json.dump(report,f,indent=2)
        f.write('\n')
    print(report['property'],report['budget_ns'],report['pictures_per_part'],report['access'])
