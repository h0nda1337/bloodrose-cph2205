"""Disposable, offline CPH2205 packaging rehearsal. Only a report leaves the temporary directory."""
import argparse
from contextlib import contextmanager
import gzip
from hashlib import sha256
import json
from pathlib import Path
import re
import sys
from tempfile import TemporaryDirectory
from types import FunctionType, SimpleNamespace

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
CONTROL = ROOT/'physical-ui-preview-01/launcher-user0-01'
LAUNCHER = ROOT/'physical-ui-candidate-25/launcher-01'
POLICY = ROOT/'drm-cadence-01/policy-01/cadence.policy30'
PREFLIGHT = ROOT/'physical-kernel17-callback-compat-01/preflight.json'
KERNEL = ROOT/'kernel-build/kernel25-display-acl-dma-01'
REFERENCE = ROOT/'physical-ui-preview-01/rehearsal-user0.json'
BASE_CONFIG = '724f56e7356618243131b452838ac23d96eebfb2e31f4cf2ec00a3f9ef27c15f'
IMAGE_SHA = '91e151bdb5d3fe0ee9b937fa3104dcf5c48dc43d1e2c6fb3fdb3de16818dc430'
CONFIG_SHA = '4158e248281451256d4d12ba0cc5d63642dd425db3e803d960a75a766bf39f10'
BRD = b'brd.rd_size=32768'
COMPILE25='6e02144b357520a9aac3ae9c10f8c2005510ed6203c062b8043a5423901da8ab'
MANIFEST25='9c3c8ecca65fa7d5707ce93ac5bd7343cbdc7593844188acae865ee58987bd92'
ELF25='4c2e30b0de998cc800591bf3c0d3e3004a7be0c49daeac4e6d8e6758f721dc6c'
ASSETS_SHA='66d972264802167022b864aa24ae8790c24b8f41898bfc1367e7fcf7edcc5aea'
GRAPHICS_SHA='37f3db804e5024c357ac5595168636bd865127613818e440677adb2921dd88ec'
GRAPHICS=ROOT/'physical-ui-keymint-25/overlay'
PINS = {
    "kernel14-physical-launcher-01/prepare_assets.py": "9f93670a27d4165b7c01fa5ae169fc007604f2858bec32cea8a67bbec0abc17a",
    "kernel14-recovery-pack-01/pack_recovery.py": "4fb0439d0b6b8d05339ca535085fce8918f1175e7d2340492ffb9c24d395b7e3",
    "kernel14-recovery-pack-01/ram_kernel_profiles.py": "dc248e59159d159e583bff8846420210fa595b779be38769be2aadd710f7fd45",
    "reference-uefi/scripts/recovery_avb.py": "1b04d4c5caccefb8ff7d2905bceb44fce50355383bf23bf7fb93cf17dd88e93e",
    "reference-uefi/scripts/recovery_image.py": "83258d9c098cd0fdf3fc66e7751fef18659f429bd2a9d8412b5e6f21fe781211",
    "probe-source-v4-i2c/build_probe.py": "6c946787a22d0e042a90d40e06f5928060fea1f2d54646430fc7cd7e3cd9ece9",
    "tools/avbtool.py": "69783733ce5e198317b02a5567cc356e898c891de872f58a963e9d5c082973c6",
    "tools/install_recovery_trial.py": "457256e995bcc1650c47d0dcfd4fdaf30c69611a14f16f0bced35476dbf0f4f9",
    "probe-source-v4-kernel9-hmi04/inspect_raw_reply.py": "854e9e3dc589b40a60b6d444af38b8d7f98dec20ad983dad14cf946e53a8ea8a",
    "physical-ui-capacity-01/ui_volumes.py": "42102eb8de6195ef3e855d8ba1eb1af074fdbda82ce116f28b9228956b1de20f",
    "physical-ui-preview-01/rehearsal-user0.json": "562522d08f3332a8cd584eceb2e3a94cb39cef47748b98c486cbeac549ee36c3",
    "kernel-build/kernel25-display-acl-dma-01/verification.json": "62727ef46676f2f37e86463ed0520c30b6a2829b42659061b17897c4d26bff96",
    "physical-kernel17-callback-compat-01/preflight.json": "38108445e3b380880ceed6a747449c2614683255b148996e782376cf7dce5c16",
    "probe-source-v2/build_probe.py": "1cbdb41ef3039b57285c317f7bea490191d2ffdc027c725bf1d9257d9e230602",
    "probe-source/inspect_raw_reply.py": "dc5fba50ced4b75199f419d867a8fe56d1f19764d34b439d4c6867fc69f02917",
    "probe-source/build_probe.py": "54009cf14fceac159bcfce754a1c01f502c958e7b978382e1b40f734c33371c9"
}

