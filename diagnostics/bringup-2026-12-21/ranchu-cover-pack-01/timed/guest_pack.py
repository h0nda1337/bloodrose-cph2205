"""Change the timed HWC alone relative to the sealed #36 CPU guest. WSL VM only."""
import argparse
from contextlib import ExitStack,redirect_stdout
from copy import deepcopy
import importlib.util
import io
import json
import os
from pathlib import Path
import subprocess
import sys
from unittest.mock import patch

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent.parent/'bootanimation-cpu-pipeline-01/fast-verify'))
import guest_fast as fast
from guest_fast import g, base, require, pinned
import verify_cpu

OLD=fast.NEW
OLD_PIN='087f3a3880c1f1a612abb6507734f2900261bca08b4fa406ffa6039356b76270'
NEW=g.RAM/'candidate-37-cpu-pack'
GRAPHICS=HERE/'overlay/image-01/verification.json'
COMPOSER='e5928e4be2970bee0946bc8d488dd5ec182d1f359d049c615dd9a63ab7fc600a'
CHECK='cpu-guest-check.json'

def base_inputs():
    old=json.loads(pinned(OLD/CHECK,OLD_PIN))
    control,info=fast.reference()
    with ExitStack() as ctx:
        for k,v in dict(OVERLAY=fast.OVERLAY,PIN=fast.PROOF,PIE=fast.PIE,NATIVE=fast.FAST_ELF).items():
            ctx.enter_context(patch.object(g,k,v))
        ctx.enter_context(patch.object(base,'with_callback_writer',g.private))
        fast.paired(control,info)
        data=json.loads(pinned(OLD/'prepared.json',old['prepared_sha256']))
        volumes=base.candidate_volumes(data)
    return old,data,volumes

def select(data,volumes,pin):
    runtime=json.loads(pinned(GRAPHICS,pin))
    tests={'inspection-01.json':'9b0c580581c589d2608f646f811fbd0165fc517e7eb7a07400f6cd3c3f37c675',
           'arm-user-01.json':'4546fa7b4297d7cf2dad83549513acd6f5858f48a17d4c52ae96871dc5b57aa9',
           'host-01.json':'1136b821fd473dc625fb2fb1697b9f3ece4562dc394912f5436e238e5a6488bd',
           'artifacts-01/build.json':'dacf9aa083c0463a9e5635ac848581c21e149a7c47b2a03b47a45630914d9358',
           'artifacts-01/android.hardware.graphics.composer3-service.ranchu':COMPOSER}
    for name,digest in tests.items():
        pinned(HERE/name,digest)
    prior=data['graphics_overlay']
    diff=runtime['comparison']
    require(runtime['baseline_graphics_sha256']==prior['sha256'] and
            runtime['baseline_composer_sha256']==prior['composer_sha256'] and
            runtime['composer_sha256']==COMPOSER and runtime['fsck_verified'] and diff['verified']
            and all(not diff[k] for k in ['mismatches','added','removed']),'Overlay must differ only in the composer')
    manifest=json.loads(pinned(GRAPHICS.parent/'manifest.json',runtime['manifest_sha256']))
    require(len(manifest['volumes'])==len(volumes)==5 and
            all(row['name']==v.name and row['witness']==v.witness and
                (row['sha256'],row['bytes'])==((runtime['graphics_sha256'],runtime['graphics_bytes'])
                if v.name=='graphics' else (v.sha,v.size)) for row,v in zip(manifest['volumes'],volumes)),
            'Unexpected volume change')
    return runtime,manifest

def bindings(ctx,old,volumes,record,manifest,pin):
    private,=[v for v in volumes if v.name=='private-graphics']
    def bind(selected):
        original=g.original_private(selected)
        result=tuple(private if v.name=='private-graphics' else v for v in original)
        require(base.bundle_digest(result)==manifest['bundle_sha256'] and
                sum(v.size for v in result)==manifest['bundle_bytes'],'Unexpected bundle')
        return result
    def emit(path,*flags):
        require(path==NEW/'source'/g.HEADER and not any(flags),'Wrong guest flags')
        with path.open('xb') as f:
            f.write((OLD/'source'/g.HEADER).read_bytes())
        return deepcopy(old['assets'])
    ctx.enter_context(patch.dict(base.CADENCE_PROFILES,{GRAPHICS:(record['graphics_sha256'],COMPOSER,pin)}))
    for attr,val in dict(CADENCE_CONTROL=OLD,CADENCE_CONTROL_SHA=base.digest(OLD/'prepared.json'),
                         with_callback_writer=bind,generate_assets=emit).items():
        ctx.enter_context(patch.object(base,attr,val))

