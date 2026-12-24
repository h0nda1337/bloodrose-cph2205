"""#31q. Add the PowerVR boot path and bounded HWC status to the original UI."""
import json,sys,re,subprocess
from pathlib import Path
from hashlib import sha256
from unittest.mock import patch
HERE=Path(__file__).resolve().parent
ROOT=HERE.parent
PRE=ROOT/'physical-ui-sim-31g'
OUT=HERE/'launcher-01'
GFX=HERE/'graphics-02'
GFX_PIN='38b7577105b85c12533e79880509982bfb6c830b7d789d2d2a3705485f77beb4'
PRE_PIN='52f832b6aadb9904d6f08f731c5fab5b82112af9c84976adaa34efaa79b9c9fa'
PRE_ELF='8d596b9071b8202de74a6fe6e78ecceb0753603fedf0d0b5dbd7d466860f3e6d'
FLAGS='15008fda7402c1cc6096db42a397f0a263d74e3f9cee81bd474c7b7b97ebda78'
POWER='dfc20f7b31539d28a1c5c05c48df0bff75227c1840cb4babda0b0827b9753426'
def pinned(p,h):
    raw=p.read_bytes()
    if sha256(raw).hexdigest()!=h: raise ValueError(p.name)
    return raw
pinned(PRE/'build_contrast.py','7c4651ff1cae0ea826fcc3c4dce9e0b37523976779a1eb208b2efc774bcd2475')
pinned(HERE/'gpu_flags.py',FLAGS)
import gpu_flags
sys.path.insert(0,str(PRE))
import build_contrast as pre
from build_contrast import base,digest,observer,need
from source_delta import ASSET,OBS,once
C='handoff/ram14/physical_ram14.c'
MAIN='handoff/ram14/physical_main.h'
HDR='handoff/ram14/power_gpu.h'
CHANGED=sorted([C,MAIN,OBS,HDR,ASSET,'volume_pins.h'])
def status_rc(data):
    prefix=b'static const unsigned char asset_7[] = {\n'
    need(data.count(prefix)==1,'RC count')
    start=data.index(prefix)+len(prefix)
    end=data.index(b'};',start)
    before=bytes(int(v,16) for v in re.findall(rb'0x([a-f0-9]{2})',data[start:end]))
    old=observer.flags.service()
    need(before.endswith(old) and digest(before[:-len(old)])=='f1f709d6a7271a5d2995ad86ab54c5b44a734e1664f3df6167b837e4943027e1','unchanged setup')
    after=before[:-len(old)]+gpu_flags.service()
    body=b''.join(('    '+', '.join('0x%02x'%b for b in after[i:i+20])+',\n').encode()
                  for i in range(0,len(after),20))
    return once(data[:start]+body+data[end:],digest(before).encode(),digest(after).encode())
def derive(src,volumes):
    out=dict(src)
    out['volume_pins.h']=base.ui.pins_header(volumes).encode('ascii')
    out[ASSET]=status_rc(src[ASSET])
    out[HDR]=pinned(HERE/'power_gpu.h',POWER)
    out[MAIN]=once(src[MAIN],b'    if (br_rootfs_budget() || runtime_rootfs_capacity())',
        b'    if (br_gpu_start())\n        runtime_poweroff("physical-powervr-start", errno);\n'
        b'    if (br_rootfs_budget() || runtime_rootfs_capacity())')
    head=once(src[C],b'#include "physical_simpledrm.h"',b'#include "physical_simpledrm.h"\n#include "power_gpu.h"')
    head=once(head,b'''        physical_lk_card(&number) ||
        !lstat("/sys/class/drm/card1", &node) || errno != ENOENT ||
        !lstat("/sys/class/drm/renderD128", &node) || errno != ENOENT)''',b'''        physical_lk_card(&number))''')
    bind=b'        {{3, "etc/fstab.bloodrose_virt", "vendor/etc/fstab.mt6779", 1, 0}, 133, 0444},'
    context=b'    if (bootstrap_xattr("/vendor/etc/fstab.mt6779", "u:object_r:vendor_configs_file:s0")) return 107;'
    head=once(head,bind,bind+b'\n        {{3, "etc/ueventd.rc", "vendor/etc/ueventd.rc", 1, 0}, 33, 0444},')
    head=once(head,context,context+b'\n'+context.replace(b'/fstab.mt6779',b'/ueventd.rc'))
    out[C]=once(head,b'    if (!runtime_simpledrm_node())',b'    if (!runtime_simpledrm_node() && !br_gpu_devices())')
    need(src[OBS].count(b'BRINPUT/2')==3,'observer frame')
    out[OBS]=src[OBS].replace(b'BRINPUT/2',b'BRINPUT/7')
    need(sorted(k for k in out if out[k]!=src.get(k))==CHANGED,'source delta')
    return out
