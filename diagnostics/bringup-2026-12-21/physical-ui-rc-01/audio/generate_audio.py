"""Generate an isolated #22 RC table from the inspected player and VM39 audio profile."""
import argparse
import json
from pathlib import Path
import sys

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent))
import generate as previous
from generate import (HEADER, INIT, PROP, ROOT, ZYGOTE, decode, digest, encode,
                      inventory, pinned, require)

VM39 = previous.VM.parent/'candidate-39-ram-audio'
HAL = ROOT/'vm-audio-hal-01'
OUTPUT = HERE/'bootstrap_assets.generated.h'
REPORT = HERE/'assets.json'
PARENT_PIN = '809c6fcca58b924e3712c8dcc712de619682b26a8362fa40ab186c2a52bd0218'
VM_PIN = '6fc4eaf8d11f6ba10bfb62095fdcbbfa49c5454dd779a34f9592e8204e5040c7'
VM_HEADER = '1ea297c70db57393c74c976b15ec5b95aba18dea05850220d0e0c5e16b015631'
VENDOR_PIN = '07bdaa964f6c2f325de74b5bfa1ba46ba7c689a99eede53339d4a121a49bc2df'
TABLE = (b'tmpfs /data tmpfs nosuid,nodev,mode=0771,uid=1000,gid=1000,size=192m,noswap,'
         b'rootcontext=u:object_r:system_data_root_file:s0 defaults\n')
FSTAB_DEST = 'vendor/etc/fstab.mt6779'
SUFFIX = b'ro.boot.fstab_suffix=mt6779\n'
IMPORTS = (b'import /vendor/etc/init/android.hardware.audio.service.rc\n'
           b'import /system/etc/init/audioserver.rc\n')
DIRECTORIES = (b'    mkdir /data/misc/media 0700 media media\n'
               b'    mkdir /data/misc/audioserver 0700 audioserver audioserver\n')
START = b'    start vendor.audio-hal\n    start audioserver\n'
MISC_NET = b'    mkdir /data/misc/net 0750 root shell\n'
START_NET = b'    start netd\n'


def check_target(raw):
    # Read only the board family, project and optional table selector from
    # the saved ColorOS observation. Do not persist device identifiers.
    lines = raw.splitlines()
    for key,value in [('ro.boot.hardware','mt6779'),('ro.boot.prjname','20295'),
                      ('ro.board.platform','mt6779')]:
        require([s for s in lines if s.startswith('['+key+']:')] == [f'[{key}]: [{value}]'],
                'Unexpected board reference')
    require(all(l=='[ro.boot.fstab_suffix]: [mt6779]' for l in lines if l.startswith('[ro.boot.fstab_suffix]:')),
            'Conflicting saved fstab suffix')


def inputs():
    base = decode(pinned(previous.OUT,PARENT_PIN))
    phone,vm38 = previous.inputs()
    require(previous.derive(phone,vm38)==base,'Changed base #22')
    before = json.loads(pinned(VM39/'prepared.json',VM_PIN))
    vm39 = decode(pinned(VM39/'source'/HEADER,VM_HEADER))
    require(inventory(vm39)==before['assets'] and set(vm39)==set(vm38) and
            {k for k in vm39 if vm39[k]!=vm38[k]}=={ZYGOTE,'bloodrose/storage.rc'},'Unexpected VM39 changes')
    require(before['full_product'] and before['health_hal'] and
            before['graphics_overlay']['receipt_sha256']==VENDOR_PIN, 'Wrong VM39 volume source')
    check_target((ROOT/'target/getprop.txt').read_text(encoding='utf-8-sig',errors='replace'))
    receipt = json.loads(pinned(HAL/'overlay/verification.json',VENDOR_PIN))
    require(receipt['fsck_verified'] and receipt['image_sha256']==before['graphics_overlay']['sha256'],
            'Unexpected vendor image')
    hal = receipt['audio_hal']
    require(hal['service']=='vendor.audio-hal' and hal['version']=='7.1' and hal['type']=='hidl'
            and hal['rc']=='etc/init/android.hardware.audio.service.rc' and
            hal['stub']=='lib64/hw/audio.primary.default.so' and len(hal['config_files'])==5,
            'Unexpected audio profile')
    storage = receipt['storage_config']
    require(storage['sha256']==digest(TABLE) and storage['path']=='etc/fstab.bloodrose_virt'
            and storage['selinux']=='u:object_r:vendor_configs_file:s0' and storage['metadata']['size']==len(TABLE)
            and storage['metadata']['mode']=='0444', 'Wrong RAM table')
    pinned(ROOT/'donor-metadata/system_a/system_a/system/etc/init/audioserver.rc',
           '5cc35d785346c9e5ff91c8c615559ee15580d020cccccd5033354be8a21ed144')
    return base,vm39,receipt


