"""Compare observed HWC times only for matching, successive movie frames in the two VMs."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
from statistics import median
import sys
from guest import RAM, HERE, ROOT, NATIVE, CONTROL, require
sys.path.insert(0,str(ROOT/'ranchu-present-cost-01'))
import present_times
import verify_cpu

GUEST=RAM/'candidate-33-cpu-player'
BASE=RAM/'candidate-31b-present-cost-ten'
CHECK='4e004ac7bad87121d17adf0cbb045e3fd984f90c2671e809558dbf37e8b577f1'

def digest(path):
    return sha256(path.read_bytes()).hexdigest()

def read_run(folder):
    run=json.loads((folder/'run.json').read_bytes())
    data=(folder/'guest-console.log').read_bytes()
    require(run['attached_block_drives']==0 and run['block_inventory_checked_before_cpu_start']
            and run['qemu_exit_code']==0 and not run['internal_errors'] and run['passed']
            and digest(folder/'prepared.json')==run['prepared_sha256']
            and digest(folder/'offline.json')==run['offline_sha256']
            and sha256(data).hexdigest()==run['console_sha256'],'Run evidence incomplete')
    screens=run['rgb_verification']
    require(screens['passed'] and screens['panel_fit']['compared_pixels_per_frame']==2592000 and
            screens['exact_distinct_movie_frames']>=10,'Not enough full RGB matches')
    for row in screens['captures']:
        require(Path(row['capture']).name==row['capture'] and
                digest(folder/row['capture'])==row['capture_sha256'],'Capture changed')
    return run, data.decode(errors='replace')

def spans(rows):
    # Restrict this comparison to the 61 unique intro frames, which never loop.
    prev=None
    seen=set()
    result={}
    for row in rows:
        movie=row['movie']
        if movie and movie.startswith('part0/'):
            require(movie not in seen,'Repeated intro label')
            seen.add(movie)
            if (prev and row['attempt']==prev['attempt']+1 and prev['movie'] and
                    prev['movie'].startswith('part0/') and row['content_id']==prev['content_id']+1):
                dt=row['timestamps_ns']['commit_end']-prev['timestamps_ns']['commit_end']
                require(dt>0 and dt==row['durations_ns']['since_previous_commit'],'Inconsistent elapsed time')
                result[movie]=dt
        prev=row
    return result

def summarize(rows):
    first=next((r for r in rows if r['movie']=='part0/poweron_00.png'),None)
    black=next((r for r in rows if r['attempt']==1 and r['content_id']==-1),None)
    elapsed=None
    if first and first['attempt']==2 and black:
        elapsed=first['timestamps_ns']['commit_end']-black['timestamps_ns']['commit_end']
        require(elapsed>0,'Inconsistent first movie frame')
    return dict(initial_unidentified_to_orange_ns=elapsed,unique_intro_intervals=spans(rows))

def compare():
    a,log_a=read_run(BASE)
    b,log_b=read_run(GUEST)
    proof=json.loads((GUEST/'cpu-guest-check.json').read_bytes())
    require(a['prepared_sha256']==CONTROL and digest(GUEST/'cpu-guest-check.json')==CHECK and
            b['prepared_sha256']==proof['prepared_sha256'] and b['offline_sha256']==proof['offline_sha256']
            and b['initrd_sha256']==proof['initrd_sha256'] and proof['bootanimation_sha256']==NATIVE,
            'Wrong guest receipts')
    for k in ('kernel_sha256','geometry','graphics_overlay','memory_bytes'):
        require(a[k]==b[k],'Different '+k)
    require(a['rgb_verification']['zip_sha256']==b['rgb_verification']['zip_sha256'],'Different movie')
    trace=verify_cpu.nested_runtime(log_b)
    require(trace['passed'] and b['rgb_verification']['correlated_exact_count']>=10,'Producer not confirmed')
    earlier=present_times.analyze(log_a.splitlines())
    later=present_times.analyze(log_b.splitlines())
    before,after=summarize(earlier['rows']),summarize(later['rows'])
    x,y=[s['unique_intro_intervals'] for s in (before,after)]
    keys=sorted(x.keys() & y.keys())
    pairs=[dict(ending_at=k,stock_ns=x[k],cpu_ns=y[k]) for k in keys]
    evidence=dict(pairs=pairs,stock_median_ns=median(x[k] for k in keys) if keys else None,
                  cpu_median_ns=median(y[k] for k in keys) if keys else None,
                  cpu_faster=sum(y[k]<x[k] for k in keys) if keys else None)
    events=trace['events']
    durations=[]
    for event in events:
        d,r,due,start,end=event['ns']
        durations.append(dict(ordinal=event['n'],id=event['id'],decode_ns=r-d,ready_to_start_ns=start-r,
                            missed_decode_deadline_ns=max(0,r-due) if due else None,
                            submission_ns=end-start))
    return dict(scope='Diskless QEMU only. DRM submission intervals, not panel refresh. A posted image may not '
                'reach scanout. Only matching adjacent HWC attempts with consecutive intro labels are paired.',
                control_console=a['console_sha256'],cpu_console=b['console_sha256'],
                stock=before,cpu=after,paired=evidence,producer_timings=durations,hwc_cpu=later)

if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('--output',type=Path,required=True)
    out=p.parse_args().output.resolve()
    require(out.parent==HERE and not out.exists(),'A fresh output here is required')
    evidence=compare()
    with out.open('x') as f:
        json.dump(evidence,f,indent=2)
        f.write('\n')
    print(json.dumps({k:evidence[k] for k in ('stock','cpu','paired')}))