def need(ok, message):
    if not ok:
        raise ValueError(message)

def read(file, expected, limit=4*1024**2):
    need(file.is_relative_to(ROOT) and file.resolve(strict=True)==file and file.is_file() and
         file.stat().st_size<=limit and isinstance(expected,str) and re.fullmatch('[a-f0-9]{64}',expected),
         'Unexpected path, size or pin for '+file.name)
    raw=file.read_bytes()
    need(len(raw)<=limit and sha256(raw).hexdigest()==expected,'Input hash mismatch for '+file.name)
    return raw

def check_inputs():
    for name,digest in PINS.items():
        read(ROOT/name,digest)

@contextmanager
def paths():
    original=sys.path[:]
    try:
        yield
    finally:
        sys.path[:]=original

check_inputs()
with paths():
    sys.path[:0]=[str(ROOT/sub) for sub in ('physical-ui-capacity-01','kernel14-physical-launcher-01',
                                          'kernel14-recovery-pack-01','tools')]
    import ui_volumes as volumes
    import prepare_assets as assets
    import pack_recovery as pack
    import ram_kernel_profiles as registry
    from install_recovery_trial import verify_ram14_preflight,verify_takeover_image
    for name in ('ui_volumes','prepare_assets','pack_recovery','ram_kernel_profiles','install_recovery_trial',
                 'recovery_image','recovery_avb','build_probe'):
        source=Path(sys.modules[name].__file__).resolve()
        need(source.relative_to(ROOT).as_posix() in PINS, 'Unexpected helper '+name)
    need(Path(sys.modules['build_probe'].__file__).resolve()==ROOT/'probe-source-v4-i2c/build_probe.py',
         'Unexpected recovery helper version')

CONTROL_REPORT=json.loads(REFERENCE.read_bytes())['variant']
PROFILE=registry.RamKernel('cph2205_kernel25_display_acl_dma',KERNEL.name,IMAGE_SHA,34720256)
BASE_TOKENS=(pack.ANDROID_RC_TOKEN,pack.TMPFS_ROOT_TOKEN)

def kernel():
    record=json.loads(read(KERNEL/'verification.json',PINS['kernel-build/kernel25-display-acl-dma-01/verification.json']))
    need(record['kernel_build']==25 and record['base_image_sha256']==registry.RAM_KERNELS[22].sha256 and
         record['base_config_sha256']==BASE_CONFIG and record['embedded_config_verified'] and
         record['unchanged_simpledrm_source_and_object'] and record['parent_artifacts_preserved'] and
         record['movie_signatures']==102 and not record['physical_execution'] and not record['packaged_recovery'],
         'Wrong kernel lineage or scope')
    for name,digest in record['parent_receipts'].items():
        read(KERNEL.parent/name,digest)
    for name,digest in record['verification_inputs'].items():
        read(KERNEL/name,digest)
    for name,metadata in record['files'].items():
        raw=read(KERNEL/name,metadata['sha256'],pack.PARTITION_SIZE)
        need(len(raw)==metadata['bytes'],'Wrong kernel file length')
    old=registry.RAM_KERNELS[22].image.parent
    for name in ('simpledrm.c','simpledrm.o'):
        read(old/name,record['files'][name]['sha256'])
    config=read(KERNEL/'candidate.config',CONFIG_SHA)
    candidate=read(old/'candidate.config',BASE_CONFIG)
    symbols=('DMABUF_HEAPS_SYSTEM','TMPFS_POSIX_ACL')
    for symbol in symbols:
        off=f'# CONFIG_{symbol} is not set\n'.encode()
        need(candidate.count(off)==1, 'No unique parent config symbol')
        candidate=candidate.replace(off,f'CONFIG_{symbol}=y\n'.encode())
    need(config==candidate and record['config_symbol_delta']=={'CONFIG_'+k:['n','y'] for k in symbols},
         'Unexpected delta from #22')
    lines=set(config.splitlines())
    for item in ('PID_NS','SECURITY_SELINUX','BLK_DEV_RAM','EXT4_FS','FS_VERITY','TMPFS','DMABUF_HEAPS_SYSTEM',
                 'TMPFS_POSIX_ACL','EXT4_FS_POSIX_ACL'):
        need(f'CONFIG_{item}=y'.encode() in lines,'Missing kernel option '+item)
    for item in record['disabled_storage_options']:
        need(not any(line.startswith(f'CONFIG_{item}='.encode()) for line in lines),'Storage driver enabled '+item)
    image=read(PROFILE.image,IMAGE_SHA,PROFILE.size)
    start=image.index(b'IKCFG_ST')+8
    need(len(image)==PROFILE.size and image[56:60]==b'ARM\x64' and b'#25 SMP ' in image and
         gzip.decompress(image[start:image.index(b'IKCFG_ED',start)])==config and
         b'bloodrose_recovery_cadence' in image, 'Wrong embedded kernel configuration')
    return record

