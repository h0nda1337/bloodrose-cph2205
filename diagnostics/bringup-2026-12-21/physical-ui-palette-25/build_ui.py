"""Build the 768 MiB recovery preview with setup RROs. No device operations."""
import json
import subprocess
import sys
from pathlib import Path
from hashlib import sha256
from tempfile import TemporaryDirectory

HERE=Path(__file__).resolve().parent
ROOT=HERE.parent
BASE=ROOT/'physical-ui-candidate-25'
PARENT=BASE/'launcher-01'
GPU=ROOT/'ui-palette-overlay-01/physical/overlay'
RRO=ROOT/'ui-setup-palette-01/signed'
OUT=HERE/'launcher-01'
PIN='6e02144b357520a9aac3ae9c10f8c2005510ed6203c062b8043a5423901da8ab'
RRO_SHA='b3d7cc02d2dea24377f9e8d1e08469082a1c3ea1b86afdfe741583048f0b9d80'
GPU_SHA='c952c95529be43384bd01e1a37d665f1f76e4b5b918828d70adb1d2ed52c402e'
TRANSITION='handoff/transition/transition.c'
LIMIT=b'mode=0771,uid=1000,gid=1000,size=192m,noswap,rootcontext=u:object_r:system_data_root_file:s0'
NEW=LIMIT.replace(b'size=192m,',b'size=768m,')


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def digest(data):
    return sha256(data).hexdigest()


def pinned(file, expected):
    require(file.resolve(strict=True)==file and file.is_relative_to(ROOT), 'Wrong path')
    data=file.read_bytes()
    require(digest(data)==expected,'Hash mismatch: '+file.name)
    return data


def inputs():
    original=json.loads(pinned(PARENT/'compile.json',PIN))
    gpu=json.loads(pinned(GPU/'verification.json',GPU_SHA))
    stock=json.loads(pinned(ROOT/'physical-ui-keymint-25/overlay/verification.json',
                            original['graphics_evidence_sha256']))
    require(gpu['verified'] and gpu['fsck_verified'] and gpu['all_volumes_hashed']
            and gpu['tmpfs_required'] and gpu['offline_required'] and gpu['disposable_data_required']
            and not (gpu['vm_only'] or gpu['accounts_allowed'] or gpu['real_credentials_allowed'])
            and gpu['keymint_hal']==stock['keymint_hal']
            and gpu['composer_sha256']==stock['composer_sha256']==original['composer_sha256']
            and gpu['base_image_sha256']==stock['image_sha256']
            and gpu['rro']['manifest_sha256']==RRO_SHA, 'Not the disposable physical graphics profile')
    files=json.loads(pinned(RRO/'manifest.json',RRO_SHA))['files']
    before=stock['inventory']
    after=gpu['inventory']
    require(files==gpu['rro']['files'] and set(files)=={'BloodRoseMoto.apk','BloodRoseGoogle.apk'}
            and set(after)==set(before)|{'overlay/'+f for f in files}, 'Unexpected RRO set')
    for name,attrs in before.items():
        expected=attrs if name!='overlay' else dict(attrs,size=after[name]['size'])
        require(after[name]==expected,'Changed original '+name)
    for file,pin in files.items():
        data=pinned(RRO/file,pin)
        expected=dict(before['overlay/unisoc_overlay_power_qogirl6.apk'],size=len(data),sha256=pin)
        require(after['overlay/'+file]==expected,'Wrong metadata for '+file)
    return original,gpu


def change_transition(data):
    require(data.count(LIMIT)==1 and NEW not in data,'Unexpected /data mount options')
    return data.replace(LIMIT,NEW)


