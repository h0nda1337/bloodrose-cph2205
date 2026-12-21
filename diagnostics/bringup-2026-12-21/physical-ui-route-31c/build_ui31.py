"""Recovery #31: measure window focus, touch delivery and interactive state in the RAM guest."""
import json, re, subprocess, sys
from pathlib import Path
from hashlib import sha256
from tempfile import TemporaryDirectory

HERE=Path(__file__).resolve().parent
ROOT=HERE.parent
OLDER=ROOT/'physical-ui-touch-29'
PARENT=OLDER/'launcher-01'
OUT=HERE/'launcher-01'
KERNEL=ROOT/'kernel-build/kernel31-ft3518-01'
GPU=ROOT/'physical-ui-touch-30/graphics-01'
KPIN='cb540e8ecc5656091c352ff97d6b7feb0466fee47e9b3bf309ab3cb6dcfbea0c'
IMAGE='7afdddeff0f14502d0bbde72d0d69a5df169c50d44535ff62506b27f9a76ab1e'
COMPILE='51a509b47af23a0fa56cb7a26638806455b607c3add7b54633d572e5e087ed76'
ELF='4639b046d82339575c72bb3a164c254483553311bf6829456eefbe8ed788547c'
POLICY=ROOT/'physical-ui-touch-30/policy-01/status.policy30'
POLICY_SHA='422f6d1ed289a803c608a037f36e677955133d1c8aea41143a6a69afdf6dc403'
POLICY_PROOF='88760a7c68f117ca52fc6a2826b7d0cceecffce478b6ffb1dde5189a16965e17'
GPU_SHA='2ab5e0f0ced22d6f0bd2b71ae0f59698c46c2d9f3e9d8fb1c84842261e7f5fe8'
IDC_SHA='2be0200bdd2f9d2f387759088899d1436cb27a22f5b0e5ddd68268ca0483e26e'
FLAGS='afcaec9b5709b13c45e94e1d965e7017fc724a792594578e6a3cbb784919527a'
HEADER='d10a77884c8ee3e42a75f4a844eff2f0f0cb5746000a9662e108251e1c867e37'
MANIFEST='81fe0efc90e6a5947ae8a9101f4b135fa4a0ae4c8f7eec0a79dc3ebf85c51583'
BUNDLE='db00693b5074c67663117e38a3fd37d38758d57cfcc41171cd77f38289adde4d'
SIZE=3196895232
OBSERVER='handoff/ram14/observer.h'
ASSETS='handoff/bootstrap_assets.generated.h'
LAYOUT='handoff/layout.h'
TRANS='handoff/transition/transition.h'
def pin(path,expected):
    data=path.read_bytes()
    if path.resolve(strict=True)!=path or sha256(data).hexdigest()!=expected:
        raise ValueError('Changed '+str(path))
    return data
pin(OLDER/'build_ui29.py','7069f45dbbb58c69b66c51178d9e53338bf5fd1e0c66df4c817d3904a83da4b6')
pin(HERE/'input_flags.py',FLAGS)
import input_flags
sys.path.insert(0,str(OLDER))
import build_ui29 as old
from build_ui29 import require, once, digest, prev, parent
pin(HERE/'client_volumes.py','1e5011f8360a3b1ccfbfd3fc9be196ab554e980372932928421f8745939f537c')
from client_volumes import ui, route, adapter
require(old.OUT==PARENT and Path(input_flags.__file__)==HERE/'input_flags.py','Wrong import')
DELTAS={ASSETS,LAYOUT,TRANS,OBSERVER,'volume_pins.h',prev.ENTRY,prev.ANNOUNCE}

def add_service(data):
    # Replace storage.rc only. All other bootstrap assets are exact #29 bytes.
    prefix=b'static const unsigned char asset_7[] = {\n'
    start=data.index(prefix)+len(prefix)
    end=data.index(b'};',start)
    before=bytes(int(v,16) for v in re.findall(rb'0x([a-f0-9]{2})',data[start:end]))
    require(digest(before)=='f1f709d6a7271a5d2995ad86ab54c5b44a734e1664f3df6167b837e4943027e1','Unexpected RC')
    after=before+input_flags.service()
    body=b''.join(('    '+', '.join('0x%02x'%b for b in after[i:i+20])+',\n').encode()
                  for i in range(0,len(after),20))
    return once(data[:start]+body+data[end:],digest(before).encode(),digest(after).encode())

