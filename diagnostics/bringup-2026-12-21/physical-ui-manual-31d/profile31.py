"""Observe until user exit on #31d. Preserve the #31c validation and trust anchors."""
from pathlib import Path
from hashlib import sha256
from importlib.util import spec_from_file_location, module_from_spec
import sys, json
sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
CTRL = ROOT/'physical-ui-route-31c'
LAUNCHER = HERE/'launcher-01'
COMPILE31 = '344541cffd260873298570ceb56679cfc35d0e66afbcb1a02a95af7c420c1ae0'
ELF31 = '9596ad79e7f79da488511ade16919eb01090d4d48b856a22f2c9cc5be41c03c2'
MODE = '53a072c69f1a59a486038d27331cc80147cd83115c11d44200979e7d769f63e9'

def _load(key,path,expected):
    if path.resolve(strict=True)!=path or sha256(path.read_bytes()).hexdigest()!=expected:
        raise ValueError('Changed '+str(path))
    spec = spec_from_file_location(key,path)
    mod = module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod

sys.path.insert(1,str(CTRL))
ref = _load('route31c',CTRL/'profile31.py','75c1fafb817fc90943d7a331b32b4c971a880017868baafd9e70e8584fb8468b')
mode = _load('manual_mode',HERE/'manual_mode.py',MODE)
need,read,pack,volumes = ref.need,ref.read,ref.pack,ref.volumes
MANIFEST31,BUNDLE_SHA,BUNDLE_BYTES = ref.MANIFEST31,ref.BUNDLE_SHA,ref.BUNDLE_BYTES

def __getattr__(name):
    # Reuse the exact #31c kernel, package helpers, policy and device tree.
    if name.startswith('_'):
        raise AttributeError(name)
    return getattr(ref,name)

def validate_meta(compiled,original):
    changed = {'scope','immediate_parent_sha256','immediate_parent_binary_sha256','manual_source_sha256',
               'manual_exit','observation_deadline_s','staging_limit_s','handoff_guard_s',
               'runtime_exit_returns_to_coloros','return_after_telemetry','host_requested_reset',
               'manual_changed_sources','pinned_source_sha256','elf_bytes','elf_sha256'}
    need(compiled.keys()==original.keys() | changed and
         all(compiled[k]==v for k,v in original.items() if k not in changed) and
         compiled['immediate_parent_sha256']==ref.COMPILE31 and
         compiled['immediate_parent_binary_sha256']==ref.ELF31 and
         compiled['manual_source_sha256']==MODE and compiled['manual_exit'] is True and
         compiled['observation_deadline_s'] is None and compiled['return_after_telemetry'] is False and
         compiled['host_requested_reset'] is False and compiled['runtime_exit_returns_to_coloros'] is True and
         compiled['staging_limit_s']==240 and compiled['handoff_guard_s']==40 and
         compiled['manual_changed_sources']==sorted(mode.PINS) and compiled['elf_sha256']==ELF31 and
         compiled['elf_bytes']==2287536, 'Invalid manual profile')

def launcher(number,compile_sha,manifest_sha):
    need((number,compile_sha,manifest_sha)==(31,COMPILE31,MANIFEST31),'Expected #31d')
    folder, original, control_volumes = ref.launcher(31,ref.COMPILE31,MANIFEST31)
    compiled = json.loads(read(LAUNCHER/'compile.json',COMPILE31),object_pairs_hook=pack.unique_keys)
    validate_meta(compiled,original)
    before = {k:read(folder/'source'/k,v) for k,v in original['pinned_source_sha256'].items()}
    after = {k:read(LAUNCHER/'source'/k,v) for k,v in compiled['pinned_source_sha256'].items()}
    need(after==mode.manual_sources(before),'Unexpected manual supervisor or staging delta')
    raw = read(LAUNCHER/compiled['binary'], ELF31)
    need(len(raw)==compiled['elf_bytes'] and raw[:6]==b'\x7fELF\x02\x01' and raw[18:20]==b'\xb7\x00'
         and all(i in raw for i in (mode.MARK,b'physical-target-rejected',b'physical-preflight-or-disk-inventory',
                 b'physical-post-transfer-guard',b'physical-runtime-returned',b'BRDISPLAY/2 BEGIN kernel=31\n',
                 b'BRINPUT/1',b'ft3518=',b'BRTCH/2',b'BRCAD/1 BEGIN',b'br-input-report',b'vendor/usr',
                 b'/system/bin/init',b'/sys/kernel/bloodrose_input_status',ref.POLICY31_SHA.encode(),BUNDLE_SHA.encode(),
                 ref.BRD,*(s.encode() for s in (*ref.adapter.COPIES.values(),*ref.adapter.CLIENT_FILES.values(),ref.route.NEW))))
         and not any(i in raw for i in (b'physical-observation-deadline',b'physical-supervisor-clock',b'cmd input ',
                 b'service uncrypt',b'service setup-bcb',b'BRDISPLAY/2 BEGIN kernel=29')), 'Wrong manual binary')
    read(LAUNCHER/'provisional-self.pin',pack.sha(f"{len(raw)} {ELF31}\n".encode()))
    selected=volumes.load_pins(LAUNCHER/'manifest.json',MANIFEST31,LAUNCHER/'compile.json',COMPILE31)
    need(selected==control_volumes and all(v.sha.encode() in raw for v in selected),'Changed RAM payloads')
    return LAUNCHER,compiled,selected

def review():
    _,_,reference=ref.review()
    folder,compiled,selected=launcher(31,COMPILE31,MANIFEST31)
    need(volumes.prepare_volumes(selected[3].path,selected[3].sha)==selected,'Changed Android inputs')
    return folder,compiled,reference
