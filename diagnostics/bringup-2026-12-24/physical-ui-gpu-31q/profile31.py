"""#31q. Private, manual Android display with a verified PowerVR graphics backend."""
from pathlib import Path
from hashlib import sha256
from importlib.util import spec_from_file_location, module_from_spec
import sys, json
sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
CTRL = ROOT/'physical-ui-route-31c'
MANUAL = ROOT/'physical-ui-manual-31d'
LAUNCHER = HERE/'launcher-01'
COMPILE31 = '0782e1d63e30cb4e48986c5f2fda75dfadda9a83e08e1a373c89907cb0b6c91c'
ELF31 = 'c636d2ca5a5f031c4514e2998eb3c84d0870177687f99bf27b50648f2c0648ca'
MODE = '53a072c69f1a59a486038d27331cc80147cd83115c11d44200979e7d769f63e9'

def _load(key,path,expected):
    if path.resolve(strict=True)!=path or sha256(path.read_bytes()).hexdigest()!=expected:
        raise ValueError('Changed '+str(path))
    spec = spec_from_file_location(key,path)
    mod = module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod

OBS_DIR = ROOT/'physical-ui-observe-31e'
sys.path.insert(1,str(OBS_DIR))
ref = _load('display31g',ROOT/'physical-ui-sim-31g/profile31.py','8c3dacf3c2052de580bcf3e80ca5610f137d6e8a2047712d1afc828c02e0a03e')
need,read,pack,volumes=ref.need,ref.read,ref.pack,ref.volumes
mode=ref.mode
MANIFEST31='803324d78f1ca6a057d782380406f83208a6e4328d1ea08eb55b1f255c8121cb'
BUNDLE_SHA,BUNDLE_BYTES='334b05c28761c6f85f47f67effa29ac2dda435f804b2ecde89a6c30d94a021e4',3215302656
GFX=HERE/'graphics-02'
CHANGES={
    "scope": "CPH2205 #31q. GLES with retained output rows in Android, manual GLES HWC preview.",
    "elf_sha256": "c636d2ca5a5f031c4514e2998eb3c84d0870177687f99bf27b50648f2c0648ca",
    "elf_bytes": 2305720,
    "pinned_source_sha256": {
        "handoff/bootstrap_assets.generated.h": "f0dac04e643e16cd25a593f334c6651ee8d652e16e530936eae067ac822361ce",
        "volume_pins.h": "41269ed76990ebc613a73ae852174a4273978f65262823d59f9b7e940c124ea3",
        "handoff/ram14/physical_ram14.c": "9369110cffd9eeaa0a85b00a1e1c332b960018d9bc15ff544bb403eccf444d9a",
        "handoff/ram14/physical_main.h": "761b8995880483e1c6883ceacea573b9dd0c520ce7d916d9dcd551cdc7599799",
        "handoff/ram14/observer.h": "183d739fd9e85cdfe29dd20a6b045c1f1d29ad0f36b13f28ab7f3e44d3946014",
        "handoff/ram14/power_gpu.h": "dfc20f7b31539d28a1c5c05c48df0bff75227c1840cb4babda0b0827b9753426"
    },
    "manifest_sha256": "803324d78f1ca6a057d782380406f83208a6e4328d1ea08eb55b1f255c8121cb",
    "provisional_bundle_sha256": "334b05c28761c6f85f47f67effa29ac2dda435f804b2ecde89a6c30d94a021e4",
    "provisional_bundle_bytes": 3215302656,
    "display_report": {
        "kernel_build": 31,
        "protocol": "BRDISPLAY/2",
        "cadence_protocol": "BRCAD/1",
        "phase_protocol": "BRBLIT/1",
        "phase_source": "br_opaque_frame",
        "movie_protocol": "BRMOVIE/1",
        "cpu_protocol": "BRCPU/1",
        "touch_protocol": "BRTCH/2",
        "input_protocol": "BRINPUT/7"
    },
    "graphics_evidence_sha256": "38b7577105b85c12533e79880509982bfb6c830b7d789d2d2a3705485f77beb4",
    "composer_sha256": "977f3e82230f8a23d8e2caf03893751210fd0558506f740587f54ec695147020",
    "flags_sha256": "15008fda7402c1cc6096db42a397f0a263d74e3f9cee81bd474c7b7b97ebda78",
    "input_report_source_sha256": "dcd23176c1797bc86d141efc552b9cd7ba8d6b0ed19edec611ef7e830b284432",
    "immediate_parent_sha256": "52f832b6aadb9904d6f08f731c5fab5b82112af9c84976adaa34efaa79b9c9fa",
    "immediate_parent_binary_sha256": "8d596b9071b8202de74a6fe6e78ecceb0753603fedf0d0b5dbd7d466860f3e6d",
    "second_sample": "26 second pause after submitting A, then collect B in the same manual session",
    "graphics_changed_sources": [
        "handoff/bootstrap_assets.generated.h",
        "handoff/ram14/observer.h",
        "handoff/ram14/physical_main.h",
        "handoff/ram14/physical_ram14.c",
        "handoff/ram14/power_gpu.h",
        "volume_pins.h"
    ],
    "power_source_sha256": "dfc20f7b31539d28a1c5c05c48df0bff75227c1840cb4babda0b0827b9753426",
    "hwc_statistics": True
}
GPU=json.loads(read(GFX/'verification.json',CHANGES['graphics_evidence_sha256']),object_pairs_hook=pack.unique_keys)
need(GPU['verified'] and GPU['physical_execution'] is False and GPU['local_only'] is True
     and GPU['composer_sha256']==CHANGES['composer_sha256'] and GPU['rro_sha256']==ref.GPU['rro_sha256']
     and GPU['control_sha256']==ref.CHANGES['graphics_evidence_sha256'] and len(GPU['additions'])==28
     and len([n for n in GPU['additions'] if n.startswith('lib64/') and n.endswith('.so')])==27
     and 'etc/ueventd.rc' in GPU['additions'] and GPU['sync_config']==GPU['inventory']['etc/ueventd.rc']['sha256']
     and GPU['sync_config']=='1cc6acee95767c2fcc510e14fc5cd8740f09f171fa9ae4cf49546141532f5499'
     and read(HERE/'ueventd.rc',GPU['sync_config'])==b'/dev/pvr_sync 0660 root graphics\n'
     and GPU['inventory']['etc/ueventd.rc']['selinux']=='u:object_r:vendor_configs_file:s0'
     and GPU['inventory']['etc/ueventd.rc']['mode']=='0444'
     and GPU['changed']==sorted([GPU['primary'],'etc/init/hwc3.rc','lib64/hw','lib64','etc'])
     and GPU['inventory'][GPU['primary']]['sha256']==GPU['composer_sha256']
     and GPU['idc_sha256']==ref.GPU['idc_sha256'], 'Wrong graphics input')
