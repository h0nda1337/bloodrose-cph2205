"""Pinned CPH2205 physical touch target. All validation is offline."""
from pathlib import Path
from hashlib import sha256
import json, re, struct, sys, gzip
from types import SimpleNamespace
sys.dont_write_bytecode=True
HERE=Path(__file__).resolve().parent
ROOT=HERE.parent
sys.path.insert(0,str(ROOT/'physical-ui-palette-25'))
if sha256((ROOT/'physical-ui-palette-25/themed.py').read_bytes()).hexdigest()!='c9343aab77d76e2ab22b02e875a797110531de1c84c3c05dc2e6b6deb8bbfbfa':
    raise ValueError('Changed parent harness')
import themed as parent
base=parent.kit
pack=base.pack
registry=base.registry
need,read,paths,isolated=base.need,base.read,base.paths,base.isolated
PINS,PREFLIGHT,BRD,CONTROL_POLICY,BASE_TOKENS=base.PINS,base.PREFLIGHT,base.BRD,base.POLICY,base.BASE_TOKENS
assets,verify_ram14_preflight=base.assets,base.verify_ram14_preflight
read(HERE/'client_volumes.py','1e5011f8360a3b1ccfbfd3fc9be196ab554e980372932928421f8745939f537c')
from client_volumes import ui as volumes, route, adapter
KERNEL=ROOT/'kernel-build/kernel31-ft3518-01'
DT=ROOT/'kernel-reference/cph2205-ft3518-touch-dt-04'
FT=ROOT/'kernel-reference/cph2205-ft3518-touch-08'
LAUNCHER=HERE/'launcher-01'
POLICY=ROOT/'physical-ui-touch-30/policy-01/status.policy30'
POLICY31_SHA='422f6d1ed289a803c608a037f36e677955133d1c8aea41143a6a69afdf6dc403'
POLICY_RECEIPT='88760a7c68f117ca52fc6a2826b7d0cceecffce478b6ffb1dde5189a16965e17'
GRAPHICS_SHA='2ab5e0f0ced22d6f0bd2b71ae0f59698c46c2d9f3e9d8fb1c84842261e7f5fe8'
PREVIOUS=ROOT/'physical-ui-touch-29/launcher-01'
MANIFEST31='81fe0efc90e6a5947ae8a9101f4b135fa4a0ae4c8f7eec0a79dc3ebf85c51583'
BUNDLE_SHA,BUNDLE_BYTES='db00693b5074c67663117e38a3fd37d38758d57cfcc41171cd77f38289adde4d',3196895232
IMAGE_SHA='7afdddeff0f14502d0bbde72d0d69a5df169c50d44535ff62506b27f9a76ab1e'
KRECEIPT='cb540e8ecc5656091c352ff97d6b7feb0466fee47e9b3bf309ab3cb6dcfbea0c'
DT_RECEIPT='29b0119e72b8e8e9d7950490efdb4b45297aef86594d8faac53fc818dffffad6'
DT_SHA='a76921374626cf43cbb7aa98bbcc6b0ec6fbbe1c5eb753d0df6d480c8ee4586d'
DRIVER_SHA='f43f133a90a56992521767e8002ee45808c345b897297ace1aa7295dbd1648d7'
PROFILE=registry.RamKernel('cph2205_kernel31_ft3518',KERNEL.name,IMAGE_SHA,34720256)
COMPILE31='4cc5e6e6db0dfb8051c77f70204febf9618082c71b54b5cc348d04c63da74f10'
ELF31='737ccb0b66385ffd204b781c318b0c9196950ae77ba0670e7afeedc879cab75f'

def records(raw):
    magic,total,hs,es,count,entries,page,ver=struct.unpack_from('>8I',raw)
    need((magic,total,hs,es,count,entries,ver)==(0xd7b7ab1e,len(raw),32,32,10,32,0),'DT header')
    rows=[]
    end=352
    for i in range(10):
        length,pos,*meta=struct.unpack_from('>8I',raw,32+32*i)
        need(end<=pos and 40<=length and pos+length<=total and not any(raw[end:pos]),'DT offsets')
        end=pos+length
        body=raw[pos:end]
        need(body[:4]==b'\xd0\x0d\xfe\xed','DT magic')
        rows.append((meta,body))
    need(not any(raw[end:]),'DT trailer')
    return page,rows

def table(original):
    evidence=json.loads(read(DT/'verification.json',DT_RECEIPT))
    raw=read(DT/'recovery-dtbo.table',DT_SHA)
    need(pack.sha(original)==evidence['parent_recovery_dtbo_sha256'] and
         evidence['recovery_dtbo_sha256']==DT_SHA and evidence['pin_review']['gt1151']=='disabled' and
         evidence['pin_review']['enabled']==['/soc/i2c0@11007000/Focaltech@38'],'DT mismatch')
    page,old=records(original)
    p,new=records(raw)
    need(p==page and old[:9]==new[:9] and old[9][0]==new[9][0] and old[9][1]!=new[9][1] and
         new[9][1]==read(DT/'DT04-overlay-09-ft3518-touch.dtbo',evidence['overlay_sha256']) and
         b'bloodrose,cph2205-ft3518-touch\0' in new[9][1],'Unexpected DT variant')
    return raw

