"""Assemble a verified #22 diagnostic using the two tested, separate CPU/HWC changes. No fastboot or ADB."""
from argparse import ArgumentParser
from dataclasses import replace
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from device_launcher import (ROOT,HERE,BASE,ZIG,zig_path,load_pins,load_manifest,read_pinned,write,
                             bundle_digest,pins_header,validate_stream,profile,require,POLICY_SHA)

CONTROL='491d4e0fe20f77bd3b285415fc915143549f392bd7e7ad18cdc2061f73104bc3'
BEFORE='c81377c39adc4396833abbe95cc67461cf17dac699de01ada95fab9c1e529f33'
VM=ROOT/'recovery-volume-bundle-01/handoff/ram14'
CPU='b0949fada62fa1112e127c59f233d759842c28a5cd4b7b347054daa72fee5d6c'
GPU='e5928e4be2970bee0946bc8d488dd5ec182d1f359d049c615dd9a63ab7fc600a'
PLATFORM=HERE/'fast-verify/device'
GRAPHICS=ROOT/'ranchu-cover-pack-01/physical-overlay/image-01'

def evidence(folder,pin,seal):
    run=json.loads(read_pinned(folder/'run.json',pin))
    checked=json.loads(read_pinned(folder/'cpu-guest-check.json',seal))
    rgb=run['rgb_verification']
    require(run['qemu_exit_code']==0 and run['passed'] and not run['internal_errors']
            and run['block_inventory_checked_before_cpu_start'] and run['attached_block_drives']==0
            and rgb['correlated_exact_count']>=10 and rgb['nested_pid_namespace_runtime']['passed']
            and rgb['cpu_producer']['elf_sha256']==checked['bootanimation_sha256'] and
            all(run[k]==checked[k] for k in ('prepared_sha256','initrd_sha256','offline_sha256'))
            and checked['policy_sha256']=='1046a2188797dacf31fa786dad2cd2f84aff9d6d5f95946729e060af713c27be'
            and not checked['physical_recovery_packaged'],'No VM proof')
    read_pinned(folder/'guest-console.log',run['console_sha256'])
    for row in rgb['captures']:
        require(Path(row['capture']).name==row['capture'],'Bad capture name')
        read_pinned(folder/row['capture'],row['capture_sha256'])
    return checked

def trial(before,folder,pin,index):
    proof=json.loads(read_pinned(folder/'verification.json',pin))
    require(proof['fsck_verified'] and proof['comparison']['verified'],'EROFS checks missing')
    manifest=folder/'manifest.json'
    volumes=load_manifest(manifest,proof['manifest_sha256'])
    require(len(volumes)==5 and [(a.name,a.witness) for a in volumes]==[(v.name,v.witness) for v in before]
            and [i for i in range(5) if before[i]!=volumes[i]]==[index] and
            volumes[index].path.parent==folder and before[index].sha!=volumes[index].sha,
            'Expected a single independent volume')
    return proof,volumes[index],json.loads(manifest.read_bytes())['volumes'][index]