def build():
    require(not OUT.exists(),'Choose an unused output')
    original,gpu=inputs()
    pinned(BASE/'build_preview.py','568a744211aed67104539c9c40441c846c74da516a420a66709679005acfffff')
    sys.path.insert(0,str(BASE))
    import build_preview as prev
    _,baseline,_,_=prev.inputs()
    ui=prev.ui
    volumes=ui.prepare_volumes(GPU/gpu['image'],gpu['image_sha256'])
    old=ui.load_manifest(PARENT/'manifest.json',original['manifest_sha256'])
    total=sum(v.size for v in volumes)
    require([v.name for v,w in zip(volumes,old,strict=True) if v!=w]==['graphics'] and
            ui.bundle_digest(volumes)==gpu['bundle_sha256'] and total==gpu['bundle_bytes']
            and total<=3072*1024**2, 'Wrong RAM budget or changed source volume')
    src={name:pinned(PARENT/'source'/name,h) for name,h in original['pinned_source_sha256'].items()}
    src[TRANSITION]=change_transition(src[TRANSITION])
    src['volume_pins.h']=ui.pins_header(volumes).encode()
    require(prev.control.FLAGS==original['ui_flags'] and b'"vendor/overlay"' in src['handoff/layout.h'],
            'No framework overlay binding')
    with TemporaryDirectory(dir=HERE) as tmp:
        stage=Path(tmp)/'stage'
        tree=stage/'source'
        for name,raw in src.items():
            path=tree/name
            path.parent.mkdir(exist_ok=True,parents=True)
            path.write_bytes(raw)
        manifest=ui.write_manifest(stage/'manifest.json',volumes)
        elf=stage/original['binary']
        subprocess.run([str(prev.ZIG),*baseline['flags'],*original['ui_flags'],'-I',prev.zig_path(tree),
                        prev.zig_path(tree/prev.SOURCE),prev.zig_path(tree/TRANSITION),'-o',prev.zig_path(elf)],
                       cwd=tmp,check=True)
        meta=subprocess.check_output(['readelf','-Whl',elf],text=True)
        raw=elf.read_bytes()
        require(raw[:6]==b'\x7fELF\x02\x01' and len(raw)<4194304 and 'AArch64' in meta and
                'DYNAMIC' not in meta and 'INTERP' not in meta and prev.WITNESS in raw,'Wrong ARM64 launcher')
        require(NEW in raw and LIMIT not in raw and b'ro.hw_timeout_multiplier' not in raw and
                all(t.encode() in raw for t in ['BRDISPLAY/2 BEGIN kernel=25','vendor/overlay',
                    'BRCAD/1 BEGIN','BRBLIT/1 ','BRMOVIE/1 %u ','BRCPU/1 %u ','start zygote','/br-volatile/misc',
                    '/br-volatile/user','physical-target-rejected',gpu['bundle_sha256'],original['policy_sha256'],
                    *(v.sha for v in volumes)]),'Launcher guard or display profile missing')
        tag=digest(raw)
        (stage/'provisional-self.pin').write_bytes(f'{len(raw)} {tag}\n'.encode())
        report=original | dict(scope='Temporary BloodRose setup preview on #25, two RROs, 768 MiB /data ceiling.',
            parent_launcher_sha256=PIN, control_launcher_sha256=PIN, control_elf_sha256=original['elf_sha256'],
            pinned_source_sha256={k:digest(v) for k,v in src.items()},manifest_sha256=manifest,
            provisional_bundle_sha256=gpu['bundle_sha256'],provisional_bundle_bytes=total,
            elf_bytes=len(raw),elf_sha256=tag,graphics_evidence_sha256=GPU_SHA,rro_sha256=RRO_SHA,
            data_tmpfs_mib=768,physical_execution=False)
        ch=prev.control.write(stage/'compile.json',report)
        require(tuple(ui.load_pins(stage/'manifest.json',manifest,stage/'compile.json',ch))==volumes,
                'Pin header differs from actual bound volumes')
        stage.rename(OUT)
    print('compile',ch,'manifest',manifest,'ELF',tag,'bytes',len(raw))


if __name__=='__main__':
    build()

