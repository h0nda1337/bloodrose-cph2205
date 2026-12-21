"""Count stale caption pixels on the sampled transition. Input is offline QEMU only."""
from hashlib import sha256
from pathlib import Path
import argparse,json
import numpy as np
from measure_frames import ROOT,DIRS,VM,load,img,need,report,templates,light
SEAM=2321
DUPLICATE='0014d50193dbe0332268f3ffd8a09d13d3c5c9b599880f7115644cd27a139a43'
def reference():
    old=img(VM/DIRS[103],'window-complete-60')
    clean=img(VM/DIRS[94],'window-guard-ready-60')
    a,c,previous,moved=templates()
    need(sha256(old.tobytes()).hexdigest()==DUPLICATE and not clean[SEAM:].any() and
         np.array_equal(clean[:SEAM],old[:SEAM]) and np.array_equal(clean[moved],c[moved]) and
         np.array_equal(old[previous],a[previous]),'Transition reference mismatch')
    return old,previous,moved

def compare(numbers):
    inputs=load(ROOT/'comparison-inputs.json')
    need(inputs['comparison']==[103,104] and inputs['identical_input_program'] and
         inputs['only_changed_volume']=='graphics' and inputs['shared_composer_source'] and
         inputs['shared_overlays'] and not inputs['executed_on_hardware'],'Change in controlled inputs')
    old,previous,moved=reference()
    out={}
    for n in numbers:
        rec=load(ROOT/f'frames-{n}.json')
        need(rec==report(n),'Frame metadata mismatch')
        d=VM/DIRS[n]
        proof=load(d/'framework-events.json',rec['runtime'])
        seal=load(d/'smp-check.json',proof['smp_proof'])
        key=load(d/'welcome-check.json',seal['parent_sha256'])
        need((n==105 and key['comparison_smp_sha256']==inputs['vm_seals']['104'] and key['vm_wait_only'])
            or (n in (103,104) and proof['smp_proof']==inputs['vm_seals'][str(n)]),'Wrong run')
        need(not key['physical'] and key['vm_only'] and key['max_taps']==3 and
             not key['mutates_setup_flags'] and not key['mutates_battery'],'Wrong observation scope')
        samples=[]
        for h,v in rec['distinct'].items():
            if not v['has_updated_caption']:
                continue
            x=img(d,'window-'+v['samples'][0])
            need(sha256(x.tobytes()).hexdigest()==h and np.array_equal(x[moved],old[moved]),'Template mismatch')
            before=int(np.count_nonzero((x[previous]==old[previous]).all(1)))
            same_band=np.array_equal(x[2160:SEAM],old[2160:SEAM])
            samples.append(dict(rgb=h,tags=v['samples'],identical_caption_band=same_band,
                      changed_pixels_above_seam=int((x[:SEAM]!=old[:SEAM]).any(2).sum()),
                      old_text_color_matches=before,old_text_lit=int(light(x)[previous].sum()),
                      uncovered_nonblack=int(x[SEAM:].any(2).sum())))
        out[n]=dict(evidence=rec['runtime'],monitor_ok=rec['monitor_passed'],booted=rec['boot_completed'],
                    total_captures=rec['samples'],samples_matching_moved_caption=sum(len(m['tags']) for m in samples),
                    samples_with_both=len(rec['duplicates']),transitions=samples)
    return dict(scope='Sampled VM frames only. A missing transition is inconclusive. The control also sometimes renders this frame correctly.',
                baseline_was_clean_at='VM 94 window-guard-ready-60',stale_reference='VM 103 window-complete-60',
                visible_rows=SEAM,previous_mask_pixels=int(previous.sum()),moved_mask_pixels=int(moved.sum()),runs=out)

if __name__=='__main__':
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--delayed',action='store_true')
    ap.add_argument('--save',action='store_true')
    opts=ap.parse_args()
    result=compare([103,104,105] if opts.delayed else [103,104])
    data=(json.dumps(result,indent=2)+'\n').encode()
    if opts.save:
        path=ROOT/('caption-delayed.json' if opts.delayed else 'caption-comparison.json')
        if path.exists():
            need(path.read_bytes()==data,'Results changed')
        else:
            with path.open('xb') as f:f.write(data)
    print(data.decode())
