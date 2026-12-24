"""Offline review of a completed trial. Observation is independent of telemetry."""
import argparse
import json
from hashlib import sha256
from statistics import median
from collections import Counter
import re
import profile31 as p
from profile31 import need, ROOT, pack

def verify(name):
    need(re.fullmatch(r'physical-kernel31-glesq-\d{8}T\d{6}Z',name),'Physical #31 directory required')
    d=ROOT/name
    need(d.resolve()==d and d.is_dir(),'Unexpected folder')
    receipts={}
    def read(path):
        src=d/path
        need(src.resolve()==src and src.is_file() and src.stat().st_size<=pack.PARTITION_SIZE,'Unexpected record')
        raw=src.read_bytes()
        receipts[path]=sha256(raw).hexdigest()
        return raw
    def load(path):
        return json.loads(read(path),object_pairs_hook=pack.unique_keys)
    initial=load('preflight.json')
    pre=load('package/fastboot-preinstall.json')
    build=load('package/build.json')
    report=load('package/pack-summary.json')
    flash=read('package/flash.log')
    raw=read('package/recovery.img')
    need(build['candidate_sha256']==report['candidate_sha256']==pre['image_sha256']==receipts['package/recovery.img']
         and receipts['package/build.json']==report['build_sha256'] and report['arm']=='gpu-31q'
         and pre['write_target']=='recovery' and pre['product']=='k79v1_64' and pre['unlocked']=='yes'
         and not pre['is_userspace'] and 0<=pre['preflight_age_seconds']<=120 and
         re.findall(rb"Writing '([^']+)'",flash)==[b'recovery'] and re.search(rb"Writing 'recovery'\s+OKAY",flash),
         'Install evidence mismatch')
    need(build['kernel_build']==31 and build['kernel_sha256']==p.IMAGE_SHA and p.dt_receipt(build)
         and build['stock_avb_properties_verified'] and build['retained_image'] and not build['oem_signature']
         and pack.sha(pack.AndroidV2(raw).components['recovery_dtbo'])==p.DT_PIN,'Unexpected kernel or DT')
    import trial31
    rec=trial31.dependencies()
    canonical,_=p.assets.read_host_preflight(d/'preflight.json')
    _,compiled,volumes=p.launcher(31,p.COMPILE31,p.MANIFEST31)
    rec._check_summary(report,build,receipts['package/build.json'],compiled)
    rec._check_image(raw,build,compiled,initial,canonical)
    stage=load('capture/staged.json')
    need(stage['passed'] and stage['staged'] and stage['verified']==stage['mounted']==5
         and stage['wire_digest']==p.BUNDLE_SHA and stage['staged_bytes']==p.BUNDLE_BYTES,'Staging')
    lines=[json.loads(row) for row in read('capture/display.jsonl').splitlines()]
    need([row['event'] for row in lines]==['begin','driver_state','handoff_complete'] and
         lines[0]['kernel_build']==31 and lines[1]['driver_verified'] and lines[2]['verified'],'Display state')
    state=re.fullmatch(r'.* ft3518=(registered|no-client|unbound|no-adapter|unknown)',lines[1]['raw'])
    need(state,'Missing FT3518 status')
    run=load('capture/run.json')
    need(run['kernel_build']==31 and run['kernel_sha256']==p.IMAGE_SHA and run['compile_sha256']==p.COMPILE31 and
         run['manifest_sha256']==p.MANIFEST31 and run['recovery_sha256']==report['candidate_sha256'] and
         run['volume_sha256']=={v.name:v.sha for v in volumes} and not run['error'] and run['staged'],'Capture')
    movies=load('capture/movies.json')['rows']
    cpu=load('capture/cpu.json')['rows']
    phases=load('capture/phases.json')
    need(len(cpu)==len(movies)==run['valid_cpu_samples'] and all(
         m['index']==c['index']==i and m['completion_ns']==c['completion_ns']
         for i,(m,c) in enumerate(zip(movies,cpu))),'Telemetry alignment')
    mov=[(b['completion_ns']-a['completion_ns'])/1e6 for a,b in zip(movies,movies[1:])
         if a['kind']==b['kind']=='match']
    post=load('post-coloros.json')
    need(post['properties']=={'ro.product.model':'CPH2205','ro.bootmode':'normal','sys.boot_completed':'1',
         'ro.build.version.ota':trial31.target.OTA} and post['model']==initial['model']=='CPH2205'
         and post['kernel']=='4.19.191+' and post['recovery_install_log_sha256']==receipts['package/flash.log'],
         'ColorOS return')
    import touch_report
    touch=load("capture/touch.json")
    if touch["status"] in ("observed","unavailable"):
        need(touch==touch_report.decode(read("capture/touch-wire.bin")),"Touch capture mismatch")
    else:
        need(touch["status"]=="missing-or-invalid","Unknown touch state")
    import gpu_report as screen_report
    dispatch=load("capture/input.json")
    if dispatch["status"] in ("observed","unavailable"):
        need(dispatch==screen_report.decode(read("capture/input-wire.bin")),"Input report mismatch")
    else:
        need(dispatch["status"]=="missing-or-invalid","Unknown input state")
    observation=load('observacion-visual.json')
    a,b=(dispatch.get('android_'+side) for side in 'ab')
    front=lambda x: bool(x and x['wizard_resumed'] and x['wizard_layer'])
    paired=bool(a and b and a['log'] and b['log'] and front(a) and front(b))
    increasing=bool(paired and b['shown']>a['shown'] and b['multi']>=a['multi'])
    proof=dict(counter_increased_while_setup_visible=increasing,
               additional_presented_floor=b['shown']-a['shown'] if increasing else None,
               additional_multi_floor=b['multi']-a['multi'] if increasing else None,
               hwui_app_acceleration_verified=False,zero_copy=False,
               mean_includes_first_initialization=True,scope='HWC3 present, not application rendering')
    return dict(device='CPH2205',variant='gpu-31q',gpu_proof=proof,kernel_build=31,preflight=initial['observed_utc'],kernel_sha256=p.IMAGE_SHA,
        recovery_sha256=build['candidate_sha256'],changed_dtbo_entries=[9],write_target='recovery',staged=stage,
        ft3518_before_android=state[1],touch=touch,dispatch=dispatch,observation=observation,software_keymint=True,data_limit_mib=768,
        samples=len(movies),movie_classification=dict(Counter(r['kind'] for r in movies)),
        movie_median_adjacent_ms=median(mov) if mov else None,copy_median_ms=phases['phases']['br_opaque_frame']['median_ms'],
        coloros_return=post,observation_deadline_s=None,automatic_return_requested=False,recovery_restored_by_host=False,partition_readback=False,evidence_sha256=receipts)

if __name__=='__main__':
    cli=argparse.ArgumentParser()
    cli.add_argument('name')
    cli.add_argument('--save',action='store_true')
    opt=cli.parse_args()
    report=verify(opt.name)
    out=ROOT/opt.name/'verification.json'
    if out.exists():
        need(json.loads(out.read_bytes())==report,'Evidence changed')
    elif opt.save:
        with out.open('x',encoding='utf8') as dest:
            json.dump(report,dest,indent=2,ensure_ascii=False)
            dest.write('\n')
    print({k:v for k,v in report.items() if k in ('device','variant','gpu_proof','ft3518_before_android','samples','write_target')})