def check(old,record,manifest,pin):
    desired=deepcopy(old)
    desired.update(elf_sha256=base.digest(NEW/'runtime-init'),elf_bytes=(NEW/'runtime-init').stat().st_size,
                   bundle_bytes=manifest['bundle_bytes'],bundle_sha256=manifest['bundle_sha256'],
                   graphics_overlay=dict(sha256=record['graphics_sha256'],composer_sha256=COMPOSER,
                                         receipt=str(GRAPHICS),receipt_sha256=pin))
    desired['volumes']['graphics']=dict(sha256=record['graphics_sha256'],bytes=record['graphics_bytes'])
    require(json.loads((NEW/'prepared.json').read_bytes())==desired and
            not desired['physical_recovery_packaged'],'Unexpected differences from #36')
    for name in [g.HEADER,*old['sources_sha256']]:
        require((OLD/'source'/name).read_bytes()==(NEW/'source'/name).read_bytes(),'Unexpected source '+name)
    require((OLD/'runtime-panel.dtb').read_bytes()==(NEW/'runtime-panel.dtb').read_bytes(),'DT changed')
    base.candidate_volumes(desired)
    return desired

def launch():
    result=subprocess.run(['ps','--no-headers','-C','qemu-system-aarch64','-o','pid'],capture_output=True)
    require(result.returncode==1 and not result.stdout and not result.stderr,'QEMU slot unavailable')
    verify_cpu.bind_producer(fast.PIE,fast.FAST_ELF)
    raw=pinned(g.RAM/'run_candidate.py',g.RUNNER).decode()
    term="nested_runtime(transcript)['passed']"
    require(raw.count(term)==raw.count('start + 825:')==1,'Unexpected monitor')
    script=raw.replace(term,'capture_ready(transcript, exact)').replace('start + 825:','start + 480:')
    path=NEW/'cpu_runner.py'
    with path.open('x') as f:
        f.write(script)
    spec=importlib.util.spec_from_file_location('cpu_runner',path)
    monitor=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(monitor)
    monitor.capture_ready=verify_cpu.capture_ready
    monitor.verify_rgb=verify_cpu.verify_rgb
    monitor.run(NEW)

def main():
    cli=argparse.ArgumentParser(description=__doc__,allow_abbrev=False)
    cli.add_argument('action',choices=['prepare','verify','run'])
    cli.add_argument('--overlay-pin',required=True)
    cli.add_argument('--seal')
    args=cli.parse_args()
    fresh=args.action=='prepare'
    require('microsoft' in os.uname().release.lower() and os.geteuid()==0 and
            os.readlink('/proc/self/ns/mnt')!=os.readlink('/proc/1/ns/mnt') and
            NEW.resolve()==NEW and NEW.exists()!=fresh and
            not any((NEW/name).exists() for name in ['run.json','live-paths.json','guest-console.log','cpu_runner.py']),
            'An unlaunched VM 37 and isolated WSL namespace are required')
    baseline,old,volumes=base_inputs()
    record,manifest=select(old,volumes,args.overlay_pin)
    with ExitStack() as ctx:
        bindings(ctx,old,volumes,record,manifest,args.overlay_pin)
        if fresh:
            with redirect_stdout(io.StringIO()):
                base.prepare(NEW,backing_rootfs=True,memory_mib=9216,profile=old['profile'],overlay=GRAPHICS,
                             overlay_sha=record['graphics_sha256'],composer_sha=COMPOSER,callback_writer=True)
        expected=check(old,record,manifest,args.overlay_pin)
        if fresh:
            for module in (g.archive,g.offline):
                with patch.object(sys,'argv',['guest','--candidate',str(NEW)]),redirect_stdout(io.StringIO()):
                    module.main()
        archive=json.loads((NEW/'archive.json').read_bytes())
        offline=json.loads((NEW/'offline.json').read_bytes())
        require(offline['immutable_image_count']==5 and offline['qemu_started'] is False and
                offline['initrd_sha256']==archive['initrd_sha256'] and
                archive['bundle_sha256']==expected['bundle_sha256'] and
                archive['policy_sha256']==baseline['policy_sha256'] and archive['runtime_elf_sha256']==expected['elf_sha256'],
                'Guest not sealed')
        proof=dict(vm_only=True,physical_recovery_packaged=False,source=baseline['prepared_sha256'],
                   receipt_sha256=args.overlay_pin,bootanimation_sha256=fast.FAST_ELF,changed_volume='graphics',
                   composer_sha256=COMPOSER,policy_sha256=archive['policy_sha256'],bundle_sha256=archive['bundle_sha256'],
                   prepared_sha256=base.digest(NEW/'prepared.json'),offline_sha256=base.digest(NEW/'offline.json'),
                   initrd_sha256=archive['initrd_sha256'])
        if fresh:
            with (NEW/CHECK).open('x') as f:
                json.dump(proof,f,indent=2)
                f.write('\n')
        require(proof==json.loads((NEW/CHECK).read_bytes()),'Changed VM 37 proof')
        pin=base.digest(NEW/CHECK)
        print('VM37',pin,flush=True)
        if args.action=='run':
            require(args.seal==pin,'Expected the exact checked seal')
            launch()

if __name__=='__main__':
    main()
