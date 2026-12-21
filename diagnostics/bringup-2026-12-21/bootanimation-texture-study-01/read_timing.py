"""Read Motorola bootanimation logcat timing from VM serial captures.

The logger contains no movie ID or sequence number. Do not join records to
frame identities by array position. Milliseconds are truncated toward zero.
"""
from argparse import ArgumentParser
from hashlib import sha256
import json
from pathlib import Path
import re
import statistics

PREFIX = re.compile(r'(?P<time>\d\d-\d\d\s+\d\d:\d\d:\d\d\.\d{3})\s+'
                    r'(?P<pid>\d+)\s+(?P<tid>\d+)\s+D\s+BootAnimation\s*:\s*(?P<msg>.*)')
LOG = re.compile(r'frameDuration=(?P<budget>\d+)ms,this frame costs time=(?P<cost>\d+)ms,delay=(?P<delay>-?\d+)ms')
START = re.compile(r'BootAnimationStartTiming start time: \d+msdebug log is (enable|disable)')
BUDGET = 10**9 // 30
MS = 1_000_000


def parse_cost(cost, delay):
    # Recover the complete possible nanosecond interval compatible with both
    # truncated fields. Zero printed delay can indicate either side of 33.33 ms.
    if cost < 0 or cost > 600000:
        raise ValueError('Duration outside the VM window')
    left = max(cost * MS, BUDGET - (delay*MS + (MS-1 if delay >= 0 else 0)))
    right = min((cost+1)*MS-1, BUDGET - (delay*MS - (MS-1 if delay <= 0 else 0)))
    if left > right:
        raise ValueError('Inconsistent truncated clock fields')
    sleep = 'skipped' if left >= BUDGET else 'requested' if right < BUDGET else 'unknown'
    return {'cost_ms':cost, 'signed_remainder_ms':delay, 'min_cost_ns':left,
            'max_cost_ns':right, 'frame_sleep_branch':sleep}


def analyze(lines):
    seen = {}
    starts, malformed, duplicates = set(), [], 0
    for number, line in enumerate(lines,1):
        m = PREFIX.search(line)
        if not m:
            if 'frameDuration=' in line:
                malformed.append(number)
            continue
        msg = m['msg'].strip()
        start = START.fullmatch(msg)
        if start:
            starts.add((int(m['pid']),start[1]))
        if 'frameDuration=' not in msg:
            continue
        f = LOG.fullmatch(msg)
        if not f:
            malformed.append(number)
            continue
        if int(f['budget']) != BUDGET//MS:
            raise ValueError('Unexpected donor frame budget')
        key = (m['time'], int(m['pid']), int(m['tid']))
        stat = parse_cost(int(f['cost']),int(f['delay']))
        if key in seen:
            if seen[key]['measurement'] != stat:
                raise ValueError('Conflicting duplicate for one log timestamp')
            duplicates += 1
            continue
        seen[key] = {'guest_log_time':key[0], 'pid':key[1], 'tid':key[2],
                     'line':number, 'measurement':stat}
    if len({k[1:] for k in seen}) > 1:
        raise ValueError('Separate concurrent or restarted players before comparison')
    if seen and any(item[1] != 'enable' or item[0] != next(iter(seen))[1] for item in starts):
        raise ValueError('Logger startup marker differs from timing records')
    rows = list(seen.values())
    costs = [r['measurement']['cost_ms'] for r in rows]
    branches = [r['measurement']['frame_sleep_branch'] for r in rows]
    return {'scope':'VM log only. Timing starts before texture work and ends after eglSwapBuffers. '
                     'Each log row has no movie ID. Missing messages stay unknown. Printed units are truncated ms.',
            'expected_budget_ns':BUDGET,
            'startup_markers':[{'pid':pid,'logger':state} for pid,state in sorted(starts)],
            'unique_timing_lines':len(rows),'duplicate_lines':duplicates,
            'rejected_lines':malformed,'truncated_cost_median_ms':statistics.median(costs) if costs else None,
            'frame_sleep_branch_counts':{k:branches.count(k) for k in ('requested','skipped','unknown')},
            'rows':rows}


def read(path):
    raw = path.read_bytes()
    return analyze(raw.decode('utf-8',errors='replace').splitlines()) | {'log_sha256':sha256(raw).hexdigest()}


if __name__ == '__main__':
    cli=ArgumentParser(description=__doc__)
    cli.add_argument('log',type=Path)
    cli.add_argument('--output',type=Path,required=True)
    cli.add_argument('--require-records',action='store_true')
    args=cli.parse_args()
    result=read(args.log)
    if args.require_records and not result['rows']:
        raise SystemExit('No native timing samples were observed')
    with args.output.open('x') as out:
        json.dump(result,out,indent=2)
        out.write('\n')
    print(json.dumps({k:v for k,v in result.items() if k!='rows'}))