def check_inputs():
    base.check_inputs()
    read(FT/'verification.json','0d312f99227b80f49d1154a82f6dce375502e863acb98f04178e8db090542cb7')
    read(FT/'ft3518_touch.c',DRIVER_SHA)
    body=pack.AndroidV2(read(pack.PARENT,pack.PARENT_SHA,pack.PARTITION_SIZE))
    need(pack.sha(body.components['dtb'])==json.loads(read(DT/'verification.json',DT_RECEIPT))['dtb_table_sha256'],
         'Parent DTB changed')
    table(body.components['recovery_dtbo'])

def kernel():
    report=json.loads(read(KERNEL/'verification.json',KRECEIPT))
    need(report['kernel_build']==31 and report['embedded_config_verified'] and
         not report['unchanged_simpledrm_source_and_object'] and report['unchanged_scanout_code'] and
         report['touch_diagnostic_offset']==2720 and report['touch_snapshot_bytes']==64 and report['input_offset']==2784 and report['input_bytes']==32 and report['base_image_sha256']==base.IMAGE_SHA and
         report['parent_artifacts_preserved'] and report['movie_signatures']==102 and not report['config_symbol_delta']
         and report['files']['ft3518_touch.c']['sha256']==DRIVER_SHA and
         report['files']['candidate.config']['sha256']==base.CONFIG_SHA,'Kernel receipt')
    for path,pin in report['verification_inputs'].items():
        read(KERNEL/path,pin)
    for path,row in report['files'].items():
        need(len(read(KERNEL/path,row['sha256'],pack.PARTITION_SIZE))==row['bytes'],'Wrong output '+path)
    image=read(PROFILE.image,IMAGE_SHA,PROFILE.size)
    start=image.index(b'IKCFG_ST')+8
    need(image[56:60]==b'ARM\x64' and b'#31 SMP ' in image and b'bloodrose_input_status' in image and b'BR_FT3518' in image and
         b'bloodrose,cph2205-ft3518-touch\0' in image and len(image)==PROFILE.size and
         gzip.decompress(image[start:image.index(b'IKCFG_ED',start)])==read(base.KERNEL/'candidate.config',base.CONFIG_SHA),
         'Wrong embedded profile')
    return report