def sources(control,volumes):
    src={k:pin(PARENT/'source'/k,p) for k,p in control['pinned_source_sha256'].items()}
    src[prev.ENTRY]=once(src[prev.ENTRY],b'build_prefix = "#29 ";',b'build_prefix = "#31 ";')
    src[prev.ANNOUNCE]=once(src[prev.ANNOUNCE],b'BRDISPLAY/2 BEGIN kernel=29',b'BRDISPLAY/2 BEGIN kernel=31')
    src['volume_pins.h']=ui.pins_header(volumes).encode('ascii')
    src[ASSETS]=add_service(src[ASSETS])
    src[TRANS]=once(once(src[TRANS],control['policy_sha256'].encode(),POLICY_SHA.encode()),
                    b'1223078U',b'1223222U')
    src[LAYOUT]=once(src[LAYOUT],b'    {3, "lib64",',b'    {3, "usr", "vendor/usr", 0, 0},\n    {3, "lib64",')
    src[LAYOUT]=once(src[LAYOUT],b'"vendor", "vendor/bin",',b'"vendor", "vendor/usr", "vendor/bin",')
    src[LAYOUT]=adapter.layout(src[LAYOUT])
    call=b'    (void)brcad_send_until(line, deadline);'
    obs=once(src[OBSERVER],call,b'    if (!brcad_send_until(line, deadline)) br_input_send(deadline);')
    sig=b'static void br_tch_send(uint64_t deadline)'
    src[OBSERVER]=once(obs,sig,pin(HERE/'input_record.h',HEADER)+b'\n'+sig)
    require({k for k,v in src.items() if digest(v)!=control['pinned_source_sha256'][k]}==DELTAS and
            b'deadline.tv_sec += 390;' in src['handoff/ram14/physical_main.h'] and
            parent.NEW in src[parent.TRANSITION] and b'BR_TCH_AFTER_NS UINT64_C(150000000000)' in src[OBSERVER],
            'Unexpected source changes or limits')
    return src

def controls():
    ctrl=json.loads(pin(PARENT/'compile.json',COMPILE))
    k=json.loads(pin(KERNEL/'verification.json',KPIN))
    require(k['kernel_build']==31 and k['files']['Image']['sha256']==IMAGE and
            k['files']['ft3518_touch.c']['sha256']=='f43f133a90a56992521767e8002ee45808c345b897297ace1aa7295dbd1648d7'
            and k['embedded_config_verified'] and k['unchanged_scanout_code'] and k['input_offset']==2784
            and k['input_bytes']==32 and not k['config_symbol_delta'] and not k['physical_execution'],'Bad kernel')
    for path,h in k['verification_inputs'].items():
        pin(KERNEL/path,h)
    for path,item in k['files'].items():
        require(len(pin(KERNEL/path,item['sha256']))==item['bytes'],'Changed kernel output')
    pol=json.loads(pin(ROOT/'physical-ui-touch-30/policy-01/verification.json',POLICY_PROOF))
    require(pol['baseline_sha256']==ctrl['policy_sha256'] and pol['candidate_sha256']==POLICY_SHA and
            not pol['removed'] and len(pol['added'])==3 and len(pin(POLICY,POLICY_SHA))==pol['bytes']==1223222
            and not pol['existing_object_permission_changes'],'Policy scope')
    gpu=json.loads(pin(GPU/'verification.json',GPU_SHA))
    pin(HERE/'touchpanel.idc',IDC_SHA)
    require(gpu['idc_sha256']==IDC_SHA and gpu['verified'] and gpu['all_prior_payloads_identical'] and
            gpu['new_entries']==['usr','usr/idc','usr/idc/touchpanel.idc'],'IDC scope')
    return ctrl,gpu

def inputs():
    ctrl,gpu=controls()
    baseline=old.inputs()
    require(old.verify(PARENT,baseline)==(COMPILE,ELF,2288040),'Unexpected launcher #29')
    volumes=ui.prepare_volumes(GPU/gpu['image'],gpu['image_sha256'])
    require([v.name for v,w in zip(volumes,baseline[2],strict=True) if v!=w]==['graphics','private-graphics'] and volumes[4].sha==route.NEW
            and ui.bundle_digest(volumes)==BUNDLE and sum(v.size for v in volumes)==SIZE
            and volumes[3].size==gpu['size'] and gpu['control_image_sha256']==baseline[2][3].sha,
            'Unexpected volumes')
    return ctrl,baseline[1],volumes,sources(ctrl,volumes)