def __getattr__(name):
    if name.startswith('_'):
        raise AttributeError(name)
    return getattr(ref,name)

def validate_meta(compiled,original):
    expected=original|CHANGES|dict(pinned_source_sha256=original['pinned_source_sha256']|CHANGES['pinned_source_sha256'])
    need(compiled==expected and compiled['immediate_parent_sha256']==ref.COMPILE31
         and compiled['immediate_parent_binary_sha256']==ref.ELF31 and compiled['manual_source_sha256']==MODE
         and compiled['idc_sha256']==GPU['idc_sha256'] and compiled['manual_exit'] is True
         and compiled['observation_deadline_s'] is None and compiled['return_after_telemetry'] is False
         and compiled['host_requested_reset'] is False and compiled['runtime_exit_returns_to_coloros'] is True
         and compiled['staging_limit_s']==240 and compiled['handoff_guard_s']==40
         and compiled['diagnostic_max_after_barrier_ms']==360000 and compiled['elf_sha256']==ELF31
         and all(compiled[k] is False for k in ('captures_coordinates','captures_screenshots','host_to_guest_command_channel')),
         'Invalid graphics profile')

def check_delta(before,after):
    need(after.keys()==before.keys()|{'handoff/ram14/power_gpu.h'} and
         sorted(k for k in after if after[k]!=before.get(k))==CHANGES['graphics_changed_sources']
         and all(pack.sha(after[k])==v for k,v in CHANGES['pinned_source_sha256'].items()),
         'Unexpected source delta')