def launcher(number,compile_sha,manifest_sha):
    need((number,compile_sha,manifest_sha)==(31,COMPILE31,MANIFEST31),'Only #31')
    compiled=json.loads(read(LAUNCHER/'compile.json',COMPILE31),object_pairs_hook=pack.unique_keys)
    previous_sha='51a509b47af23a0fa56cb7a26638806455b607c3add7b54633d572e5e087ed76'
    previous=json.loads(read(PREVIOUS/'compile.json',previous_sha))
    for key in ('rro_sha256','composer_sha256','ui_flags','data_tmpfs_mib','software_keymint','accounts_allowed',
                'cmdline_required','binary','full_record_after_barrier_ms','touch_diagnostic_offset','touch_snapshot_bytes'):
        need(compiled[key]==previous[key],'Trial profile drift '+key)
    policy_change=json.loads(read(ROOT/'physical-ui-touch-30/policy-01/verification.json',POLICY_RECEIPT))
    need(policy_change['candidate_sha256']==compiled['policy_sha256']==POLICY31_SHA
         and len(read(POLICY,POLICY31_SHA))==compiled['policy_bytes']==1223222 and not policy_change['removed']
         and policy_change['baseline_sha256']==previous['policy_sha256'] and not policy_change['existing_object_permission_changes'],
         'Diagnostic policy differs')
    graphic=json.loads(read(ROOT/'physical-ui-touch-30/graphics-01/verification.json',GRAPHICS_SHA))
    need(compiled['graphics_evidence_sha256']==GRAPHICS_SHA and graphic['idc_sha256']==compiled['idc_sha256']
         and graphic['verified'] and graphic['all_prior_payloads_identical'],'Unexpected graphics changes')
    read(HERE/'touchpanel.idc',compiled['idc_sha256'])
    read(HERE/'input_record.h',compiled['input_report_source_sha256'])
    read(HERE/'input_flags.py',compiled['flags_sha256'])
    need(compiled['display_report']==dict(previous['display_report'],kernel_build=31,input_protocol='BRINPUT/1')
         and compiled['kernel_sha256']==IMAGE_SHA and compiled['kernel_receipt_sha256']==KRECEIPT
         and compiled['control_launcher_sha256']==previous_sha and compiled['input_status_offset']==2784
         and compiled['input_status_bytes']==32 and not compiled['accounts_allowed'] and compiled['software_keymint']
         and not compiled['physical_execution'] and compiled['elf_sha256']==ELF31 and
         compiled['manifest_sha256']==MANIFEST31,'Wrong #31 target')
    raw=read(LAUNCHER/compiled['binary'],ELF31)
    need(len(raw)==compiled['elf_bytes'] and raw[:6]==b'\x7fELF\x02\x01' and raw[18:20]==b'\xb7\x00'
         and all(tag in raw for tag in (b'BRDISPLAY/2 BEGIN kernel=31\n',b'ft3518=',b'BRTCH/2',BRD,
              b'physical-target-rejected',b'BRCAD/1 BEGIN',b'/system/bin/init',POLICY31_SHA.encode(),BUNDLE_SHA.encode(),
              b'BRINPUT/1', b'/sys/kernel/bloodrose_input_status',b'vendor/usr',b'br-input-report'))
         and not any(t in raw for t in (b'BRDISPLAY/2 BEGIN kernel=29',b'cmd input ',b'service uncrypt',b'service setup-bcb')),
         'Unexpected binary')
    sources=compiled['pinned_source_sha256']
    before=previous['pinned_source_sha256']
    need(before.keys()==sources.keys() and {k for k,v in sources.items() if v!=before[k]}==
         {'handoff/ram14/physical_entry.h','handoff/ram14/physical_handoff16.h','handoff/ram14/observer.h',
          'handoff/bootstrap_assets.generated.h','handoff/layout.h','handoff/transition/transition.h','volume_pins.h'},
          'Launcher delta')
    for name,pin in sources.items():
        read(LAUNCHER/'source'/name,pin)
    entry='handoff/ram14/physical_entry.h'
    old=read(PREVIOUS/'source'/entry,before[entry])
    need(old.count(b'"#29 "')==1 and old.replace(b'"#29 "',b'"#31 "')==
         read(LAUNCHER/'source'/entry,sources[entry]),'Changed runtime identity check')
    read(LAUNCHER/'manifest.json',MANIFEST31)
    earlier=ROOT/'physical-ui-route-31b/launcher-01'
    original=json.loads(read(earlier/'compile.json','d0f3af15029b2983d0ebdfd6c98e86d22af9a3c822fb8632beb9fd4a8e2be770'))
    previous_sources=original['pinned_source_sha256']
    need(compiled['private_route_proof_sha256']==route.PROOF and previous_sources.keys()==sources.keys()
         and {k for k,v in previous_sources.items() if sources[k]!=v}=={'handoff/layout.h','volume_pins.h'},
         'Changed #31b sources')
    layout='handoff/layout.h'
    need(adapter.layout(read(earlier/'source'/layout,previous_sources[layout]))==
         read(LAUNCHER/'source'/layout,sources[layout]) and
         all(s.encode() in raw for s in (*adapter.COPIES.values(),*adapter.CLIENT_FILES.values(),route.NEW)),
         'Missing or changed libgui bindings')
    selected=volumes.load_pins(LAUNCHER/'manifest.json',MANIFEST31,LAUNCHER/'compile.json',COMPILE31)
    need(volumes.bundle_digest(selected)==BUNDLE_SHA and sum(v.size for v in selected)==BUNDLE_BYTES and
         selected[-1].sha==route.NEW and selected[3].path==ROOT/"physical-ui-touch-30/graphics-01"/graphic["image"] and selected[3].sha==graphic["image_sha256"] and all(v.sha.encode() in raw for v in selected),'Wrong Android volumes')
    return LAUNCHER,compiled,selected

def review():
    check_inputs()
    kernel()
    _,_,reference=parent.review()
    folder,compiled,selected=launcher(31,COMPILE31,MANIFEST31)
    need(volumes.prepare_volumes(selected[3].path,selected[3].sha)==selected,'Changed media')
    sections={k:v for k,v in reference['inherited_sections'].items() if k!='recovery_dtbo'}
    return folder,compiled,dict(reference,kernel_sha256=IMAGE_SHA,policy_sha256=POLICY31_SHA,inherited_sections=sections)

def dt_receipt(build):
    return (build.get('dt_preserved') is False and build.get('dtb_preserved') is True and
            build.get('changed_dtbo_entries')==[9] and build.get('recovery_dtbo_sha256')==DT_SHA and
            build.get('dtbo_review_sha256')==DT_RECEIPT)

def helper_pair(number):
    from package31 import build
    need(number==31 and 31 not in registry.RAM_KERNELS,'Unexpected kernel registry')
    profiles={**registry.RAM_KERNELS,31:PROFILE}
    return build,isolated(base.verify_takeover_image,RAM_KERNELS=profiles)
