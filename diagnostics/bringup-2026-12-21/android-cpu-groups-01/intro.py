"""Measure time after the first orange image for the exact same 60 changes."""
import argparse
import json
from pathlib import Path
from statistics import median
from compare_cpu import compare, NAMES
from profiles import ROOT, HERE, require, sha


def intro(data):
    pairs = data['pairs']
    images = [s for s in NAMES if s.startswith('part0/')]
    require(len(images)==61 and len(pairs)>=61 and pairs[0]['group']=='black_to_orange'
            and pairs[0]['current']==images[0], 'Missing black to first orange boundary')
    for i, row in enumerate(pairs[1:61],1):
        require(row['group']=='introduction' and row['control_index']==row['candidate_index']==i+1
                and (row['previous'],row['current'])==(images[i-1],images[i]),'Partial introduction')
    result = {}
    for variant in ('control','candidate'):
        key=variant+'_ns'
        durations = [r[key] for r in pairs[1:61]]
        require(min(durations)>0 and len(durations)==60,'Invalid interval')
        elapsed=[sum(durations[:i]) for i in range(1,61)]
        result[variant] = dict(black_to_orange_ns=pairs[0][key],
            after_orange_elapsed_ns={str(n):elapsed[n-1] for n in (1,5,10,15,20,30,40,50,60)},
            first_to_last_from_black_ns=pairs[0][key]+elapsed[-1],
            changes_by_second={str(s):sum(t<=s*10**9 for t in elapsed) for s in range(1,21)},
            per_ten=[dict(start=n, end=n+10, elapsed_ns=sum(durations[n:n+10]),
                          median_ns=median(durations[n:n+10]), worst_ns=max(durations[n:n+10]),
                          above_500ms=sum(x>500_000_000 for x in durations[n:n+10]))
                     for n in range(0,60,10)])
    return result


if __name__=='__main__':
    cli=argparse.ArgumentParser()
    cli.add_argument('--output',type=Path,required=True)
    target=cli.parse_args().output
    proof = (HERE/'paired-cpu-01.json').read_bytes()
    data = compare(ROOT/'physical-kernel21-movie-cpu-01')
    require(json.loads(proof)==data,'Paired report differs from physical captures')
    output = dict(scope='Exploratory. One recovery boot per group. Intervals after orange exclude the black sample. '
                  'A completed copy is not a physical refresh.',comparison_sha256=sha(proof),**intro(data))
    with target.open('x') as f:
        json.dump(output,f,indent=2)
        f.write('\n')
    for name in ('control','candidate'):
        print(name, output[name]['after_orange_elapsed_ns'])
        print([round(w['elapsed_ns']/1e6,2) for w in output[name]['per_ten']])
