"""Late diagnostic #31e. Chain validation through manual #31d and touch #31c."""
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
COMPILE31 = 'faa0fb3ece1586c2d5bd9d21ab6c445047f829a1b42e5649483f85f7993e0168'
ELF31 = 'fdd69dfbafb712e2f320870ae8ae89bff9af2fad94283fd8815484b90f369d10'
MODE = '53a072c69f1a59a486038d27331cc80147cd83115c11d44200979e7d769f63e9'

def _load(key,path,expected):
    if path.resolve(strict=True)!=path or sha256(path.read_bytes()).hexdigest()!=expected:
        raise ValueError('Changed '+str(path))
    spec = spec_from_file_location(key,path)
    mod = module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod

ref = _load('manual31d',MANUAL/'profile31.py','8d9aa1eb5fd3f3f12da1b493e773a96128bc9e99d838eeed1f03519b9e26b027')
mode = ref.mode
need,read,pack,volumes=ref.need,ref.read,ref.pack,ref.volumes
MANIFEST31,BUNDLE_SHA,BUNDLE_BYTES = ref.MANIFEST31,ref.BUNDLE_SHA,ref.BUNDLE_BYTES
FLAGS='bfbaa90daa4e15f668e00a26e4c75cc78235e889a376bcce2e091146e2400d77'
WAIT='8f98e920dda1eb7094381cc797fc7ff0b27914b44dc7ef90c493009f037e6171'
DELTA='a701c9a35404830a6b74830235b26d3b67413bcc25814431374361aff1afdf36'
read(HERE/'screen_flags.py',FLAGS)
read(HERE/'screen_wait.h',WAIT)
read(HERE/'source_delta.py',DELTA)
import source_delta as delta

def __getattr__(name):
    if name.startswith('_'):
        raise AttributeError(name)
    return getattr(ref,name)

def validate_meta(compiled,original):
    changed={'scope','immediate_parent_sha256','immediate_parent_binary_sha256','diagnostic_changed_sources',
             'flags_sha256','screen_wait_sha256','screen_delta_sha256','input_report_source_sha256','display_report',
             'second_sample','diagnostic_max_after_barrier_ms','captures_coordinates','captures_screenshots',
             'host_to_guest_command_channel','pinned_source_sha256','elf_bytes','elf_sha256'}
    need(compiled.keys()==original.keys() | changed and
         all(compiled[k]==v for k,v in original.items() if k not in changed) and
         compiled['immediate_parent_sha256']==ref.COMPILE31 and
         compiled['immediate_parent_binary_sha256']==ref.ELF31 and
         compiled['manual_source_sha256']==MODE and compiled['manual_exit'] is True and
         compiled['observation_deadline_s'] is None and compiled['return_after_telemetry'] is False and
         compiled['host_requested_reset'] is False and compiled['runtime_exit_returns_to_coloros'] is True and
         compiled['staging_limit_s']==240 and compiled['handoff_guard_s']==40 and
         compiled['flags_sha256']==FLAGS and compiled['screen_wait_sha256']==WAIT and
         compiled['screen_delta_sha256']==DELTA and compiled['input_report_source_sha256']==delta.digest(delta.record()) and
         compiled['display_report']==dict(original['display_report'],input_protocol='BRINPUT/2') and
         compiled['diagnostic_changed_sources']==sorted(delta.PINS) and compiled['diagnostic_max_after_barrier_ms']==360000 and
         compiled['second_sample']=='after setup_complete or bounded fallback' and
         all(compiled[k] is False for k in ('captures_coordinates','captures_screenshots','host_to_guest_command_channel')) and
         compiled['manual_changed_sources']==sorted(mode.PINS) and compiled['elf_sha256']==ELF31 and
         compiled['elf_bytes']==2288408,'Invalid observation profile')

def launcher(number,compile_sha,manifest_sha):
    need((number,compile_sha,manifest_sha)==(31,COMPILE31,MANIFEST31),'Expected #31e')
    folder, original, control_volumes = ref.launcher(31,ref.COMPILE31,MANIFEST31)
    compiled = json.loads(read(LAUNCHER/'compile.json',COMPILE31),object_pairs_hook=pack.unique_keys)
    validate_meta(compiled,original)
    before = {k:read(folder/'source'/k,v) for k,v in original['pinned_source_sha256'].items()}
    after = {k:read(LAUNCHER/'source'/k,v) for k,v in compiled['pinned_source_sha256'].items()}
    need(after==delta.changed(before),'Unexpected manual supervisor or staging delta')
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
    need(selected==control_volumes and all(v.sha.encode() in raw for v in selected),'Changed RAM payloads')
    return LAUNCHER,compiled,selected

def review():
    _,_,reference=ref.review()
    folder,compiled,selected=launcher(31,COMPILE31,MANIFEST31)
    need(volumes.prepare_volumes(selected[3].path,selected[3].sha)==selected,'Changed Android inputs')
    return folder,compiled,reference