def tokens25(header,tokens):
    need(tuple(tokens)==BASE_TOKENS, 'Only the pinned physical Android and tmpfs selectors are allowed')
    return pack.append_cmdline_tokens(header,[*tokens,BRD])

def isolated(function,**bindings):
    # Run the checked packing and validation code with a private profile table.
    # No module registry or helper implementation is changed.
    scope=function.__globals__.copy()
    scope.update(bindings)
    return FunctionType(function.__code__,scope,function.__name__,function.__defaults__,function.__closure__)

def compress_for_control(data,compresslevel,mtime):
    # The archived #22 preflight was packed on Windows with Python 3.12.
    # zlib puts the host OS in the tenth byte, even with mtime=0.
    need(compresslevel==6 and mtime==0,'Unexpected gzip parameters')
    raw=gzip.compress(data,compresslevel=compresslevel,mtime=mtime)
    need(raw[:9]==b'\x1f\x8b\x08'+bytes(6),'Unexpected gzip header')
    return raw[:9]+b'\x0a'+raw[10:]

def helper_pair(number):
    fmt=SimpleNamespace(compress=compress_for_control,decompress=gzip.decompress)
    if number==22:
        return isolated(pack.package,gzip=fmt),verify_takeover_image
    need(number==25 and 25 not in registry.RAM_KERNELS,'Unexpected kernel profile registry')
    local=dict(registry.RAM_KERNELS)
    local[25]=PROFILE
    return (isolated(pack.package,RAM_KERNELS=local,append_cmdline_tokens=tokens25,gzip=fmt),
            isolated(verify_takeover_image,RAM_KERNELS=local))