def launcher(number,compile_sha,manifest_sha):
    need((number,compile_sha,manifest_sha)==(31,COMPILE31,MANIFEST31),'Expected #31q')
    folder, original, control_volumes = ref.launcher(31,ref.COMPILE31,ref.MANIFEST31)
    compiled = json.loads(read(LAUNCHER/'compile.json',COMPILE31),object_pairs_hook=pack.unique_keys)
    validate_meta(compiled,original)
    before = {k:read(folder/'source'/k,v) for k,v in original['pinned_source_sha256'].items()}
    after = {k:read(LAUNCHER/'source'/k,v) for k,v in compiled['pinned_source_sha256'].items()}
    check_delta(before,after)
    raw = read(LAUNCHER/compiled['binary'], ELF31)
    need(len(raw)==compiled['elf_bytes'] and raw[:6]==b'\x7fELF\x02\x01' and raw[18:20]==b'\xb7\x00'
         and all(i in raw for i in (mode.MARK,b'physical-target-rejected',b'physical-preflight-or-disk-inventory',
                 b'physical-post-transfer-guard',b'physical-runtime-returned',b'BRDISPLAY/2 BEGIN kernel=31\n',
                 b'BRINPUT/7',b'BloodRoseGLES:I',b'physical-powervr-start',b'/dev/dri/renderD128',b'/vendor/etc/ueventd.rc',b'/dev/pvr_sync',b'ft3518=',b'BRTCH/2',b'BRCAD/1 BEGIN',b'br-screen-report',b'vendor/usr',
                 b'/system/bin/init',b'/sys/kernel/bloodrose_input_status',ref.POLICY31_SHA.encode(),BUNDLE_SHA.encode(),
                 ref.BRD,*(s.encode() for s in (*ref.adapter.COPIES.values(),*ref.adapter.CLIENT_FILES.values(),ref.route.NEW))))
         and not any(i in raw for i in (b'physical-observation-deadline',b'physical-supervisor-clock',b'cmd input ',
                 b'cmd battery ',b'br-input-report',b'BRINPUT/1',b'BRINPUT/2',b'service uncrypt',b'service setup-bcb',b'BRDISPLAY/2 BEGIN kernel=29')), 'Wrong manual binary')
    read(LAUNCHER/'provisional-self.pin',pack.sha(f"{len(raw)} {ELF31}\n".encode()))
    selected=volumes.load_pins(LAUNCHER/'manifest.json',MANIFEST31,LAUNCHER/'compile.json',COMPILE31)
    need(len(selected)==5 and [v.name for v,w in zip(selected,control_volumes,strict=True) if v!=w]==['graphics']
         and selected[3].path==GFX/GPU['image'] and selected[3].sha==GPU['image_sha256'] and selected[3].size==GPU['size']
         and volumes.bundle_digest(selected)==BUNDLE_SHA and sum(v.size for v in selected)==BUNDLE_BYTES
         and volumes.pins_header(selected).encode('ascii')==after['volume_pins.h']
         and all(v.sha.encode() in raw for v in selected) and ref.BUNDLE_SHA.encode() not in raw,
         'Changed Android payloads')
    return LAUNCHER,compiled,selected

def review():
    _,_,reference=ref.review()
    folder,compiled,selected=launcher(31,COMPILE31,MANIFEST31)
    need(volumes.prepare_volumes(selected[3].path,selected[3].sha)==selected,'Changed Android inputs')
    return folder,compiled,reference

LAB=ROOT/'kernel-reference/mt6779-powervr-31'
DIR=LAB/'private/power-dt-01'
REVIEW='50dc3df594b64ee70d5b75a6a39c2a4ecca6a7cb6ecc3f4fe5ff1bfc0859a033'
DT_PIN='488d5e3ef548e7a4bbc7edbfe6b6dbca908277a8ad3c0df2dc3e20af7684ecb5'
SOURCE='016164801db4016b0910292a46caedb444299a5ae2ed7bcc83bcfa97eb14190e'
with ref.paths():
    board=_load('board31h',LAB/'ddk-memory31-10/board_overlay.py',SOURCE)
