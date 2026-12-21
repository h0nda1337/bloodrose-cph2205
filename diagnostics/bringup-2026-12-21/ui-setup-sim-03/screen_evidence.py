"""Keep wake state, launcher resolution, focus, visible pixels and boot restarts separate.
Uses only already recorded VM output and the two earlier #31c power samples.
"""
import json, re, sys
from pathlib import Path
from hashlib import sha256
HERE=Path(__file__).resolve().parent
LAB=HERE.parent/'ranchu-ui-fill-01'
sys.path.insert(0,str(LAB))
from measure_frames import VM,DIRS,img,load,need
CONTROL=HERE.parent/'physical-kernel31-client-20261220T033715Z/verification.json'
PIN='e2700da5f6bcacaaa814260c85888c3da5b87856e6403c2a519290d921afdcdc'
ALIAS='com.motorola.launcher3/com.android.launcher3.CustomizationPanelLauncher'

def states():
    d=load(CONTROL,PIN)
    need(d['kernel_build']==31 and d['write_target']=='recovery','Wrong #31c control')
    return [{k:d['dispatch'][key][k] for k in ('awake','asleep','staying_awake','long_timeout','focus_welcome')}
            for key in ('android_a','android_b')]

def audit(n):
    d=VM/DIRS[n]
    e=load(LAB/f'events-{n}.json')
    p=load(d/'framework-events.json',e['evidence'])
    run=load(d/'run.json',p['run_sha256'])
    f=load(LAB/f'frames-{n}.json',e['frame_review_sha256'])
    raw=(d/'guest-console.log').read_bytes()
    need(sha256(raw).hexdigest()==p['console_sha256']==run['console_sha256']
        and not f['physical'] and f['runtime']==e['evidence'] and f['candidate']==p['candidate']==d.name
        and run['attached_block_drives']==0 and run['block_inventory_checked_before_cpu_start']
        and run['passed']==e['monitor_passed']==p['monitor_passed'],'Inconsistent offline result')
    rows=raw.decode('utf-8','replace').replace('\r','').split('\n')
    def where(pat):
        rx=re.compile(pat)
        return [i for i,line in enumerate(rows,1) if rx.search(line)]
    def values(pat):
        rx=re.compile(pat)
        return sorted(set(m[1] for line in rows if (m:=rx.search(line))))
    def mark(key):
        return where('^BR_VM_'+key+r'(?=\s*$|\[\s*\d+\.)')
    markers={k:r for k in ('LONG_SCREEN','TIMEOUT_FAILED','HOME_GUARD','HOME_RESOLVED',
        'HOME_READY','HOME_REQUEST','HOME_LIST_OR_WINDOW_MISSING','HOME_SKIPPED','HOME_STARTED','HOME_FAILED',
        'PAGE_GUARD','PAGE_READY','SIM_STARTED','SIM_FAILED','PAGE_SKIPPED','PAGE_DONE','HOME_DONE')
        if (r:=mark(k))}
    listed=where(r'^\s*'+re.escape(ALIAS)+r'(?:\s*|\s*\[\s*\d+.*)$')
    home_only=n in (106,108,110,112)
    captures={}
    for sha,v in f['distinct'].items():
        for tag in v['samples']:
            key='window-'+tag
            rec=p['extra_shots'][key]
            need(rec['rgb_sha256']==sha and load(d/(key+'.json'))==rec and tag not in captures,'Capture record')
            a=img(d,key,rec)
            pix=int(a.any(2).sum())
            need(pix==v['nonzero'],'Pixel count')
            captures[tag]=pix
    need(len(captures)==f['samples'] and all(r['nonblack_pixels']==captures[r['tag']] for r in e['near_black']),
         'Frame inventory mismatch')
    return dict(scope='Observations only. Timeouts, process restarts and black frames may be unrelated.',
        vm=n,guest_evidence=e['evidence'],console_sha256=p['console_sha256'],boot_completed=e['boot_completed'],
        monitor_passed=e['monitor_passed'],movie_frames=e['exact_animation_frames'],
        physical_31c_previous_welcome_only=states(),physical_31c_evidence=PIN,
        screen_timeout_ms=[int(v) for v in values(r'\bmScreenOffTimeoutSetting=(\d+)')],
        observed_wakefulness=values(r'\bmWakefulness=(\w+)'),last_sleep_reasons=values(r'\bmLastSleepReason=(\w+)'),
        marker_lines=markers,alias_output_lines=listed,launcher_listed_observed=bool(listed or mark('HOME_RESOLVED')) if home_only else None,
        windows_and_list_confirmed=bool(mark('HOME_READY')) if home_only else None,
        home_command_marker=bool(mark('HOME_REQUEST')) if n in (108,110,112) else None,
        home_command_returned_ok=bool(mark('HOME_STARTED')) if home_only else None,
        launcher_resumed_lines=where(r'topResumedActivity=.* u0 com[.]motorola[.]launcher3/'),
        launcher_focus_lines=where(r'mCurrentFocus=.* u0 com[.]motorola[.]launcher3/'),
        sim_resumed_lines=where(r'topResumedActivity=.* u0 com[.]ape[.]setupwizard/.*MotoSimCardGraphicActivity'),
        bootanim_initializations=where(r"init: starting service 'bootanim'"),
        zygote_killed=where(r"init: Service 'zygote' .*received signal 9"),
        fatal_system_server_lines=where(r'Fatal signal .*pid [0-9]+ [(]system_server[)]'),
        systemui_anr_lines=where(r'ANR in com[.]android[.]systemui\b'),
        samples=len(captures),all_black=[k for k,v in captures.items() if v==0],
        nonblack_pixels=captures,screen_verified_on_phone=False)
if __name__=='__main__':
    for arg in sys.argv[1:]:
        n=int(arg)
        need(n in (106,107,108,109,110,111,112),'Wrong comparison')
        facts=audit(n)
        path=HERE/('screen-'+arg+'.json')
        doc=(json.dumps(facts,indent=2)+'\n').encode()
        if not path.exists():
            with path.open('xb') as out:out.write(doc)
        need(path.read_bytes()==doc,'Report changed')
        print(n,sha256(doc).hexdigest(),facts['screen_timeout_ms'],facts['observed_wakefulness'],
              facts['launcher_listed_observed'],facts['windows_and_list_confirmed'],
              'black',len(facts['all_black']),'of',facts['samples'],'bootanim',len(facts['bootanim_initializations']))
