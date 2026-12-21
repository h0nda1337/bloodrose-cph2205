"""#31g manual observation. Only the graphics volume changes from #31e."""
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
COMPILE31 = '52f832b6aadb9904d6f08f731c5fab5b82112af9c84976adaa34efaa79b9c9fa'
ELF31 = '8d596b9071b8202de74a6fe6e78ecceb0753603fedf0d0b5dbd7d466860f3e6d'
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
MANIFEST31='e8e5fe049da343b3a3f91f9b48e501fe5d919aa89794bea71b7b84d6cf017219'
BUNDLE_SHA,BUNDLE_BYTES='f4808e4fe06317ad588b22d6da1518640373ca815504771bb06bd78ff708c5d9',3196919808
HEADER='85261d4adfbfb9a6e8c9bae8a25a139e2f5c2ce18e8293f55d18b054e45688b1'
GFX=HERE/'graphics-01'
CHANGES={
    "scope": "CPH2205 #31g. Manual observation, localized SIM page and solid opacity.",
    "elf_sha256": "8d596b9071b8202de74a6fe6e78ecceb0753603fedf0d0b5dbd7d466860f3e6d",
    "elf_bytes": 2288360,
    "manifest_sha256": "e8e5fe049da343b3a3f91f9b48e501fe5d919aa89794bea71b7b84d6cf017219",
    "provisional_bundle_sha256": "f4808e4fe06317ad588b22d6da1518640373ca815504771bb06bd78ff708c5d9",
    "provisional_bundle_bytes": 3196919808,
    "graphics_evidence_sha256": "1c445335f25d20237f1699a6b2923f58911a1021b337ff77fe3e6d7d78cec2ff",
    "composer_sha256": "7a45d7b1b2724d9bb2d7edcc5e8784d26c9e1fd91867b8701417cdfe5cfc18da",
    "rro_sha256": "e7e4576014fd22aedfd284db6d6b600eb75bb7b2cd9e548c169cc258354e98b6",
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
                                            'overlay/BloodRoseGoogle.apk','overlay/BloodRoseMoto.apk'], 'Wrong graphics input')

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
    need((number,compile_sha,manifest_sha)==(31,COMPILE31,MANIFEST31),'Expected #31g')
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
