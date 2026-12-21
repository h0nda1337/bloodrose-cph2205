"""Correlate sampled RAM-only QEMU screens with Android events, without inferring causality."""
import argparse, re, json
from hashlib import sha256
import numpy as np
from measure_frames import ROOT,VM,DIRS,load,img,need
SIGNS={
    'sysui_service_anr':r'ANR in com[.]android[.]systemui\b',
    'sysui_service_reason':r'Reason: executing service com[.]android[.]systemui/[.]dump[.]SystemUIAuxiliaryDumpService',
    'sysui_event_buffer_anr':r'am_anr\b.*com[.]android[.]systemui\b',
    'sysui_process_lost':r'Process com[.]android[.]systemui [(]pid [0-9]+[)] has died:',
    'sysui_restart_planned':r'Scheduling restart of crashed service com[.]android[.]systemui/',
    'welcome_lost_focus':r'Input focus has changed to null from .*setupwizard/.*[.]WelcomeActivity',
    'service_power_exception':r"java[.]lang[.]NullPointerException:.*IPowerManagerEx[.]getPowerSaveMode",
    'power_awake':r'^  mWakefulness=Awake\b',
    'power_asleep':r'^  mWakefulness=(?:Asleep|Dreaming|Dozing)\b',
    'resumed_wizard':r'topResumedActivity=.* u0 com[.](?:google[.]android|ape)[.]setupwizard/',
    'resumed_sim':r'topResumedActivity=.* u0 .*setupwizard/.*Sim(?:CardGraphic|Missing|Guide|Ready)Activity',
    'resumed_launcher':r'topResumedActivity=.* u0 com[.]motorola[.]launcher3/',
    'focused_launcher':r'mCurrentFocus=.* u0 com[.]motorola[.]launcher3/',
    'launcher_failure':r'(?:FATAL EXCEPTION.*|AndroidRuntime: Process: |am_anr\b.*|am_crash\b.*|ANR in )com[.]motorola[.]launcher3\b',
    'resumed_fallback':r'topResumedActivity=.*FallbackHome',
    'wizard_failure':r'(?:AndroidRuntime: Process: |am_anr\b.*|am_crash\b.*|ANR in )com[.](?:google[.]android|ape)[.]setupwizard\b',
    'service_death':r'Fatal signal .*pid [0-9]+ [(]system_server[)]',
    'animation_loaded':r'/product/media/bootanimation[.]zip is loaded successfully',
    'animation_playing':r'BootAnimation: Playing files = /product/media/bootanimation[.]zip/',
    'animation_shown':r'BootAnimation: BootAnimationShownTiming start time:',
    'window_probe_end':r'^BR_VM_(?:PAGE|HOME)_DONE',
}
SIGNS={k:re.compile(v) for k,v in SIGNS.items()}
TS=re.compile(r'^\[\s*([0-9]+[.][0-9]+)\]\[')
def digest(p):
    return sha256(p.read_bytes()).hexdigest()
def audit(n):
    d=VM/DIRS[n]
    metrics=load(ROOT/('frames-'+str(n)+'.json'))
    proof=load(d/'framework-events.json',metrics['runtime'])
    seal=load(d/'smp-check.json',proof['smp_proof'])
    run=load(d/'run.json',proof['run_sha256'])
    need(seal['network_adapters']==seal['disks']==0 and not seal['physical_execution']
          and not metrics['physical'] and run['qemu_exit_code']==0 and
          run['console_sha256']==digest(d/'guest-console.log') and
          metrics['monitor_passed']==run['passed'] and metrics['boot_completed']==run['framework_probe']['boot_completed_observed'],
          'Not a verified QEMU run')
    lines=(d/'guest-console.log').read_text(errors='replace').splitlines()
    events={}
    t=None
    for i,s in enumerate(lines,1):
        m=TS.match(s)
        if m:t=float(m[1])
        for key,rx in SIGNS.items():
            if rx.search(s):
                events.setdefault(key,[]).append([i,t])
    dark=[]
    for rgb,v in metrics['distinct'].items():
        if v['nonzero']>1080*240: continue
        for tag in v['samples']:
            k='window-'+tag
            meta=load(d/(k+'.json'))
            need(meta==proof['extra_shots'][k] and meta['rgb_sha256']==rgb,'Unverified sample')
            x=img(d,k,meta)
            mask=x.any(axis=2)
            need(int(mask.sum())==v['nonzero'],'Nonblack pixel count drift')
            rows=np.flatnonzero(mask.any(axis=1))
            dark.append(dict(tag=tag,rgb_sha256=rgb,trigger_line=meta['line'],delay_after_trigger_s=meta['delta'],
                      nonblack_pixels=int(mask.sum()),lit_y_bounds=[int(rows[0]),int(rows[-1])] if rows.size else None))
    verification=run.get('rgb_verification') or {}
    out=dict(scope='offline QEMU only',candidate=d.name,evidence=metrics['runtime'],
             event_unit='[console line, last preceding Linux timestamp in seconds]. Approximate, different clocks from capture delays.',
             capture_scope='UI probes with at least 90 percent pure black pixels. No assertion about intervening frames or device.',
             frame_review_sha256=digest(ROOT/('frames-'+str(n)+'.json')),
             monitor_passed=run['passed'],boot_completed=metrics['boot_completed'],
             exact_animation_frames=metrics['exact_movie_frames'],
             nested_pid_check=verification.get('nested_pid_namespace_runtime',{}).get('passed'),
             markers=events,near_black=dark)
    return out
if __name__=='__main__':
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('numbers',nargs='+')
    ap.add_argument('--save',action='store_true')
    args=ap.parse_args()
    for arg in args.numbers:
        n=int(arg) if arg.isdecimal() else arg
        result=audit(n)
        if args.save:
            p=ROOT/('events-'+str(n)+'.json')
            data=(json.dumps(result,indent=2)+'\n').encode()
            if p.exists():need(p.read_bytes()==data,'Evidence drift')
            else:
                with p.open('xb') as fh:fh.write(data)
        print(n,'boot / monitor',result['boot_completed'],result['monitor_passed'],
              'near black',[s['tag'] for s in result['near_black']],
              'observed',list(result['markers']))