def check_candidate(report,raw,selected):
    reference=json.loads(read(CONTROL/'compile.json',CONTROL_REPORT['compile_receipt_sha256']))
    old=reference['pinned_source_sha256']
    new=report['pinned_source_sha256']
    entry='handoff/ram14/physical_entry.h'
    display='handoff/ram14/physical_handoff16.h'
    header='handoff/bootstrap_assets.generated.h'
    need(old.keys()==new.keys() and {k for k in new if old[k]!=new[k]}==
         {entry,display,header,'handoff/ram14/physical_ram14.c','volume_pins.h'},
         'Unexpected changes to launcher assets')
    prior=read(CONTROL/'source'/entry,old[entry])
    expected=prior.replace(b'build_prefix = "#22 ";',b'build_prefix = "#25 ";').replace(
        b'        {"lcm=", NULL},\n',b'        {"brd.rd_size=", "brd.rd_size=32768"},\n        {"lcm=", NULL},\n')
    handoff=read(CONTROL/'source'/display,old[display]).replace(b'BRDISPLAY/2 BEGIN kernel=22',b'BRDISPLAY/2 BEGIN kernel=25')
    need(pack.sha(expected)==new[entry] and pack.sha(handoff)==new[display],
         'Unexpected device identity or display handshake changes')
    need(report['parent_launcher_sha256']==CONTROL_REPORT['compile_receipt_sha256'] and
         report['kernel_receipt_sha256']==PINS['kernel-build/kernel25-display-acl-dma-01/verification.json']
         and report['kernel_sha256']==IMAGE_SHA and report['cmdline_required']==BRD.decode() and
         report['software_keymint'] is True and report['accounts_allowed'] is False and
         report['graphics_evidence_sha256']==GRAPHICS_SHA and report['assets_evidence_sha256']==ASSETS_SHA,
         'Unexpected candidate provenance')
    read(ROOT/'physical-ui-ram-25/physical_ram.py',report['ram_adapter_sha256'])
    gpu=json.loads(read(GRAPHICS/'verification.json',GRAPHICS_SHA))
    rc=json.loads(read(LAUNCHER.parent/'assets.json',ASSETS_SHA))
    need(rc['header_sha256']==new[header] and rc['physical_policy_sha256']==reference['policy_sha256']
         and gpu['verified'] and gpu['fsck_verified'] and gpu['disposable_data_required'] and
         gpu['offline_required'] and gpu['tmpfs_required'] and
         not (gpu['accounts_allowed'] or gpu['real_credentials_allowed'] or gpu['vm_only']) and
         gpu['composer_sha256']==reference['composer_sha256']==report['composer_sha256'] and
         gpu['bundle_sha256']==report['provisional_bundle_sha256'] and
         selected[3].path==GRAPHICS/gpu['image'] and selected[3].sha==gpu['image_sha256'],
         'Wrong graphics, RAM policy, or media profile')
    # This exact source lives inside the read-only cuttlefish graphics volume.
    label='etc/fstab.bloodrose_virt'
    binding,=(row for row in rc['required_file_bindings_from_graphics'] if row['source']==label)
    need(binding['target']=='vendor/etc/fstab.mt6779' and binding['bytes']==133 and
         binding['sha256']==gpu['inventory'][label]['sha256']=='434df688db3af8e0cde20e2f015d5fc3c918f48903b79c03101d80f061643fd3'
         and raw.count(label.encode()+b'\0')==raw.count(b'bloodrose_virt')==1 and
         b'/vendor/etc/fstab.mt6779' in raw and b'ro.boot.fstab_suffix=mt6779' in raw,
         'Unexpected fstab binding')
    need(all(key in raw for key in (b'/br-volatile/misc',b'/br-volatile/user',b'start media.swcodec',
                                     b'start vendor.keymint-default',b'start netd',b'start zygote')) and
         not any(key in raw for key in (b'ro.boot.hardware=bloodrose_virt',b'ro.hw_timeout_multiplier',b'service setup-bcb',
                                          b'service uncrypt',b'bootmedia\0')), 'Wrong bootstrap profile')