def build(args):
    out=args.output.resolve()
    require(out.parent==HERE and not out.exists(),'Fresh local folder required')
    require((args.run37,args.graphics,args.player,args.pie)==(
        '6a78eb99a1e9bfa47682632f4bf0ec86482f0ac0abc76b12fe2b18f9fc86b6de',
        '46b205f30b23bb680bc77c953069adf4abb4e087346dd1b3475bd640243a91c3',
        'c9a8c5a3e8fe3d7f2a6fb726bc76d96cc2fe43e09d51f939e7f07cdf579abe62',
        '2b8e5790a77483e28e3ce0282a5bad1da230ea0276447b0ce85f5f02e3e6fa2d'),'Unexpected Android or physical build')
    read_pinned(PLATFORM/'player-01/build.json','8463aa22431674fe2b767c90c29a7e3641ac0dcf1b4c1a78af935f8391081f63')
    read_pinned(GRAPHICS.parent/'image-01-comparison.json','733e596baaaeb457bad9856e7100b37bb006624f0edd6f35ee7df516df438fd6')
    read_pinned(GRAPHICS.parent/'image-01-inventory.json','21342820b54e36660f18792b982a6d04f65ea2e6d0804fcc8560f5e8755f3b58')
    source,pin,file,mhash,policy=profile('movie-player')
    require((pin,mhash,policy)==(CONTROL,BEFORE,POLICY_SHA),'Unexpected parent profile')
    parent=json.loads(read_pinned(source/'compile.json',pin))
    previous=load_pins(file,mhash,source/'compile.json',pin)
    read_pinned(source/parent['binary'],parent['elf_sha256'])
    read_pinned(ROOT/'drm-cadence-01/policy-01/cadence.policy30',POLICY_SHA)
    original=json.loads(read_pinned(BASE/'compile.json',parent['physical_baseline_compile_sha256']))
    run36=evidence(VM/'candidate-36-cpu-verify',CPU,'087f3a3880c1f1a612abb6507734f2900261bca08b4fa406ffa6039356b76270')
    run37=evidence(VM/'candidate-37-cpu-pack',args.run37,'287a0aa90880cf2a26aa94d31111be8c49d94501483d50894d3ddc8c959c6b64')
    require(run37['bootanimation_sha256']==run36['bootanimation_sha256'] and run37['composer_sha256']==GPU,
            'Unexpected Android test inputs')
    gfx,g,gr=trial(previous,GRAPHICS,args.graphics,3)
    player,p,pr=trial(previous,args.player_folder.resolve(),args.player,4)
    delta=player['comparison_to_movie_player']
    require(delta['verified'] and delta['changed']==['bootanimation'] and not delta['added'] and
            not delta['removed'] and delta['image_sha256']==previous[4].sha and
            delta['compile_sha256']==CONTROL and delta['manifest_sha256']==BEFORE,'Wrong CPU delta')
    require(args.player_folder.resolve().is_relative_to(PLATFORM) and
            gfx['baseline_graphics_sha256']==previous[3].sha and gfx['graphics_sha256']==g.sha and
            gfx['composer_sha256']=='ba03900994922c88f792540c201db4a3a85bb1f72eafd5e1ea42aac19d3aca70'
            and gfx['changed_file']=='bin/hw/android.hardware.graphics.composer3-service.ranchu' and
            player['image_sha256']==p.sha and player['player_sha256']==args.pie and
            player['player_sha256']!=parent['player_sha256'],'Incorrect producer or composer')
    require(args.binary.resolve().is_relative_to(PLATFORM),'Unexpected producer path')
    read_pinned(args.binary.resolve(),args.pie)
    volumes=(*previous[:3],g,p)
    for v in volumes:
        with v.path.open('rb') as stream:validate_stream(v,stream)
    digest=bundle_digest(volumes)
    size=sum(v.size for v in volumes)
    manifest=json.loads(file.read_bytes())
    manifest.update(bundle_sha256=digest,bundle_bytes=size,volumes=manifest['volumes'][:3]+[gr,pr])
    before={k:read_pinned(source/'source'/k,v) for k,v in parent['pinned_source_sha256'].items()}
    require(before['volume_pins.h']==pins_header(previous).encode('ascii') and
            parent['display_report']['kernel_build']==22,'Unrecognized #22 configuration')
    files=before|{'volume_pins.h':pins_header(volumes).encode('ascii')}
    hashes={k:sha256(v).hexdigest() for k,v in files.items()}
    require([k for k,v in hashes.items() if parent['pinned_source_sha256'][k]!=v]==['volume_pins.h'],'Changed code')
    with TemporaryDirectory(dir=HERE) as d:
        stage=Path(d)/'stage'
        src=stage/'source'
        for key,data in files.items():
            path=src/key
            path.parent.mkdir(parents=True,exist_ok=True)
            path.write_bytes(data)
        dst=stage/parent['binary']
        subprocess.run([str(ZIG),*original['flags'],'-I',zig_path(src),zig_path(src/'handoff/ram14/physical_ram14.c'),
                        zig_path(src/'handoff/transition/transition.c'),'-o',zig_path(dst)],cwd=d,check=True)
        b=dst.read_bytes()
        desc=subprocess.check_output(['readelf','-Whl',dst],text=True)
        require(b[:6]==b'\x7fELF\x02\x01' and 'AArch64' in desc and 'INTERP' not in desc and 'DYNAMIC' not in desc
                and all(v.encode() in b for v in [digest,POLICY_SHA,'BRCPU/1 %u ','BRMOVIE/1 %u ','BRBLIT/1 ',
                    'BRDISPLAY/2 BEGIN kernel=22','BRCAD/1 BEGIN','system/bin/bootanimation',*[v.sha for v in volumes]]),
                'Invalid static observer')
        mh=write(stage/'manifest.json',manifest)
        tag=sha256(b).hexdigest()
        (stage/'provisional-self.pin').write_text(f'{len(b)} {tag}\n')
        details=parent|dict(scope='Offline #22 launcher with complete ZIP verification and packed RGB.',
            parent_launcher_sha256=CONTROL,manifest_sha256=mh,pinned_source_sha256=hashes,provisional_bundle_sha256=digest,
            provisional_bundle_bytes=size,elf_sha256=tag,elf_bytes=len(b),player_sha256=args.pie,
            player_overlay_sha256=args.player,graphics_overlay_sha256=args.graphics,composer_sha256=gfx['composer_sha256'],
            android_controls=[CPU,args.run37],physical_execution=False)
        ch=write(stage/'compile.json',details)
        require(tuple(load_pins(stage/'manifest.json',mh,stage/'compile.json',ch))==volumes,'Manifest disagreement')
        stage.rename(out)
    print('launcher',ch,'manifest',mh,'bundle',digest,'bytes',size)

if __name__=='__main__':
    parser=ArgumentParser(description=__doc__)
    for param in ['output','player-folder','binary']:
        parser.add_argument('--'+param,required=True,type=Path)
    for param in ['run37','graphics','player','pie']:
        parser.add_argument('--'+param,required=True)
    build(parser.parse_args())

