"""Join successful HWC commits to donor images. Missing log lines stay unknown."""
from argparse import ArgumentParser
from hashlib import sha256
import json
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[1]
DIGEST_TABLE = ROOT/'simpledrm-vm-panel-01/bootanimation-rgb-fingerprints.h'
PIN = 'f5785f330d250247e770ad8789d6a2e40c7ca371214eb7fc54c492a774829996'
MARKER = 'BRHWCOST/1 '
RECORD = re.compile(r'n=(\d{1,3}) id=(-1|\d{1,3}) c=([0-5]) f=([01]) ns=(\d{1,20}(?:,\d{1,20}){10})')
TIMES = ('flush', 'wait_begin', 'wait_end', 'copy_begin', 'exterior_begin',
         'digest_begin', 'scale_begin', 'scale_end', 'copy_end', 'commit_begin', 'commit_end')


def table():
    raw = DIGEST_TABLE.read_bytes()
    if sha256(raw).hexdigest() != PIN:
        raise ValueError("Unknown composer content table")
    names = re.findall(r'// (part[01]/poweron_\d+\.png)', raw.decode('ascii'))
    expected = sorted(f'part{int(i >= 61)}/poweron_{i:02d}.png' for i in range(102))
    if names != expected:
        raise ValueError("Unexpected names or content ID order")
    return names


def record(text, names):
    r = RECORD.fullmatch(text)
    if not r:
        raise ValueError('Malformed BRHWCOST record')
    n, index, decision, fence = map(int, r.groups()[:4])
    stamps = list(map(int, r[5].split(',')))
    valid = [v for v in stamps if v]
    if not (1 <= n <= 128 and -1 <= index < len(names) and stamps[0] and stamps[-1]
            and valid == sorted(valid) and max(valid) < 2**64):
        raise ValueError("Time or identifier out of range")
    if index >= 0 and (decision != 5 or 0 in stamps):
        raise ValueError("Recognized cover lacks a full stage record")
    t = dict(zip(TIMES, stamps, strict=True))
    def delta(before, after):
        return t[after]-t[before] if t[before] and t[after] else None
    return dict(attempt=n, content_id=index, movie=names[index] if index >= 0 else None,
                decision=decision, has_fence=bool(fence), timestamps_ns=t,
                durations_ns=dict(flush=delta('flush','commit_end'),
                                  wait=delta('wait_begin','wait_end') if fence else None,
                                  copy=delta('copy_begin','copy_end'),
                                  exterior=delta('exterior_begin','digest_begin'),
                                  fingerprint=delta('digest_begin','scale_begin'),
                                  scale=delta('scale_begin','scale_end'),
                                  commit=delta('commit_begin','commit_end')))


def analyze(lines):
    names = table()
    attempts = {}
    duplicates = 0
    for line in lines:
        if MARKER not in line:
            continue
        item = record(line.partition(MARKER)[2].strip(), names)
        key = item['attempt']
        if key in attempts:
            if attempts[key] != item:
                raise ValueError('Different records with same attempt; separate processes first')
            duplicates += 1
        else:
            attempts[key] = item
    if not attempts:
        raise ValueError('No successful diagnostic commits in this log')
    seen=set()
    for n, cur in sorted(attempts.items()):
        cur['seen_earlier_in_log'] = cur['movie'] in seen if cur['movie'] else None
        if cur['movie']:
            seen.add(cur['movie'])
        durations = cur['durations_ns']
        durations.update(since_previous_commit=None, before_flush=None)
        prev = attempts.get(n-1)
        if not prev:
            continue
        last = prev['timestamps_ns']['commit_end']
        start = cur['timestamps_ns']['flush']
        end = cur['timestamps_ns']['commit_end']
        if start >= last:
            durations.update(since_previous_commit=end-last, before_flush=start-last)
    return dict(scope="Android composer log only. A name may repeat. Copy includes recognition and scaling. "
                "Before-flush time includes scheduling and producer work. Missing or overlapping pairs remain null.",
                unique_records=len(attempts), repeated_log_lines=duplicates, distinct_known_frames=len(seen),
                missing_attempts=[n for n in range(1,max(attempts)+1) if n not in attempts],
                rows=[attempts[k] for k in sorted(attempts)])


if __name__ == '__main__':
    parser=ArgumentParser(description=__doc__)
    parser.add_argument('log',type=Path)
    parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args()
    raw=args.log.read_bytes()
    result=analyze(raw.decode('utf-8',errors='replace').splitlines())
    result['console_sha256']=sha256(raw).hexdigest()
    with args.output.open('x',encoding='utf-8') as out:
        json.dump(result,out,indent=2)
        out.write('\n')
    print(json.dumps({k:v for k,v in result.items() if k!='rows'}))
