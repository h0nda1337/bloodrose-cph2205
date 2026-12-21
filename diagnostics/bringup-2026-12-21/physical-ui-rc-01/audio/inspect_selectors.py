"""Offline WSL inspection of this donor's fs_mgr, vold, VNDK and SDK audio factory."""
from io import BytesIO
import json
import os
import re
import struct
import subprocess
import sys
from zipfile import ZipFile
from pathlib import Path

sys.dont_write_bytecode=True
import generate_audio as gen
from generate_audio import ROOT, HAL, pinned, digest, require
sys.path.insert(0,str(ROOT/'drm-cadence-01'))
from check_access import query

SYS = Path('/opt/bloodrose/erofs-vndk31-01/tree-vndk31/system')
INVENTORY = json.loads(pinned(ROOT/'erofs-vndk31-tar-03/candidate-inventory.json',
                             '3a7c63d0e134d52273ff7659006c8a630921904ae28df8ed7933f74ce40f3885'))['entries']


def donor(path):
    return pinned(SYS/path, INVENTORY['system/'+path]['sha256'])


def read_using(blob, args):
    fd = os.memfd_create('read-only-selector-audit')
    try:
        require(os.write(fd,blob)==len(blob),'Short read')
        return subprocess.check_output([*args, '/proc/self/fd/'+str(fd)], pass_fds=(fd,), stderr=subprocess.PIPE)
    finally:
        os.close(fd)


def ordered(text,*tokens):
    off = 0
    for tok in tokens:
        off = text.index(tok,off) + len(tok)


def fstab():
    keys = ['fstab_suffix','hardware','hardware.platform']
    prefixes = ['/odm/etc/fstab.','/vendor/etc/fstab.','/system/etc/fstab.',
                '/first_stage_ramdisk/system/etc/fstab.','/fstab.','/first_stage_ramdisk/fstab.']
    for path,off in [('lib64/libfs_mgr.so',0x908a0),('bin/vold',0xf20a0)]:
        blob = donor(path)
        table = [blob[x:].split(b'\0',1)[0].decode() for x in struct.unpack_from('<9Q',blob,off)]
        require(table == keys+prefixes and b'\0ro.boot.\0' in blob, 'Unexpected selector '+path)
    lib = donor('lib64/libfs_mgr.so')
    require(lib[0x1f2eb:].startswith(b'ro.boot.\0'),'Unexpected property prefix')
    def code(lo,hi):
        return read_using(lib,['aarch64-linux-gnu-objdump','-Cd','--start-address='+hex(lo),
                               '--stop-address='+hex(hi)]).decode()
    ordered(code(0x685d0,0x687cc),'GetFstabPath()', 'x27, 908a0', 'x28, 908b8',
            'fs_mgr_get_boot_config(', '<access@plt>')
    ordered(code(0x754a0,0x757cc),'is_dt_compatible()', 'get_android_dt_dir()', 'ReadFileToString(',
            'x0, 1f000', 'x0, x0, #0x2eb', 'android::base::GetProperty(',
            'fs_mgr_get_boot_config_from_bootconfig_source(', 'fs_mgr_get_boot_config_from_kernel_cmdline(')
    require(re.search(rb'^ro\.boot\.fstab_suffix\s+u:object_r:exported_default_prop:s0 exact string$',
                      donor('etc/selinux/plat_property_contexts'),re.M), 'Unknown property type')
    return dict(keys=keys, search_prefixes=prefixes, property_prefix='ro.boot.',
                target=gen.FSTAB_DEST, sha256=digest(gen.TABLE),
                limit='An earlier read-only value or DT boot option can take precedence. No runtime receipt.')


def audio(overlay):
    closure=json.loads(pinned(HAL/'closure-01.json','697406604baaea8f441cc4b8b220b8142ed4ad682502b17413607ca9870e2c9d'))
    vndk='/apex/com.android.vndk.v34/lib64/libhardware.so'
    apex=donor('apex/com.android.vndk.current.apex')
    with ZipFile(BytesIO(apex)) as z:
        lib=read_using(z.read('apex_payload.img'),['debugfs','-R','cat /lib64/libhardware.so'])
    require(digest(lib)==closure['dynamic']['providers'][vndk]['sha256'],'Different VNDK resolver')
    options = ['ro.hardware.%s','ro.hardware','ro.product.board','ro.board.platform','ro.arch','default']
    offsets=[0x864,0x858,0x873,0x81c,0x836,0x83e]
    require([lib[x:].split(b'\0',1)[0].decode() for x in offsets]==options, 'Unexpected fallback')
    code=read_using(lib,['aarch64-linux-gnu-objdump','-Cd']).decode()
    ordered(code,'<hw_get_module_by_class@@Base>:',*[f'#0x{x:x}' for x in offsets],
            '10254:', '10420 ', '10270:', 'android_load_sphal_library@plt', 'dlsym@plt')
    require(lib[0x8cf:].startswith(b'/vendor/lib64/hw\0') and 'x22, x22, #0x8cf' in code,
            'Not the vendor module directory')
    h=overlay['audio_hal']
    def sdk(name):
        source=closure['sources'][name]
        data=subprocess.check_output(['debugfs','-R','cat /'+source,ROOT/'software-hwc-cuttlefish-01/sdk34-vendor.raw'],
                                     stderr=subprocess.PIPE)
        require(digest(data)==h['entries'][name]['sha256'], 'Unexpected SDK bytes '+source)
        return data
    factory,primary=sdk(h['device_factory']),sdk(h['stub'])
    require(factory[0x16d3e:].startswith(b'primary\0') and factory[0x177f6:].startswith(b'audio\0'),
            'Expected a legacy primary audio factory')
    factory_code = read_using(factory,['aarch64-linux-gnu-objdump','-Cd']).decode()
    ordered(factory_code,'x1, 16d3e','254a0:', 'x0, 17000','x0, x0, #0x7f6','hw_get_module_by_class@plt')
    require(re.search(rb'OBJECT\s+GLOBAL\s+DEFAULT\s+\d+\s+HMI$',read_using(primary,['readelf','-sW']),re.M),
            'Missing HMI export')
    image=HAL/'overlay/cf14-17088453-simpledrm-vendor.erofs.img'
    pinned(image,overlay['image_sha256'])
    listing=subprocess.check_output(['dump.erofs','--ls','--path=/lib64/hw',image],text=True)
    require(re.findall(r'\s(audio\.primary\.\S+)$',listing,re.M)==['audio.primary.default.so'],
            'Another primary module in graphics')
    return dict(resolver=vndk, search=options, factory=digest(factory), primary=digest(primary),
                candidate='audio.primary.default.so', provides_HMI=True,
                limit='Name selection and ABI only. Android linker, HAL and Binder must be observed separately.')


def policy():
    path=ROOT/'drm-cadence-01/policy-01/cadence.policy30'
    pinned(path,gen.previous.PIN_POLICY)
    checks=query(path,[
        ('vendor_init','object_r:exported_default_prop','property_service','set'),
        ('vold','object_r:exported_default_prop','file','read'),
        ('vold','object_r:vendor_configs_file','file','open read'),
        ('init','r:audioserver','process','transition'),
        ('init','r:hal_audio_default','process','transition'),
        ('hal_audio_default','object_r:vendor_file','file','open read execute map'),
        ('audioserver','object_r:vendor_configs_file','file','open read')])
    require(all(checks.values()), 'Unexpected denial '+str(checks))
    return checks


if __name__=='__main__':
    _,_,overlay=gen.inputs()
    print(json.dumps(dict(fstab=fstab(),audio=audio(overlay),physical_policy_vectors=policy()),indent=2))
