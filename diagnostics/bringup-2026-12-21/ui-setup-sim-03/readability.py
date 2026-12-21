"""Quantify exact label colors and the backdrop of a dialog in offline VM scanouts.
All measurements use original QEMU bytes. No phone, screenshot changes or OCR.
"""
import json,sys
from pathlib import Path
from hashlib import sha256
import numpy as np
HERE=Path(__file__).resolve().parent
LAB=HERE.parent/'ranchu-ui-fill-01'
sys.path.insert(0,str(LAB))
from measure_frames import load,need,img,DIRS,VM,PAPER,QUIET,ORANGE
BLACK=(0,0,0)
INK=(3,1,0)
def digest(p):
    return sha256(p.read_bytes()).hexdigest()

# https://www.w3.org/TR/WCAG22/#dfn-contrast-ratio and #dfn-relative-luminance
def lum(rgb):
    x=np.array(rgb,dtype=np.float64)/255
    return float(np.where(x<=0.04045,x/12.92,((x+0.055)/1.055)**2.4) @ (.2126,.7152,.0722))

def ratio(ink,bg):
    a,b=sorted((lum(ink),lum(bg)))
    return round((b+.05)/(a+.05),3)

def rgbhex(rgb):
    return '#%02X%02X%02X'%tuple(rgb)

def capture(n,tag):
    base=VM/DIRS[n]
    key='window-'+tag
    flags=load(LAB/f'events-{n}.json')
    metrics=load(LAB/f'frames-{n}.json',flags['frame_review_sha256'])
    run=load(base/'framework-events.json',flags['evidence'])
    log=load(base/'run.json',run['run_sha256'])
    seal=load(base/'smp-check.json',run['smp_proof'])
    meta=load(base/(key+'.json'))
    need(flags['boot_completed'] and not metrics['physical'] and log['qemu_exit_code']==0
        and seal['disks']==seal['network_adapters']==0 and not seal['physical_execution']
        and log['console_sha256']==digest(base/'guest-console.log')
        and meta==run['extra_shots'][key] and tag in metrics['distinct'][meta['rgb_sha256']]['samples'],
        'Unverified observation')
    return img(base,key,meta),dict(vm=n,tag=tag,rgb=meta['rgb_sha256'],evidence_sha256=flags['evidence'],
                  monitor_passed=log['passed'],sim_activity_observed=bool(flags['markers'].get('resumed_sim')))

def mask(x,col):
    return (x[:,:,0]==col[0])&(x[:,:,1]==col[1])&(x[:,:,2]==col[2])

def measure(x,span,ink,bg=None):
    a,b=span
    sy,sx=np.where(mask(x[a:b],ink))
    need(len(sy)>100,'Too few reference pixels for '+rgbhex(ink))
    sy+=a
    # On the two labels use the brightest side sample within the actual ink rows.
    # The button fill is a uniform color. Its interior is checked separately.
    if bg is None:
        samples=x[np.unique(sy)][:,[20,30,1050,1060],:]
        bg=max(np.unique(samples.reshape(-1,3),axis=0),key=lum)
    else:
        block=x[sy.min():sy.max()+1,sx.min():sx.max()+1]
        need(int(mask(block,bg).sum())>len(sx),'No surrounding button fill')
    return dict(ink=rgbhex(ink),background=rgbhex(bg),full_color_pixels=int(len(sx)),
        bounds=[int(sx.min()),int(sy.min()),int(sx.max()),int(sy.max())],contrast=ratio(ink,bg))

def dialog(n,tag):
    original,_=capture(105,'after-tap-05')
    sample,info=capture(n,tag)
    title=mask(original,PAPER)
    title[850:]=False
    need(int(title.sum())==3238,'Wrong welcome reference')
    center=sample[1050:1420,80:1000]
    dialog_light=int(((center[:,:,0]>140)&(center[:,:,1]>140)&(center[:,:,2]>140)).sum())
    need(dialog_light>25000,'Verify the dialog content')
    colors,counts=np.unique(sample[title],axis=0,return_counts=True)
    return dict(sample=info,original=rgbhex(PAPER),sampled_title_pixels=3238,
                light_pixels_in_dialog=dialog_light,title_mode=rgbhex(colors[counts.argmax()]),
                pixels_in_mode=int(counts.max()),visible_samples=int((sample[title][:,0]>15).sum()))

