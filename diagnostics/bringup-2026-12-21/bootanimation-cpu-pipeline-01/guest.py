"""Diskless CPU producer experiment. Build or run a new guest, never an Android partition."""
from argparse import ArgumentParser
from contextlib import ExitStack, redirect_stdout
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
import io
import json
import os
import subprocess
import sys

HERE=Path(__file__).resolve().parent
ROOT=HERE.parent
RAM=ROOT/'recovery-volume-bundle-01/handoff/ram14'
sys.path[:0]=[str(RAM),str(ROOT/'android-cpu-groups-01'),str(HERE/'guest-check')]
from profiles import require, decode, encode, INIT, sha
import prepare_candidate as base
import build_ram_archive as archive
import verify_offline as offline

PREVIOUS=RAM/'candidate-31-present-cost'
CONTROL='581c051e2811628ff2c28358fe1930daff3582cc0c49b39be10b5fb66113270d'
OVERLAY=HERE/'overlay/image-01'
PIN='6f714353cbe24403a1c93738fc200778298580af502242a70846b43b616a4d0d'
PIE=HERE/'native-01/bootanimation'
NATIVE='cc15891a4c90dcb0711f6718ab5dea63e60d445ca9a552445e67d77b4f8b1098'
RUNNER='494c4543826e187a0d11191807854591410d9a57a16d9baa50590af01f93d309'
HEADER='handoff/bootstrap_assets.generated.h'
LAYOUT='handoff/layout.h'
PRIVATE='private-graphics'
original_private=base.with_callback_writer

def pinned(path, expected):
    raw=path.read_bytes()
    require(sha(raw)==expected, 'Changed '+str(path))
    return raw

def inputs():
    previous=json.loads(pinned(PREVIOUS/'prepared.json',CONTROL))
    proof=json.loads(pinned(OVERLAY/'verification.json',PIN))
    image=OVERLAY/proof['image']
    require(proof['control_prepared_sha256']==CONTROL and proof['verified'] and proof['fsck_verified']
        and proof['comparison']['verified'] and proof['comparison_to_control']['verified']
        and proof['comparison_to_control']['added']==['bootanimation']
        and proof['player_sha256']==base.digest(PIE)==NATIVE and proof['vm_only'] and
        base.digest(PIE.parent/'build.json')==proof['player_build_sha256'] and
        proof['baseline_sha256']==previous['volumes'][PRIVATE]['sha256'] and
        proof['image_sha256']==base.digest(image) and image.stat().st_size==proof['image_bytes']
        and proof['replacement']['sha256']==base.CALLBACK_WRITER
        and proof['manifest_sha256']==base.digest(OVERLAY/'manifest.json'),'Private overlay changed')
    return previous,proof,image

def private(volumes):
    old=original_private(volumes)
    previous,proof,image=inputs()
    require(previous['bundle_sha256']==base.bundle_digest(old),'Use only with the #31 guest')
    result=tuple(replace(v,path=image,sha=proof['image_sha256'],size=proof['image_bytes'])
                 if v.name==PRIVATE else v for v in old)
    require(base.bundle_digest(result)==proof['bundle_sha256'] and
            {v.name:dict(sha256=v.sha,bytes=v.size) for v in result}==proof['volumes'],'Unexpected new bundle')
    return result

def changes(previous):
    src=PREVIOUS/'source'
    layout=pinned(src/LAYOUT,previous['sources_sha256'][LAYOUT])
    binding=b'    {4, "surfaceflinger", "system/bin/surfaceflinger", 1, 1},\n'
    require(layout.count(binding)==1 and b'system/bin/bootanimation' not in layout,'Unexpected layout')
    layout=layout.replace(binding,binding+b'    {4, "bootanimation", "system/bin/bootanimation", 1, 1},\n')
    raw=pinned(src/HEADER,'96fefeee303437701777c589431c605bdc6819728d763b4aea18be35700adf40')
    assets=decode(raw)
    require(encode(assets)==raw and assets[INIT].count(b'BootAnimation:V')==2,'Changed log filters')
    assets[INIT]=assets[INIT].replace(b'BootAnimation:V',b'BootAnimation:V BloodRoseCPU:V')
    return layout,encode(assets),{k:dict(sha256=sha(v),bytes=len(v)) for k,v in assets.items()}