def check_elf(elf,ctrl,volumes):
    raw=elf.read_bytes()
    meta=subprocess.check_output(['readelf','-Whl',elf],text=True)
    need(raw[:6]==b'\x7fELF\x02\x01' and len(raw)<4194304 and 'AArch64' in meta and
         'DYNAMIC' not in meta and 'INTERP' not in meta and base.prev.WITNESS in raw and
         base.parent.NEW in raw and observer.manual.MARK in raw and gpu_flags.service() in raw and
         not any(s in raw for s in (b'physical-observation-deadline',b'physical-supervisor-clock',b'cmd input ',
              b'service uncrypt',b'service setup-bcb',b'cmd battery ',b'BRDISPLAY/2 BEGIN kernel=29',
              b'BRINPUT/1',b'BRINPUT/2',b'br-input-report',ctrl['policy_sha256'].encode())), 'Observer ELF')
    need(all(t.encode() in raw for t in ['physical-staging','physical-post-transfer-guard',
           'physical-runtime-returned','physical-ram-batch-rejected','physical-preflight-or-disk-inventory',
           'BRDISPLAY/2 BEGIN kernel=31\n','ft3518=','BRINPUT/7 unavailable\n','BRTCH/2 unavailable\n',
           'BRCAD/1 BEGIN','vendor/usr','vendor/overlay','physical-target-rejected','client32.so','client64.so',
           'system/lib/libgui.so','system/lib64/libgui.so','start zygote','start ueventd','/br-volatile/user',
            'physical-powervr-start','/dev/dri/card0','/dev/dri/renderD128','/dev/pvr_sync','/vendor/etc/ueventd.rc',
            '/dev/br-gpu-init','fw_started=1','power_step=110','initialise=1',
           '95d7c53979b71bad89610abfb7cc69a87d145efeffad8f1c2c3f9718337ef892',
           base.POLICY_SHA,base.BUNDLE,*(v.sha for v in volumes)]),'Missing witnesses')
    return raw
def prepare():
    data,original=pre.prepare()
    with patch.multiple(base,**original):
        need(base.verify(pre.OUT,data)==(PRE_PIN,PRE_ELF,2288360),'31g')
    ctrl,flags,before,source=data
    meta=json.loads(pinned(GFX/'verification.json',GFX_PIN))
    pinned(GFX/meta['image'],meta['image_sha256'])
    volumes=base.ui.prepare_volumes(GFX/meta['image'],meta['image_sha256'])
    need([v.name for v,w in zip(volumes,before,strict=True) if v!=w]==['graphics'] and
         meta['idc_sha256']==base.IDC_SHA and meta['verified'] and len(meta['additions'])==28 and
         meta['sync_config']==meta['inventory']['etc/ueventd.rc']['sha256']=='1cc6acee95767c2fcc510e14fc5cd8740f09f171fa9ae4cf49546141532f5499' and
         (HERE/'ueventd.rc').read_bytes()==b'/dev/pvr_sync 0660 root graphics\n','graphics and sync config')
    manifest=base.ui.manifest_for(volumes)
    msha=digest((json.dumps(manifest,indent=2)+'\n').encode('ascii'))
    bundle=manifest['bundle_sha256']
    size=manifest['bundle_bytes']
    need(size==sum(v.size for v in volumes) and size<=3072*1024**2,'RAM budget')
    after=derive(source,volumes)
    def report(control,files,raw):
        d=observer.report_for(control,files,raw)
        interval=re.findall(rb'debug[.]bloodrose[.]input[.]a; sleep ([0-9]+); report ',gpu_flags.service())
        need(len(interval)==1 and interval[0]==b'26','sampling interval')
        return d|dict(scope='CPH2205 #31q. GLES with retained output rows in Android, manual GLES HWC preview.',
            immediate_parent_sha256=PRE_PIN,immediate_parent_binary_sha256=PRE_ELF,
            graphics_evidence_sha256=GFX_PIN,composer_sha256=meta['composer_sha256'],
            rro_sha256=meta['rro_sha256'],graphics_changed_sources=CHANGED,
            flags_sha256=FLAGS,power_source_sha256=POWER,hwc_statistics=True,
            display_report=d['display_report']|dict(input_protocol='BRINPUT/7'),
            input_report_source_sha256=digest(observer.delta.record().replace(b'BRINPUT/2',b'BRINPUT/7')),
            second_sample=f'{int(interval[0])} second pause after submitting A, then collect B in the same manual session')
    newdata=ctrl,flags,volumes,after
    return newdata,dict(OUT=OUT,HERE=HERE,inputs=lambda:newdata,report_for=report,
                         check_elf=check_elf,MANIFEST=msha,BUNDLE=bundle,SIZE=size)
def main():
    need(sys.argv[1:] in ([],['--verify']),'Only build or --verify')
    data,params=prepare()
    with patch.multiple(base,**params):
        print('manifest',base.MANIFEST,'bundle',base.BUNDLE,'bytes',base.SIZE,flush=True)
        result=base.verify(OUT,data) if len(sys.argv)>1 else base.build()
        print('compile',result[0],'ELF',result[1],'size',result[2],flush=True)
if __name__=='__main__':
    main()
