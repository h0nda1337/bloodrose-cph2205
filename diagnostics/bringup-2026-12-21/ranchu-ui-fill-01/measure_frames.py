"""Measure the RGB monitor scanouts from local QEMU. Never read the phone or edit photos."""
from pathlib import Path
from hashlib import sha256
from itertools import groupby
import numpy as np
import json,sys
ROOT=Path(__file__).resolve().parent
VM=ROOT.parent/'recovery-volume-bundle-01/handoff/ram14/framework-advance-01'
DIRS={94:'candidate-94-ram-start-page-smp',96:'candidate-96-ram-sim-page-smp',
      98:'candidate-98-ram-home-probe-smp','99b':'candidate-99b-ram-powered-page-control-smp',
      102:'candidate-102-ram-home-query-smp',103:'candidate-103-ram-acknowledge-smp',
      104:'candidate-104-ram-acknowledge-smp',105:'candidate-105-ram-dialog-wait-smp',
      106:'candidate-106-ram-home-wait-smp',107:'candidate-107-ram-sim-readable-smp',
      108:'candidate-108-ram-home-extended-smp',109:'candidate-109-ram-sim-intent-smp',
      110:'candidate-110-ram-home-screen-smp',
      111:'candidate-111-ram-sim-awake-smp',
      112:'candidate-112-ram-display-early-smp'}
PAPER=(242,230,223)
QUIET=(195,170,160)
ORANGE=(233,120,57)
def need(condition,msg):
    if not condition:
        raise ValueError(msg)
def load(f,h=None):
    raw=f.read_bytes()
    if h is not None:
        need(sha256(raw).hexdigest()==h,'Changed '+str(f))
    return json.loads(raw)
def img(folder,key,info=None):
    if info is None:
        info=load(folder/(key+'.json'))
    row=(folder/(key+'.ppm')).read_bytes()
    need(len(row)==info['size']==7776017 and row[:17]==b'P6\n1080 2400\n255\n'
         and key.rsplit('-',1)[0]=='window-'+info['trigger'] and int(key.rsplit('-',1)[1])<=info['delta']
         and sha256(row).hexdigest()==info['ppm_sha256'] and sha256(row[17:]).hexdigest()==info['rgb_sha256'],
         'Bad capture '+key)
    return np.frombuffer(row[17:],dtype=np.uint8).reshape(2400,1080,3)
def light(x):
    return (x[:,:,0]>88)&(x[:,:,1]>88)
def templates():
    base=VM/DIRS[94]
    rgb=load(ROOT/'tested.json')['frames_rgb_sha256']
    samples=[]
    for n,sha in zip(('05','20','60'),rgb,strict=True):
        k='window-after-tap-'+n
        meta=load(base/(k+'.json'))
        need(meta['rgb_sha256']==sha,'Reference changed')
        samples.append(img(base,k,meta))
    a,b,c=samples
    old=light(a)&(c[:,:,0]<50)&(c[:,:,1]<50)
    old[:2321]=False
    changed=light(c)&(a[:,:,0]<50)&(a[:,:,1]<50)
    changed[:2270]=False
    changed[2321:]=False
    need(old.sum()==1117 and changed.sum()>100 and np.array_equal(a[2321:2388],b[2321:2388])
         and np.array_equal(b[2270:2321],c[2270:2321]),'Incorrect duplicate reference')
    return a,c,old,changed
def rgb_count(x,shade):
    return int(((x[:,:,0]==shade[0])&(x[:,:,1]==shade[1])&(x[:,:,2]==shade[2])).sum())
def analyze(x,t):
    a,c,old,changed=t
    m=light(x)
    rows=m.sum(axis=1)
    bands=[]
    for key,group in groupby(range(2400),key=lambda y:rows[y]>7):
        group=list(group)
        if key and len(group)>2:
            bands.append([group[0],group[-1]])
    # Exact two distinct sets of text samples. Never classify an all-white
    # page or a tap dot as leftover text from the earlier frame.
    oldeq=int((x[old]==a[old]).all(axis=1).sum())
    neweq=int((x[changed]==c[changed]).all(axis=1).sum())
    updated=neweq==int(changed.sum())
    return dict(lit_rows=bands,nonzero=int(x.any(2).sum()),light=int(m.sum()),
                old_caption_exact=oldeq,updated_caption_exact=neweq,
                has_updated_caption=updated,duplicate_matches_reference=bool(updated and oldeq==1117),
                paper=rgb_count(x,PAPER),muted=rgb_count(x,QUIET),orange=rgb_count(x,ORANGE),
                header_paper=rgb_count(x[150:600],PAPER),body_paper=rgb_count(x[600:2200],PAPER),
                x30_y400=x[400,30].tolist(),x30_y1950=x[1950,30].tolist())
def report(num):
    d=VM/DIRS[num]
    h=lambda p:sha256(p.read_bytes()).hexdigest()
    doc=load(d/'framework-events.json')
    run=load(d/'run.json',doc['run_sha256'])
    shots=doc['extra_shots']
    need(run['qemu_exit_code']==0 and run['attached_block_drives']==0 and run['block_inventory_checked_before_cpu_start']
         and run['console_sha256']==h(d/'guest-console.log') and doc['vcpus']==4 and
         {f.stem for f in d.glob('window-*.ppm')}=={f.stem for f in d.glob('window-*.json')}==set(shots),
         'Missing or unpaired scanouts')
    t=templates()
    out={}
    for k,info in sorted(shots.items()):
        need(info==load(d/(k+'.json')),'Frame record '+k)
        if not k.startswith(('window-after-','window-complete-','window-page-','window-guard-','window-before-')):
            continue
        sha=info['rgb_sha256']
        if sha not in out:
            out[sha]=dict(analyze(img(d,k,info),t),samples=[])
        out[sha]['samples'].append(k[7:])
    snapshots=sum((v['samples'] for v in out.values()),[])
    return dict(candidate=d.name,physical=False,source='QEMU 1080x2400 RGB',runtime=h(d/'framework-events.json'),
                monitor_passed=run['passed'],boot_completed=run['framework_probe']['boot_completed_observed'],
                exact_movie_frames=(run['rgb_verification'] or {}).get('exact_distinct_movie_frames',0),
                samples=len(snapshots),updated_mask_pixels=int(t[3].sum()),previous_mask_pixels=int(t[2].sum()),
                duplicates=sorted(k for v in out.values() if v['duplicate_matches_reference'] for k in v['samples']),
                distinct=out)
if __name__=='__main__':
    need(len(sys.argv)>1,'Specify VM number(s)')
    for arg in sys.argv[1:]:
        n=int(arg) if arg.isdecimal() else arg
        r=report(n)
        p=ROOT/('frames-'+arg+'.json')
        blob=(json.dumps(r,indent=2)+'\n').encode('ascii')
        if p.exists():
            need(p.read_bytes()==blob,'Analysis changed for '+str(n))
        else:
            with p.open('xb') as f:f.write(blob)
        print(n,len(r['distinct']),'unique frames in',r['samples'],'samples. Duplicate:',r['duplicates'])
        for sig,v in r['distinct'].items():
            print(sig[:7],v['samples'][0],'paper',v['paper'],'orange',v['orange'],'previous/current',
                  v['old_caption_exact'],v['updated_caption_exact'],'lit',v['lit_rows'][:5])