k=ref
checked=read
sha=pack.sha
def native_table(original):
    prior=k.table(original)
    rec=json.loads(checked(DIR/'verification.json',REVIEW))
    need(rec['builder']==SOURCE and rec['old_table']==k.DT_SHA==board.OLD_TABLE and
         rec['changed_entries']==[9] and rec['changed_properties']=={'/soc/ged/status':'disabled'} and
         rec['table']==DT_PIN and rec['base_dtb']==board.STOCK_DTB,'Wrong DT review')
    entry=checked(DIR/'entry9.dtbo',rec['overlay'])
    result=checked(DIR/'recovery-dtbo.table',DT_PIN)
    need(result==board.replace(prior,entry),'Unexpected DT change')
    oldpage,old=k.records(prior)
    page,rows=k.records(result)
    need(page==oldpage and rows[:9]==old[:9] and rows[9][0]==old[9][0] and rows[9][1]==entry,'Touch lineage')
    before=checked(DIR/'touch.dtb',rec['old_merged'])
    after=checked(DIR/'driver.dtb',rec['new_merged'])
    need(board.merged(before,after)==(rec['nodes'],rec['properties'])==(989,5296),'Merged hardware change')
    return result

def native_receipt(build):
    return (build.get('dt_preserved') is False and build.get('dtb_preserved') is True
            and build.get('changed_dtbo_entries')==[9] and build.get('recovery_dtbo_sha256')==DT_PIN
            and build.get('dtbo_review_sha256')==REVIEW)

def validate_board(image,build):
    parsed=pack.AndroidV2(image)
    old=pack.AndroidV2(checked(pack.PARENT,pack.PARENT_SHA,pack.PARTITION_SIZE))
    need(native_receipt(build) and sha(parsed.components['dtb'])==board.STOCK_DTB
         and parsed.components['dtb']==old.components['dtb'] and
         parsed.components['recovery_dtbo']==native_table(old.components['recovery_dtbo']),'DT at installation')

table=native_table
dt_receipt=native_receipt
def helper_pair(n):
    base,verify=k.helper_pair(n)
    need(n==31 and base.__globals__['DT_SHA']==board.OLD_TABLE,'Expected #31 base')
    def check(payload,build):
        verify(payload,build)
        validate_board(payload,build)
    return k.isolated(base,table=native_table,DT_SHA=DT_PIN,DT_RECEIPT=REVIEW),check

DIRECTORIES=['fixtures','lib','lib/firmware','tmp']
def gpu_assets():
    path=LAB/'private/probe-22'
    record=json.loads(read(path/'build.json','94bb57b03f3128891dcffab2eb3f65d3fbf971a3125fb9b3e781ee0b60eb70fb'),object_pairs_hook=pack.unique_keys)
    proof=json.loads(read(LAB/'private/proof-probe22/verified.json',
             '232259621f535201bcdea207149e9ce13b5fbcea100306e29de9f9030ad691c1'),object_pairs_hook=pack.unique_keys)
    need(proof['driver']['verified'] and proof['driver']['zink_stage']==12 and
         proof['driver']['module_sha256']==record['files']['pvrsrvkm.ko'] and
         record['image_sha256']==ref.IMAGE_SHA,'physical control')
    data={'fixtures/pvrsrvkm.ko':read(path/'pvrsrvkm.ko',record['files']['pvrsrvkm.ko'])}
    for rel,h in record['firmware'].items():
        need(rel in ('private/vendor/firmware/rgx.fw','private/vendor/firmware/rgx.sh'),'firmware')
        data['lib/firmware/'+Path(rel).name]=read(ROOT/'target-powervr-f72-01'/rel,h)
    need(len(data)==3 and list(map(len,[data[k] for k in sorted(data)]))==[2467905,118784,153072],'firmware sizes')
    return data

def extend(options):
    original=json.loads(read(options.asset_manifest,options.asset_manifest_sha256),object_pairs_hook=pack.unique_keys)
    need(original['empty_dirs']==['tmp'] and set(original['files'])==
        {'fixtures/self.pin','fixtures/policy.bin','host-preflight.txt'},'unexpected baseline')
    for name,data in gpu_assets().items():
        p=options.assets/name
        p.parent.mkdir(exist_ok=True,parents=True)
        with p.open('xb') as f: f.write(data)
        original['files'][name]=dict(mode='0400',sha256=sha(data))
    encoded=(json.dumps(original,indent=2)+'\n').encode('ascii')
    p=options.asset_manifest.with_name('assets-gpu.json')
    with p.open('xb') as f: f.write(encoded)
    options.asset_manifest=p
    options.asset_manifest_sha256=sha(encoded)
