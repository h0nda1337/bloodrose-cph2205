"""VM 112. Measure visible labels separately from the illustration and startup monitor.
The all-elements test in readability.py still requires the drawing as well as the
Android boot marker. This report cannot mark either of those checks as passing.
"""
import json,re
import numpy as np
import readability as r
from screen_evidence import audit
n=112
d=r.VM/r.DIRS[n]
key='window-after-observation-20'
RGB='ecf0d38dffb23f93279f2a4142700da8623f672768d677f60b5e64876eac68b1'
PNG='a4ecb1404801eda5a6fef5b7823a1da8542cf340b0ab3378f114fd4b2829605e'
SEAL='9a64db4cd3395e6e1d4b484230bf438250192c99cc24770aae47064f40472138'
def labels(pix):
    title=r.measure(pix,(130,620),r.PAPER)
    summary=r.measure(pix,(130,700),r.QUIET)
    r.need(title['bounds'][3]<summary['bounds'][1] and min(title['bounds'][0],summary['bounds'][0])>=20
        and max(title['bounds'][2],summary['bounds'][2])<=1059,'Text bounds')
    oy,ox=np.where(r.mask(pix[1700:],r.ORANGE))
    r.need(len(oy)>10000,'Missing orange shape')
    oy+=1700
    t,b,l,h=map(int,(oy.min(),oy.max(),ox.min(),ox.max()))
    r.need(0<l<500 and t>2000 and b<2399 and h-l>=150 and b-t>=80,'Bottom button')
    skip=r.measure(pix[t:b+1,l:h+1],(12,b+1-t-12),r.INK,r.ORANGE)
    skip['bounds']=[v+(l if i%2==0 else t) for i,v in enumerate(skip['bounds'])]
    head=pix[80:title['bounds'][1]]
    body=pix[summary['bounds'][3]+1:t]
    blue=(body[:,:,2].astype(int)-body[:,:,0]>45)&(body[:,:,1]>60)
    return dict(labels=dict(title=title,summary=summary,skip=skip),
        button_bounds=[l,t,h,b],button_fill_pixels=int(len(ox)),
        blue_pixels_between_text_and_button=int(blue.sum()),original_illustration_detected=bool(blue.sum()>6000),
        orange_pixels_above_title=int(r.mask(head,r.ORANGE).sum()),
        blue_icon_pixels=int(r.mask(head,(0,101,141)).sum()))
def report():
    screen=r.load(r.HERE/'screen-112.json')
    r.need(screen==audit(n),'Mismatch in independent frame inventory')
    summary=r.load(d/'framework-events.json',screen['guest_evidence'])
    run=r.load(d/'run.json',summary['run_sha256'])
    proof=r.load(d/'smp-check.json',SEAL)
    sim=r.load(d/'start-events.json')
    txt=(d/'guest-console.log').read_text(errors='replace')
    prop=bool(re.search(r'init: processing action [(]sys.boot_completed=1[)] from [(]/bloodrose/storage[.]rc:',txt))
    top=bool(re.search(r'topResumedActivity=.* u0 com[.]ape[.]setupwizard/[.]activity[.]MotoSimCardGraphicActivity .* d0',txt))
    displayed=bool(re.search(r'Displayed com[.]ape[.]setupwizard/[.]activity[.]MotoSimCardGraphicActivity for user 0',txt))
    r.need(prop and top and displayed and screen['sim_resumed_lines'] and sim['launch_accepted'] and
        sim['verified_run']==screen['guest_evidence'] and sim['motorola_sim_resumed']
        and 'Awake' in screen['observed_wakefulness'] and 1800000 in screen['screen_timeout_ms']
        and proof['disks']==proof['network_adapters']==0 and not proof['physical_execution']
        and summary['smp_proof']==SEAL and run['qemu_exit_code']==0,'Missing activity or VM evidence')
    shot=summary['extra_shots'][key]
    r.need(shot['rgb_sha256']==RGB and r.digest(r.HERE.parents[2]/'outputs/BloodRose/BloodRose-VM112-SIM.png')==PNG,
           'Unexpected scanout')
    reference=r.img(d,key,shot)
    before=r.baseline()
    result=labels(reference)
    r.need([a['full_color_pixels'] for a in result['labels'].values()]==[2544,2007,218],'Wrong screen')
    same=[]
    for name,meta in summary['extra_shots'].items():
        if meta['rgb_sha256']==RGB:
            r.need(np.array_equal(r.img(d,name,meta),reference),'Frame mismatch')
            same.append(name)
    r.need(len(same)>=3,'Insufficient repeated captures')
    return dict(scope='Exact English label colors on a recorded offline VM frame. No claim of phone results or UI responsiveness.',
        rgb_sha256=RGB,png_sha256=PNG,frame=key,identical_frames=sorted(same),framework=screen['guest_evidence'],
        monitor_passed=run['passed'],boot_marker=screen['boot_completed'],init_boot_completed_property=prop,
        missing_boot_reporter=bool(re.search(r"Service 'bloodrose-framework-state' expired its timeout",txt)),
        sim_resumed=top,activity_displayed_event=displayed,
        anr_in_sim=bool(re.search(r'ANR in com[.]ape[.]setupwizard\b.*MotoSimCardGraphicActivity',txt)),
        full_page_test_passed=False,desktop_test_included=False,physical=False,
        before=before['labels'],after=result)
if __name__=='__main__':
    doc=report()
    r.save('labels-112.json',doc)
    print(doc['after'])