def validate(base, result):
    require(list(base)==list(result) and {k for k in base if base[k]!=result[k]}=={ZYGOTE,PROP},
            'Only the zygote script and the table suffix may change')
    require(result[PROP]==base[PROP]+SUFFIX and result[PROP].count(b'ro.boot.fstab_suffix=')==1
            and b'ro.hardware.audio.primary=' not in result[PROP], 'Invalid RAM fstab selector')
    z = result[ZYGOTE]
    require(base[ZYGOTE].count(MISC_NET)==1 and base[ZYGOTE].count(START_NET)==1 and
            z==IMPORTS+base[ZYGOTE].replace(MISC_NET,MISC_NET+DIRECTORIES).replace(START_NET,START+START_NET),
            'Unexpected audio imports, service order or mount changes')
    require(z.count(previous.PHYSICAL)==3 and not any(b'bloodrose_virt' in v for v in result.values())
            and z.count(b'    trigger load_bpf_programs\n    trigger bloodrose-zygote-start\n')==1
            and z.count(START+b'    start netd\n    start zygote\n    start zygote_secondary\n')==1,
            'Unexpected guards or load order')


def derive(base, vm39):
    z = vm39[ZYGOTE]
    require(z.count(previous.VIRTUAL)==3,'Changed VM39 scope')
    result = base | {ZYGOTE:z.replace(previous.VIRTUAL, previous.PHYSICAL), PROP:base[PROP]+SUFFIX}
    validate(base,result)
    return result


def build():
    base,vm39,receipt = inputs()
    result = derive(base,vm39)
    header = encode(result)
    require(decode(header)==result and encode(decode(header))==header, 'RC encoding mismatch')
    imports = previous.check_imports(base)
    imports['direct_system_imports'].append('system/etc/init/audioserver.rc')
    imports['required_vendor_imports'].append('vendor/'+receipt['audio_hal']['rc'])
    files = receipt['audio_hal']['config_files']
    bindings = [dict(source='etc/fstab.bloodrose_virt',target=FSTAB_DEST,bytes=len(TABLE),
                     sha256=digest(TABLE),mode='0444',selinux=receipt['storage_config']['selinux'])]
    for path in files:
        row = receipt['audio_hal']['entries'][path]
        require(row['mode']=='0644' and row['selinux']=='u:object_r:vendor_configs_file:s0','Audio XML metadata')
        bindings.append(dict(source=path,target='vendor/'+path,bytes=row['size'],sha256=row['sha256'],
                             mode=row['mode'],selinux=row['selinux']))
    info = dict(scope='Only the #22 embedded Android assets. External volume binds are required separately.',
                parent_sha256=PARENT_PIN, vm39_prepared_sha256=VM_PIN, vm39_header_sha256=VM_HEADER,
                graphics_evidence_sha256=VENDOR_PIN, graphics_source_sha256=receipt['image_sha256'],
                physical_policy_sha256=previous.PIN_POLICY, header_sha256=digest(header), header_bytes=len(header),
                assets=inventory(result), imports=imports, changed_from_parent=[ZYGOTE,PROP],
                required_file_bindings_from_graphics=bindings, fstab_selector=SUFFIX.decode().strip(),
                audio_module='vendor/lib64/hw/audio.primary.default.so',
                limit='No runtime validation of fstab discovery, HAL loading, Binder publication or screen state.')
    return header,(json.dumps(info,indent=2)+'\n').encode('ascii')


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--write',action='store_true')
    args=parser.parse_args()
    header,report=build()
    for path,blob in ((OUTPUT,header),(REPORT,report)):
        if args.write and not path.exists():
            with path.open('xb') as out:
                out.write(blob)
        require(not path.is_symlink() and path.read_bytes()==blob,'Unexpected file '+path.name)
    print(json.dumps(dict(header_sha256=digest(header),receipt_sha256=digest(report),assets=len(decode(header)))))
