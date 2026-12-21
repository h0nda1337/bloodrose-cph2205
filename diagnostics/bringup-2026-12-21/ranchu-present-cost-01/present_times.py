"""Join successful presentation and DRM records by their shared call number only."""
from argparse import ArgumentParser
from hashlib import sha256
import json
from pathlib import Path
import re
import sys

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent/'bootanimation-early-media-01'))
import frame_times

TAG='BRPRESENT/1 '
PATTERN=re.compile(r'n=(\d{1,3}) p=([0-4]) w=(\d{1,5}) l=(\d{1,5}) ns=(\d{1,20}(?:,\d{1,20}){4})')
LABELS=('direct','client','layers','empty','invalid')


def record(text):
    match=PATTERN.fullmatch(text)
    if not match:
        raise ValueError('Malformed presentation record')
    n,path,waits,locks=map(int,match.groups()[:4])
    start,dest,wait,lock,end=map(int,match[5].split(','))
    if not 1<=n<=128 or waits!=locks or waits>65535 or end>=2**64:
        raise ValueError('Out of range or inconsistent call counts')
    fields=dict(attempt=n,path=LABELS[path],source_waits=waits,source_locks=locks)
    if path in (0,4):
        if any((start,dest,wait,lock,end,waits,locks)):
            raise ValueError('Unexpected timing on an unmeasured path')
        return dict(fields,entry_ns=None,submission_ns=None,stages_ns=None)
    if (path==1 and waits!=1) or (path==3 and waits!=0):
        raise ValueError('Count does not agree with selected path')
    if (not 0<start<end or not dest or bool(wait)!=bool(waits) or bool(lock)!=bool(locks)
            or dest+wait+lock>end-start):
        raise ValueError('Missing, reversed or overlapping measurements')
    return dict(fields,entry_ns=start,submission_ns=end,
                stages_ns=dict(destination_lock=dest,source_wait=wait if waits else None,
                               source_lock=lock if locks else None,
                               other_before_submission=end-start-dest-wait-lock))


def analyze(lines):
    # Android log streams can repeat entire lines. A conflicting duplicate or
    # mismatched clock makes attribution unsafe, so the comparison fails closed.
    records={}
    duplicates=0
    for line in lines:
        if TAG not in line:
            continue
        item=record(line.partition(TAG)[2].strip())
        key=item['attempt']
        if key in records:
            if records[key]!=item:
                raise ValueError('Conflicting duplicate presentation')
            duplicates+=1
        records[key]=item
    drm=frame_times.analyze(lines)
    calls={r['attempt']:r for r in drm['rows']}
    result=[]
    for n,call in calls.items():
        item=records.get(n)
        prev=calls.get(n-1)
        metrics=None
        if item and item['entry_ns'] is not None:
            t=call['timestamps_ns']
            entry=item['entry_ns']
            if item['submission_ns']>t['flush']:
                raise ValueError('Presentation after start of matching DRM flush')
            metrics=dict(item['stages_ns'],dispatch_to_flush=t['flush']-item['submission_ns'],
                         presentation_to_flush=t['flush']-entry,prior_commit_to_entry=None)
            if prev:
                last=prev['timestamps_ns']['commit_end']
                if last<=entry:
                    gap=entry-last
                    metrics['prior_commit_to_entry']=gap
                    if gap+metrics['presentation_to_flush']+call['durations_ns']['flush']!=call['durations_ns']['since_previous_commit']:
                        raise ValueError('Interval does not add up')
        result.append(dict(call,presentation=item,subdivision_ns=metrics))
    complete=[r for r in result if r['movie'] and r['subdivision_ns']
              and r['subdivision_ns']['prior_commit_to_entry'] is not None
              and calls[r['attempt']-1]['movie']]
    sums=None
    if complete:
        sums=dict(prior_commit_to_entry_ns=sum(r['subdivision_ns']['prior_commit_to_entry'] for r in complete),
                  entry_to_flush_ns=sum(r['subdivision_ns']['presentation_to_flush'] for r in complete),
                  flush_to_commit_ns=sum(r['durations_ns']['flush'] for r in complete),
                  total_ns=sum(r['durations_ns']['since_previous_commit'] for r in complete))
    return dict(scope='Guest HWC, monotonic ns. Only adjacent non-overlapping known images in totals. '
                'Time before presentation may include the player, queues, scheduling and SurfaceFlinger. '
                'No producer EGL duration, physical refresh rate or Oppo speed inferred.',
                unique_presentations=len(records),unique_commits=len(calls),
                repeated_presentations=duplicates,repeated_commits=drm['repeated_log_lines'],
                unmatched_presentations=sorted(records.keys()-calls.keys()),
                unmatched_commits=sorted(calls.keys()-records.keys()),
                contiguous_movie_intervals=len(complete),totals=sums,rows=result)


if __name__=='__main__':
    cli=ArgumentParser()
    cli.add_argument('log',type=Path)
    cli.add_argument('--output',type=Path,required=True)
    cli.add_argument('--require-pairs',action='store_true')
    args=cli.parse_args()
    raw=args.log.read_bytes()
    result=analyze(raw.decode('utf-8','replace').splitlines())
    result['console_sha256']=sha256(raw).hexdigest()
    with args.output.open('x') as f:
        json.dump(result,f,indent=2)
        f.write('\n')
    print(json.dumps({k:v for k,v in result.items() if k not in ('rows','scope')}))
    if args.require_pairs and not result['contiguous_movie_intervals']:
        raise SystemExit('No complete pairs')