def baseline():
    x,info=capture(105,'after-observation-20')
    need(info['rgb']=='718286dbb0fde78a90d467f4226657b5b5e8fdfeaf661985d4c5936026dde30a'
         and info['sim_activity_observed'],'Unexpected reference')
    rows=dict(title=measure(x,(266,380),BLACK),summary=measure(x,(382,520),BLACK),
              skip=measure(x,(2300,2370),ORANGE,PAPER))
    need([v['full_color_pixels'] for v in rows.values()]==[7855,2437,163],'Control colors')
    return dict(sample=info,labels=rows,dialog=dialog(105,'after-tap-120'))

def save(name,obj):
    path=HERE/name
    b=(json.dumps(obj,indent=2)+'\n').encode('ascii')
    if path.exists():need(path.read_bytes()==b,'Record changed')
    else:
        with path.open('xb') as f:f.write(b)
    print(path.name,digest(path))

def sim_page(n,tag):
    x,info=capture(n,tag)
    need(info['sim_activity_observed'],'No record of SIM activity')
    # Locate the bottom button by its color *before* checking its glyphs.
    oy,ox=np.where(mask(x[1700:],ORANGE))
    need(len(oy)>10000,'Button fill missing')
    oy+=1700
    top,bottom,left,right=int(oy.min()),int(oy.max()),int(ox.min()),int(ox.max())
    need(0<left<500 and top>2000 and bottom<2399 and right-left>=150 and bottom-top>=80,
         'Check position of bottom action')
    button=x[top:bottom+1,left:right+1]
    # Ignore the corners by measuring the interior band only.
    skip=measure(button,(12,len(button)-12),INK,ORANGE)
    skip['bounds']=[u+(left if k%2==0 else top) for k,u in enumerate(skip['bounds'])]
    title=measure(x,(130,620),PAPER)
    summary=measure(x,(130,700),QUIET)
    need(title['bounds'][3]<summary['bounds'][1] and min(title['bounds'][0],summary['bounds'][0])>=20
         and max(title['bounds'][2],summary['bounds'][2])<=1059,'Text positions')
    body=x[summary['bounds'][3]+1:top]
    blue=(body[:,:,2].astype(int)-body[:,:,0]>45)&(body[:,:,1]>60)
    need(int(blue.sum())>6000,'Original SIM illustration not detected')
    return dict(sample=info,labels=dict(title=title,summary=summary,skip=skip),
                 button_bounds=[left,top,right,bottom],blue_pixels_between_text_and_button=int(blue.sum()),
                 orange_pixels_above_title=int(mask(x[80:title['bounds'][1]],ORANGE).sum()))
def compare(n,tag,dialog_tag=None):
    before=baseline()
    after=sim_page(n,tag)
    if dialog_tag:after['dialog']=dialog(n,dialog_tag)
    return dict(source='Offline QEMU. RGB snapshots using monitor byte checks and recorded activity.',
                scope='Only exact ink samples and background estimates on these English frames, no device claims.',
                version='sRGB relative luminance. WCAG 2.2 contrast-ratio formula.',
                before=before,after=after)
if __name__=='__main__':
    need(len(sys.argv) in (1,3,4),'Optional VM number, page tag and dialog tag')
    obj=baseline()
    save('reference-105.json',obj)
    if len(sys.argv)>1:
        n=int(sys.argv[1])
        need(n in (107,109,111,112),'Wrong VM')
        obj=compare(n,*sys.argv[2:])
        save('comparison-'+str(n)+'.json',obj)
    print(obj)