def launcher(number,compile_sha,manifest_sha):
    need(number in (22,25),'Unexpected launcher number')
    folder=LAUNCHER if number==25 else CONTROL
    report=json.loads(read(folder/'compile.json',compile_sha),object_pairs_hook=pack.unique_keys)
    meta=report['display_report']
    need(meta['kernel_build']==number and not report['physical_execution'] and
         report['policy_sha256']==CONTROL_REPORT['policy_sha256'] and
         all(meta[k]==v for k,v in dict(protocol='BRDISPLAY/2',cadence_protocol='BRCAD/1',
                                        phase_protocol='BRBLIT/1',movie_protocol='BRMOVIE/1',cpu_protocol='BRCPU/1').items()),
         'Launcher does not bind this kernel and policy')
    read(POLICY,report['policy_sha256'])
    need(report['binary']=='provisional-physical-init','Wrong entrypoint')
    raw=read(folder/report['binary'],report['elf_sha256'])
    need(len(raw)==report['elf_bytes'] and raw[:6]==b'\x7fELF\x02\x01' and raw[18:20]==b'\xb7\x00' and
         f'BRDISPLAY/2 BEGIN kernel={number}\n'.encode() in raw and
         all(word in raw for word in (b'physical-target-rejected',b'/system/bin/init',b'BRCAD/1 BEGIN',
                                     report['policy_sha256'].encode(),report['provisional_bundle_sha256'].encode())),
         'Wrong ARM64 launcher or missing physical pins')
    sources=report['pinned_source_sha256']
    for name,digest in sources.items():
        path=folder/'source'/name
        need(path.is_relative_to(folder/'source'),'Non-local launcher source')
        read(path,digest)
    if number==25:
        need((compile_sha,manifest_sha,report['elf_sha256'])==(COMPILE25,MANIFEST25,ELF25),
             'Unreviewed physical #25 launcher')
        entry=folder/'source/handoff/ram14/physical_entry.h'
        code=entry.read_bytes()
        need(b'"#25 "' in code and b'"#22 "' not in code and
             re.search(rb'\{\s*"brd\.rd_size="\s*,\s*"brd\.rd_size=32768"\s*\}',code) and BRD in raw and
             b'BRDISPLAY/2 BEGIN kernel=22\n' not in raw and b'ro.boot.hardware=bloodrose_virt' not in raw,
             'Missing exact runtime #25 and brd identity checks')
    manifest=folder/'manifest.json'
    read(manifest,manifest_sha)
    selected=volumes.load_pins(manifest,manifest_sha,folder/'compile.json',compile_sha)
    need(all(v.sha.encode() in raw for v in selected) and selected[2].name=='product' and selected[2].size==1788878848,
         'Missing full UI or binary volume pins')
    if number==25:
        check_candidate(report,raw,selected)
    return folder,report,selected

def inspect_image(raw,build,number,compiled):
    profile=PROFILE if number==25 else registry.RAM_KERNELS[22]
    need(build['candidate_sha256']==pack.sha(raw) and len(raw)==build['candidate_size_bytes']==pack.PARTITION_SIZE
         and build['kernel_build']==number and build['trial']==profile.trial and build['kernel_sha256']==profile.sha256
         and build['stock_avb_properties_verified'] and build['ramdisk_round_trip'] and build['dt_preserved']
         and build['protected_header_matches_requested'] and not build['oem_signature']
         and not build['physical_execution_verified'] and not build['retained_image'], 'Inconsistent image receipt')
    parent=pack.AndroidV2(read(pack.PARENT,pack.PARENT_SHA,pack.PARTITION_SIZE))
    expected,delta=pack.append_cmdline_tokens(parent.header,[*BASE_TOKENS]+([BRD] if number==25 else []))
    parsed=pack.AndroidV2(raw)
    need(parsed.page==parent.page==2048 and build['cmdline_delta']==delta and
         pack.protected_rebuild_header(parsed.header)==pack.protected_rebuild_header(expected) and
         not any(parsed.header[pack.EXTRA_CMDLINE]) and parsed.header[pack.PRIMARY_CMDLINE]==expected[pack.PRIMARY_CMDLINE],
         'Unexpected protected header or command line')
    parts=parsed.components
    need(all(parts[k]==parent.components[k] for k in ('dtb','recovery_dtbo','second')) and
         pack.properties(raw)==pack.properties(read(pack.STOCK,pack.STOCK_SHA,pack.PARTITION_SIZE)) and
         gzip.decompress(parts['kernel'])==read(profile.image,profile.sha256,pack.PARTITION_SIZE),
         'Changed AVB properties, inherited sections or kernel')
    with paths():
        verify_ram14_preflight(raw,json.loads(PREFLIGHT.read_bytes()))
        helper_pair(number)[1](raw,build)
    entries=pack.parse_newc(pack.inflate_ramdisk(parts['ramdisk']))
    files={e.name:(e.fields[1],pack.sha(e.data)) for e in entries}
    need(len(files)==len(entries) and list(files)==build['initramfs_entries'] and
         files['init'][1]==compiled['elf_sha256']==build['init_sha256'] and
         files['fixtures/policy.bin'][1]==compiled['policy_sha256'] and
         next(e.data for e in entries if e.name=='fixtures/self.pin')==
         f"{compiled['elf_bytes']} {compiled['elf_sha256']}\n".encode(),'Unexpected initramfs assets')
    return files