def prepare(dest):
    old,proof,image=inputs()
    layout,header,inventory=changes(old)
    def generate(path,*flags):
        require(not any(flags),'Unexpected framework flags')
        with path.open('xb') as fp:
            fp.write(header)
        return inventory
    # Extend a separately verified copy of the same source inventory, in
    # memory and a temporary directory only. All other source pins still apply.
    ref=json.loads(pinned(base.CADENCE_CONTROL/'prepared.json',base.CADENCE_CONTROL_SHA))
    require(old['sources_sha256']==ref['sources_sha256'],'Old source tree changed')
    ref['sources_sha256'][LAYOUT]=sha(layout)
    with TemporaryDirectory(prefix='br-cpu-layout-') as d,ExitStack() as ctx:
        tmp=Path(d)
        (tmp/'source/handoff').mkdir(parents=True)
        (tmp/'source'/LAYOUT).write_bytes(layout)
        name='handoff/bootstrap.h'
        (tmp/'source'/name).write_bytes(pinned(PREVIOUS/'source'/name,old['sources_sha256'][name]))
        (tmp/'prepared.json').write_text(json.dumps(ref))
        ctx.enter_context(patch.object(base,'CADENCE_CONTROL',tmp))
        ctx.enter_context(patch.object(base,'CADENCE_CONTROL_SHA',base.digest(tmp/'prepared.json')))
        ctx.enter_context(patch.object(base,'generate_assets',generate))
        base.prepare(dest,backing_rootfs=True,memory_mib=9216,profile=old['profile'],
                     overlay=base.CADENCE_PRESENT_RECEIPT,overlay_sha=old['graphics_overlay']['sha256'],
                     composer_sha=old['graphics_overlay']['composer_sha256'],callback_writer=True)
    verify(dest)
    for stage in (archive,offline):
        with patch.object(sys,'argv',['guest','--candidate',str(dest)]), redirect_stdout(io.StringIO()):
            stage.main()
    proof=seal(dest)
    with (dest/'cpu-guest-check.json').open('x') as file:
        json.dump(proof,file,indent=2)
        file.write('\n')
    print(json.dumps(proof))

def verify(dest):
    old,proof,_=inputs()
    layout,header,inventory=changes(old)
    fresh=json.loads((dest/'prepared.json').read_bytes())
    expected=dict(old,sources_sha256={**old['sources_sha256'],LAYOUT:sha(layout)},assets=inventory,
                  bundle_bytes=proof['bundle_bytes'],bundle_sha256=proof['bundle_sha256'],
                  volumes=proof['volumes'],elf_sha256=base.digest(dest/'runtime-init'),
                  elf_bytes=(dest/'runtime-init').stat().st_size)
    require(fresh==expected and (dest/'source'/HEADER).read_bytes()==header and
            (dest/'source'/LAYOUT).read_bytes()==layout and
            (dest/'runtime-panel.dtb').read_bytes()==(PREVIOUS/'runtime-panel.dtb').read_bytes(),
            'Unrelated guest changes')
    base.candidate_volumes(fresh)
    return fresh

def seal(dest):
    fresh=verify(dest)
    unpack=json.loads((dest/'archive.json').read_bytes())
    check=json.loads((dest/'offline.json').read_bytes())
    require(check['immutable_image_count']==5 and check['qemu_started'] is False
        and check['initrd_sha256']==unpack['initrd_sha256'] and
        unpack['policy_sha256']==json.loads((PREVIOUS/'archive.json').read_bytes())['policy_sha256']
        and unpack['runtime_elf_sha256']==fresh['elf_sha256'],'Invalid CPU guest')
    return dict(vm_only=True,physical_recovery_packaged=False,source=CONTROL,receipt_sha256=PIN,
                bootanimation_sha256=NATIVE,changed_volume=PRIVATE,policy_sha256=unpack['policy_sha256'],
                prepared_sha256=base.digest(dest/'prepared.json'),offline_sha256=base.digest(dest/'offline.json'),
                initrd_sha256=unpack['initrd_sha256'],bundle_sha256=fresh['bundle_sha256'])

def start(dest, expected):
    require(expected and base.digest(dest/'cpu-guest-check.json')==expected and
            json.loads((dest/'cpu-guest-check.json').read_bytes())==seal(dest),'Check CPU guest seal')
    require(not any((dest/k).exists() for k in ('run.json','live-paths.json','guest-console.log')),
            'One launch per directory')
    ps=subprocess.run(['ps','--no-headers','-C','qemu-system-aarch64','-o','pid'],capture_output=True)
    require(ps.returncode==1 and not ps.stdout and not ps.stderr,'QEMU slot occupied')
    import verify_cpu
    verify_cpu.bind_producer(PIE,NATIVE)
    # Use a local copy to keep the ordinary Motorola PID tests untouched.
    text=pinned(RAM/'run_candidate.py',RUNNER).decode()
    old="nested_runtime(transcript)['passed']"
    require(text.count(old)==1 and text.count('start + 825:')==1,'Unexpected guest observer')
    text=text.replace(old,'capture_ready(transcript, exact)').replace('start + 825:','start + 480:')
    with (dest/'cpu_runner.py').open('x') as f:
        f.write(text)
    import importlib.util
    spec=importlib.util.spec_from_file_location('cpu_runner',dest/'cpu_runner.py')
    runner=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(runner)
    runner.capture_ready=verify_cpu.capture_ready
    runner.verify_rgb=verify_cpu.verify_rgb
    runner.run(dest)

if __name__=='__main__':
    cli=ArgumentParser()
    cli.add_argument('--candidate',type=Path,required=True)
    cli.add_argument('--run-with-check-sha256')
    args=cli.parse_args()
    dest=args.candidate.resolve()
    require(dest.parent==RAM and dest.name.startswith('candidate-33-cpu-player') and
            'microsoft' in os.uname().release.lower(),'VM-only diagnostic')
    with patch.object(base,'with_callback_writer',private):
        if args.run_with_check_sha256: start(dest,args.run_with_check_sha256)
        else: prepare(dest)