def check_elf(elf,ctrl,volumes):
    raw=elf.read_bytes()
    meta=subprocess.check_output(['readelf','-Whl',elf],text=True)
    require(raw[:6]==b'\x7fELF\x02\x01' and len(raw)<4194304 and 'AArch64' in meta and
            'DYNAMIC' not in meta and 'INTERP' not in meta and prev.WITNESS in raw and parent.NEW in raw and
            input_flags.service() in raw and not any(t in raw for t in
            (b'BRDISPLAY/2 BEGIN kernel=29',b'cmd input ',b'service uncrypt',b'service setup-bcb',ctrl['policy_sha256'].encode())),
            'Unexpected launcher')
    require(all(t.encode() in raw for t in ['BRDISPLAY/2 BEGIN kernel=31\n','ft3518=','BRINPUT/1 unavailable\n',
            'BRTCH/2 unavailable\n','BRCAD/1 BEGIN','vendor/usr','vendor/overlay','physical-target-rejected',
            'client32.so','client64.so','system/lib/libgui.so','system/lib64/libgui.so','start zygote','start ueventd','/br-volatile/user',POLICY_SHA,BUNDLE,*(v.sha for v in volumes)]),
            'Missing witnesses')
    return raw

def report_for(ctrl,src,raw):
    return ctrl|dict(scope='CPH2205 #31c, match the guest client window registration to Cuttlefish in RAM.',
        parent_launcher_sha256=COMPILE,control_launcher_sha256=COMPILE,control_elf_sha256=ELF,
        pinned_source_sha256={n:digest(d) for n,d in src.items()},kernel_sha256=IMAGE,kernel_receipt_sha256=KPIN,
        elf_bytes=len(raw),elf_sha256=digest(raw),policy_sha256=POLICY_SHA,policy_bytes=1223222,
        physical_execution=False,physical_touch_verified=False,manifest_sha256=MANIFEST,
        provisional_bundle_sha256=BUNDLE,provisional_bundle_bytes=SIZE,
        display_report=ctrl['display_report']|dict(kernel_build=31,input_protocol='BRINPUT/1'),
        graphics_evidence_sha256=GPU_SHA,idc_sha256=IDC_SHA,flags_sha256=FLAGS,
        private_route_proof_sha256=route.PROOF, input_status_bytes=32, input_status_offset=2784,
        input_report_source_sha256=HEADER,policy_proof_sha256=POLICY_PROOF)

def verify(stage, checked):
    control, _, volumes, src = checked
    for name, data in src.items():
        pin(stage / 'source' / name, digest(data))
    raw = check_elf(stage / control['binary'], control, volumes)
    report = report_for(control, src, raw)
    receipt = (stage / 'compile.json').read_bytes()
    require(json.loads(receipt) == report, 'Unexpected launcher metadata')
    pin(stage / 'provisional-self.pin', digest(f'{len(raw)} {digest(raw)}\n'.encode()))
    ch = digest(receipt)
    require(tuple(ui.load_pins(stage / 'manifest.json', MANIFEST, stage / 'compile.json', ch)) == volumes,
            'Mismatched volume pins')
    return ch, digest(raw), len(raw)


def build():
    require(not OUT.exists() and not OUT.is_symlink(), 'Choose an unused output')
    checked = inputs()
    control, baseline, volumes, src = checked
    with TemporaryDirectory(dir=HERE) as tmp:
        stage = Path(tmp) / 'stage'
        tree = stage / 'source'
        for name, data in src.items():
            path = tree / name
            path.parent.mkdir(exist_ok=True, parents=True)
            path.write_bytes(data)
        require(ui.write_manifest(stage / 'manifest.json', volumes) == MANIFEST, 'Changed manifest')
        elf = stage / control['binary']
        subprocess.run([str(prev.ZIG), *baseline['flags'], *control['ui_flags'], '-I', prev.zig_path(tree),
                        prev.zig_path(tree / prev.SOURCE), prev.zig_path(tree / parent.TRANSITION),
                        '-o', prev.zig_path(elf)], cwd=tmp, check=True)
        raw = check_elf(elf, control, volumes)
        (stage / 'provisional-self.pin').write_bytes(f'{len(raw)} {digest(raw)}\n'.encode())
        prev.control.write(stage / 'compile.json', report_for(control, src, raw))
        result = verify(stage, checked)
        stage.rename(OUT)
    return result


if __name__ == '__main__':
    require(sys.argv[1:] in ([], ['--verify']), 'Usage: build_ui31.py [--verify]')
    ch, tag, size = verify(OUT, inputs()) if len(sys.argv) == 2 else build()
    print('compile', ch, 'manifest', MANIFEST, 'ELF', tag, 'bytes', size)
