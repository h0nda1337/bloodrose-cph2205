"""Offline ARM64 #22 launcher with the same protection, policy and probes as movie-sched."""
from argparse import ArgumentParser
from hashlib import sha256
from pathlib import Path
import sys
import json
import subprocess
from tempfile import TemporaryDirectory

HERE=Path(__file__).resolve().parent
ROOT=HERE.parent
sys.path.insert(0,str(ROOT/'drm-cadence-01'))
from prepare_run import profile
from package_pair import BASE,load_pins,write
from launcher import (ZIG,zig_path,replace_once,read_pinned,load_manifest,validate_stream,bundle_digest,
                      pins_header,POLICY_SHA)

PARENT='48691993316b04f034dd4dffcb46e128b16fffff533a2eaa150a7dd858c9a37f'
PIE='b77a93d5ce4f3953a003aa7ed587d59df4d2f30f5d54a29892f80e252973e9ce'
BUILD='8ccbb12cf13f5c668124f0f5d99796ee6825cc37221ca9c84658708be5585f46'
PRIOR='3961c2a8a61fbeee75827f843deea797cd2c797be5e36a22c7277d90b32bb6f2'
EVIDENCE='1555f2ab9d14fd09466f0f2d6252988ed76cb4b79bc377f8378aa233019a056e'

def require(ok,reason):
    if not ok: raise ValueError(reason)

def build(out,pin):
    require(out.parent==HERE and not out.exists(),'Choose an unused directory beside this script')
    compiled,control,manifest,previous,policy=profile('movie-sched')
    require(control==PARENT and previous==PRIOR and policy==POLICY_SHA,'Unrecognized profile')
    parent=json.loads(read_pinned(compiled/'compile.json',PARENT))
    before=load_pins(manifest,PRIOR,compiled/'compile.json',PARENT)
    baseline=json.loads(read_pinned(BASE/'compile.json',parent['physical_baseline_compile_sha256']))
    require(parent['display_report']['kernel_build']==22 and parent['policy_sha256']==POLICY_SHA and
            parent['display_report']['cpu_protocol']=='BRCPU/1','Expected #22 physical observer')
    read_pinned(ROOT/'drm-cadence-01/policy-01/cadence.policy30',POLICY_SHA)
    read_pinned(compiled/parent['binary'],parent['elf_sha256'])
    read_pinned(HERE/'device-01/bootanimation',PIE)
    build=json.loads(read_pinned(HERE/'device-01/build.json',BUILD))
    result=json.loads(read_pinned(ROOT/'recovery-volume-bundle-01/handoff/ram14/candidate-33-cpu-player/run.json',EVIDENCE))
    require(build['sha256']==PIE and build['vm_run_sha256']==EVIDENCE and result['passed'] and
            result['rgb_verification']['correlated_exact_count']>=10,'Missing guest proof')
    folder=HERE/'device-overlay/image-01'
    trial=json.loads(read_pinned(folder/'verification.json',pin))
    delta=trial['comparison_to_control']
    require(trial['verified'] and trial['fsck_verified'] and trial['comparison']['verified'] and
            delta['verified'] and delta['added']==['bootanimation'] and not delta['removed'] and
            not delta['mismatches'] and trial['player_sha256']==PIE and
            trial['control_manifest_sha256']==PRIOR,'Unverified EROFS')
    manifest=folder/'manifest.json'
    volumes=load_manifest(manifest,trial['manifest_sha256'])
    require(len(volumes)==len(before)==5 and volumes[4].name=='private-graphics' and
            volumes[4].sha==trial['image_sha256'] and volumes[4].path==folder/trial['image'] and
            trial['baseline_sha256']==before[4].sha and trial['bundle_sha256']==bundle_digest(volumes)
            and all((a.name,a.witness)==(b.name,b.witness) for a,b in zip(volumes,before)) and
            [a.name for a,b in zip(volumes,before) if a.sha!=b.sha]==['private-graphics'],
            'Expected one changed volume')
    for v in volumes:
        with v.path.open('rb') as f: validate_stream(v,f)
    files={k:read_pinned(compiled/'source'/k,v) for k,v in parent['pinned_source_sha256'].items()}
    src='handoff/layout.h'
    anchor='    {4, "surfaceflinger", "system/bin/surfaceflinger", 1, 1},'
    files[src]=replace_once(files[src].decode(),anchor,
                           anchor+'\n    {4, "bootanimation", "system/bin/bootanimation", 1, 1},').encode()
    require(files['volume_pins.h']==pins_header(before).encode('ascii'),'Baseline pins changed')
    files['volume_pins.h']=pins_header(volumes).encode('ascii')
    hashes={k:sha256(v).hexdigest() for k,v in files.items()}
    require(sorted(k for k,v in hashes.items() if v!=parent['pinned_source_sha256'][k])==[src,'volume_pins.h'],
            'Unexpected source changes')
    with TemporaryDirectory(dir=HERE) as tmp:
        stage=Path(tmp)/'stage'
        source=stage/'source'
        for name,raw in files.items():
            path=source/name
            path.parent.mkdir(parents=True,exist_ok=True)
            path.write_bytes(raw)
        binary=stage/parent['binary']
        subprocess.run([str(ZIG),*baseline['flags'],'-I',zig_path(source),
                        zig_path(source/'handoff/ram14/physical_ram14.c'),
                        zig_path(source/'handoff/transition/transition.c'),'-o',zig_path(binary)],cwd=tmp,check=True)
        raw=binary.read_bytes()
        elf=subprocess.check_output(['readelf','-Whl',binary],text=True)
        require(raw[:6]==b'\x7fELF\x02\x01' and 'AArch64' in elf and 'INTERP' not in elf and 'DYNAMIC' not in elf
                and all(token.encode() in raw for token in ('BRDISPLAY/2 BEGIN kernel=22','BRCAD/1 BEGIN',
                    'BRCAD/1 END','BRMOVIE/1 %u ','BRCPU/1 %u ','BRBLIT/1 ','system/bin/bootanimation',
                    'bloodrose_recovery_cadence',POLICY_SHA,bundle_digest(volumes),volumes[4].sha)),
                'Unexpected static observer')
        tag=sha256(raw).hexdigest()
        (stage/'provisional-self.pin').write_text(f'{len(raw)} {tag}\n')
        receipt=write(stage/'compile.json',parent | dict(
            scope='Recovery #22 only. New CPU producer on a read-only private overlay. Offline assembly.',
            parent_launcher_sha256=PARENT,pinned_source_sha256=hashes,manifest_sha256=trial['manifest_sha256'],
            provisional_bundle_sha256=bundle_digest(volumes),provisional_bundle_bytes=sum(v.size for v in volumes),
            elf_sha256=tag,elf_bytes=len(raw),player_sha256=PIE,player_overlay_sha256=pin,
            physical_execution=False))
        load_pins(manifest,trial['manifest_sha256'],stage/'compile.json',receipt)
        stage.rename(out)
        print('compiled',receipt,'manifest',trial['manifest_sha256'],'elf',tag)

if __name__=='__main__':
    p=ArgumentParser()
    p.add_argument('--output',type=Path,required=True)
    p.add_argument('--overlay-sha256',required=True)
    a=p.parse_args()
    build(a.output.resolve(),a.overlay_sha256)