def _fixture(work,number,compile_sha,manifest_sha):
    need(work.parent==HERE and work.resolve()==work and work.name.startswith('.rehearse-'),
         'Only a temporary offline rehearsal directory is supported')
    folder,compiled,selected=launcher(number,compile_sha,manifest_sha)
    stage=work/str(number)
    stage.mkdir()
    args=SimpleNamespace(compile=folder,compile_sha256=compile_sha,policy=POLICY,host_preflight=PREFLIGHT,tmpfs_rootfs=True)
    assembled,options=assets.assemble(args,stage/'assets')
    need(options.kernel_build==number and options.verify_only and options.tmpfs_rootfs and options.android_init_rc
         and assembled['policy_sha256']==CONTROL_REPORT['policy_sha256'],'Unexpected assembly')
    build=helper_pair(number)[0](options,stage)
    raw=read(stage/'recovery.img',build['candidate_sha256'],pack.PARTITION_SIZE)
    if number==22:
        need(build['candidate_sha256']==CONTROL_REPORT['candidate_sha256'],'Historical #22 image did not reproduce')
    entries=inspect_image(raw,build,number,compiled)
    return build,entries,selected

def control(work):
    return _fixture(work,22,CONTROL_REPORT['compile_receipt_sha256'],CONTROL_REPORT['volume_manifest_sha256'])

def rehearse(compile_sha256,manifest_sha256):
    """Check a pinned #25 launcher against #22. Never output a recovery for deployment."""
    check_inputs()
    info=kernel()
    _,_,vol=launcher(25,compile_sha256,manifest_sha256)
    need(volumes.prepare_volumes(vol[3].path,vol[3].sha)==vol,'Volume content failed verification')
    with TemporaryDirectory(prefix='.rehearse-',dir=HERE) as temp:
        before,old,base=control(Path(temp))
        build,new,selected=_fixture(Path(temp),25,compile_sha256,manifest_sha256)
        changed=sorted(name for name in old if old[name]!=new.get(name))
        need(old.keys()==new.keys() and all(old[k][0]==new[k][0] for k in old) and
             changed==['fixtures/self.pin','init'] and before['inherited_sections']==build['inherited_sections'] and
             build['cmdline_delta']['tokens_added']==before['cmdline_delta']['tokens_added']+[BRD.decode()] and
             before['cmdline_delta']['before_sha256']==build['cmdline_delta']['before_sha256'],
             'Unexpected ramdisk, inherited data or cmdline change')
        need(selected==vol and all(v==base[i] for i,v in enumerate(selected) if v.name!='graphics'),
             'A non-graphics volume changed')
    check_inputs()
    need(not Path(temp).exists(),'Temporary directory was not removed')
    return dict(scope='Disposable local packaging rehearsal. Historical preflight only.',
                control_sha256=before['candidate_sha256'],kernel_build=25,kernel_sha256=IMAGE_SHA,
                kernel_receipt_sha256=PINS['kernel-build/kernel25-display-acl-dma-01/verification.json'],
                kernel_config_sha256=CONFIG_SHA,config_changes=info['config_symbol_delta'],
                compile_receipt_sha256=compile_sha256,manifest_sha256=manifest_sha256,
                bundle_sha256=volumes.bundle_digest(selected),bundle_bytes=sum(v.size for v in selected),
                policy_sha256=CONTROL_REPORT['policy_sha256'],changed_ramdisk=changed,
                cmdline_delta=build['cmdline_delta'],inherited_sections=build['inherited_sections'],
                historical_fixture_sha256=build['candidate_sha256'],partition_size_bytes=build['candidate_size_bytes'],
                stock_avb_properties_verified=True,ramdisk_round_trip=True,protected_header_matches_requested=True,
                retained_image=False,oem_signature=False,physical_execution=False)

if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--compile-sha256',required=True)
    parser.add_argument('--manifest-sha256',required=True)
    cli=parser.parse_args()
    print(json.dumps(rehearse(cli.compile_sha256,cli.manifest_sha256),indent=2))
