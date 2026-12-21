"""Compare the identical physical #21 movie-cpu and #22 movie-sched image order."""
from argparse import ArgumentParser
from hashlib import sha256
import json
from pathlib import Path
import sys
from physical22 import HERE, ROOT, physical

sys.path.insert(0,str(ROOT/'android-cpu-groups-01'))
from compare_cpu import pair, physical_movie
from intro import intro


def compare():
    control=physical_movie.check(ROOT/'physical-kernel21-movie-cpu-01','movie-cpu')
    trial=physical(ROOT/'physical-kernel22-movie-sched-01')
    pins={}
    for result,source in [(control,ROOT/'android-cpu-groups-01/physical-01.json'),
                          (trial,HERE/'physical-01.json')]:
        raw=source.read_bytes()
        if result!=json.loads(raw):
            raise ValueError('Mismatch with re-read physical measurement')
        pins[source.relative_to(ROOT).as_posix()]=sha256(raw).hexdigest()
    for key in ('policy_sha256','volume_sha256'):
        if control['kernel'][key]!=trial['kernel'][key]:
            raise ValueError('Inconsistent image bundle or Android policy')
    match=pair(control['intervals'],trial['intervals'])
    if match['unmatched_control'] or match['unmatched_candidate'] or match['paired_count']!=127:
        raise ValueError('Only complete matching captures accepted')
    return dict(scope='Two recovery runs, #21 CPU profiles versus #22 with sampling. '
                      'Variation includes all start-up conditions. Cannot isolate the observer cost. '
                      'Use span_ns only for the timed region of the probe.', report_digests=pins,
                introduction= intro(match), matched_intervals=match['paired_count'], windows=match['windows'],
                cpu=trial['scheduler']['all_updates'])


if __name__=='__main__':
    cli=ArgumentParser()
    cli.add_argument('--output',required=True,type=Path)
    out=cli.parse_args().output
    data=compare()
    with out.open('x') as f:
        json.dump(data,f,indent=2)
        f.write('\n')
    print(data['matched_intervals'])
    for name in ('control','candidate'):
        print(name,data['introduction'][name]['after_orange_elapsed_ns'])
