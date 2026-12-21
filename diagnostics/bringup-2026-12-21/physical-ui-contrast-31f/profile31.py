"""#31f manual observation. Only the graphics volume changes from #31e."""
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
COMPILE31 = '145ba58b5df1ed951adc43ae1cb7039c1e118bdd514c249c81b459d54c0d0f44'
ELF31 = 'cb12c528a220c97c77d664c1a686927432482fa7a9921a3ed506bb216c13b3f4'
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
ref = _load('observation31e',OBS_DIR/'profile31.py','7e75a27c4a2b74fcc77ee6df855358d1773719d38986394ab3098b6607ae7371')
mode = ref.mode
need,read,pack,volumes=ref.need,ref.read,ref.pack,ref.volumes
MANIFEST31='0342ff26b0035ac28fd9e148d71bc72e17dbd622ce76f9f234b54a8a11c81321'
BUNDLE_SHA,BUNDLE_BYTES='374de212386290c553583cf08c890a1cdcd51ade483b822cfed052822ea49229',3196899328
HEADER='28f945f69682fd78c069a20e125215c5ffe80bac98ff95695b2a964b853e4146'
GFX=HERE/'graphics-01'
CHANGES={
    "scope": "CPH2205 #31f. Manual observation, setup text and compositor fill.",
    "elf_sha256": "cb12c528a220c97c77d664c1a686927432482fa7a9921a3ed506bb216c13b3f4",
    "elf_bytes": 2288416,
    "manifest_sha256": "0342ff26b0035ac28fd9e148d71bc72e17dbd622ce76f9f234b54a8a11c81321",
    "provisional_bundle_sha256": "374de212386290c553583cf08c890a1cdcd51ade483b822cfed052822ea49229",
    "provisional_bundle_bytes": 3196899328,
    "graphics_evidence_sha256": "e93b5ca2b5fb603a672f9ae0847441625f5a86cc11700654e60716783ae6830f",
    "composer_sha256": "2ae72131bfad9c4900cb16f480a82e7e8d3865a0a04b472d01afdebe5a0c7ad9",
    "rro_sha256": "0985f1c6e2e1ce271cbb59a3bfac995426611075219433d0021d15b757526815",
    "immediate_parent_sha256": "faa0fb3ece1586c2d5bd9d21ab6c445047f829a1b42e5649483f85f7993e0168",
    "immediate_parent_binary_sha256": "fdd69dfbafb712e2f320870ae8ae89bff9af2fad94283fd8815484b90f369d10",
    "graphics_changed_sources": [
        "volume_pins.h"
    ]
}
GPU=json.loads(read(GFX/'verification.json',CHANGES['graphics_evidence_sha256']),object_pairs_hook=pack.unique_keys)
need(GPU['verified'] and GPU['physical_execution'] is False and
     GPU['composer_sha256']==CHANGES['composer_sha256'] and GPU['rro_sha256']==CHANGES['rro_sha256']
     and GPU['graphics_delta_from_31e']==['bin/hw/android.hardware.graphics.composer3-service.ranchu',
                                            'overlay/BloodRoseGoogle.apk'], 'Wrong graphics input')

def __getattr__(name):
    if name.startswith('_'):
        raise AttributeError(name)
    return getattr(ref,name)

def validate_meta(compiled,original):
    expected=original|CHANGES|dict(pinned_source_sha256=original['pinned_source_sha256']|{'volume_pins.h':HEADER})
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
    need(before.keys()==after.keys() and [k for k in before if before[k]!=after[k]]==['volume_pins.h']
         and pack.sha(after['volume_pins.h'])==HEADER,'Unexpected source delta')

def launcher(number,compile_sha,manifest_sha):
    need((number,compile_sha,manifest_sha)==(31,COMPILE31,MANIFEST31),'Expected #31f')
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
                 b'BRINPUT/2',b'ft3518=',b'BRTCH/2',b'BRCAD/1 BEGIN',b'br-screen-report',b'vendor/usr',
                 b'/system/bin/init',b'/sys/kernel/bloodrose_input_status',ref.POLICY31_SHA.encode(),BUNDLE_SHA.encode(),
                 ref.BRD,*(s.encode() for s in (*ref.adapter.COPIES.values(),*ref.adapter.CLIENT_FILES.values(),ref.route.NEW))))
         and not any(i in raw for i in (b'physical-observation-deadline',b'physical-supervisor-clock',b'cmd input ',
                 b'cmd battery ',b'br-input-report',b'BRINPUT/1',b'service uncrypt',b'service setup-bcb',b'BRDISPLAY/2 BEGIN kernel=29')), 'Wrong manual binary')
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
