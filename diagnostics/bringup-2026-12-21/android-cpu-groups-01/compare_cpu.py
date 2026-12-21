"""Pair observed transitions in two independently verified #21 recovery runs."""
import argparse
from collections import Counter
import json
from pathlib import Path
from statistics import median
import sys

ROOT = Path(__file__).resolve().parents[1]
CONTROL = ROOT / 'physical-kernel21-movie-vector-01'
sys.path.insert(0, str(ROOT / 'drm-movie-probe-01'))
import physical_movie
from frame_times import table
from startup import window

NAMES = table()
LOOP = next(name for name in NAMES if name.startswith('part1/'))
GROUPS = ('black_to_orange', 'introduction', 'loop_first_visit', 'loop_return', 'held')


def edges(intervals):
    """A pass begins at an observed entry into the first lexicographic part1 image."""
    counts = Counter()
    matched, ignored = {}, []
    last, loop_pass, saw_image = None, 0, False
    for row in intervals:
        i, a, b, kind = (row[k] for k in ('index', 'previous', 'current', 'kind'))
        if (row['ns'] <= 0 or (last and (last['index'] + 1 != i or last['current'] != a))):
            raise ValueError('Broken transition chain')
        last = row
        if b == LOOP and a != b:
            loop_pass += 1
        initial = not saw_image and a == 'sampled-black' and b == NAMES[0]
        saw_image |= a in NAMES or b in NAMES
        if initial:
            group = 'black_to_orange'
        elif a not in NAMES or b not in NAMES:
            ignored.append(row)
            continue
        elif kind == 'held' and a == b:
            group = 'held'
        elif kind in ('new', 'return') and a != b:
            if a.startswith('part0/') and b.startswith('part0/'):
                group = 'introduction'
            elif b.startswith('part1/'):
                group = 'loop_first_visit' if kind == 'new' else 'loop_return'
            else:
                ignored.append(row)
                continue
        else:
            raise ValueError('Inconsistent transition type')
        number = loop_pass if b.startswith('part1/') else 1
        if not number:
            ignored.append(row)
            continue
        key = (a, b, kind, number)
        counts[key] += 1
        # Repeated holds within a pass must not overwrite or reuse one another.
        matched[key + (counts[key],)] = dict(row, group=group, pass_number=number,
                                             occurrence=counts[key])
    return matched, ignored


def summarize(pairs):
    if not pairs:
        return None
    control = window([p['control_ns'] for p in pairs])
    candidate = window([p['candidate_ns'] for p in pairs])
    changes = [p['delta_ns'] for p in pairs]
    return dict(count=len(pairs), control=control, candidate=candidate,
                faster=sum(n < 0 for n in changes), equal=changes.count(0),
                slower=sum(n > 0 for n in changes),
                median_paired_delta_ms=median(changes) / 1e6,
                difference_of_medians_ms=candidate['median_ms'] - control['median_ms'])


def pair(control, candidate):
    left, left_skipped = edges(control)
    right, right_skipped = edges(candidate)
    pairs = []
    for key, a in left.items():
        if key not in right:
            continue
        b = right[key]
        pairs.append(dict(previous=a['previous'], current=a['current'], kind=a['kind'],
                          group=a['group'], pass_number=a['pass_number'], occurrence=a['occurrence'],
                          control_index=a['index'], candidate_index=b['index'],
                          control_ns=a['ns'], candidate_ns=b['ns'], delta_ns=b['ns'] - a['ns']))
    def missing(items, other, skipped):
        return sorted(skipped + [v for k,v in items.items() if k not in other], key=lambda v: v['index'])
    return dict(windows={k: summarize([p for p in pairs if p['group'] == k]) for k in GROUPS},
                paired_count=len(pairs), pairs=pairs,
                unmatched_control=missing(left, right, left_skipped),
                unmatched_candidate=missing(right, left, right_skipped))


def compare(candidate):
    first = physical_movie.check(CONTROL.resolve(), 'movie-vector')
    second = physical_movie.check(candidate.resolve(), 'movie-cpu')
    for key in ('kernel_sha256', 'policy_sha256', 'volume_sha256'):
        if first['kernel'][key] != second['kernel'][key]:
            raise ValueError('The kernel, policy and five Android volumes must match')
    if first['kernel']['input_wire_sha256'] == second['kernel']['input_wire_sha256']:
        raise ValueError('Two independent phase captures required')
    return dict(scope='Sampled simpledrm completions. Delta is candidate minus control. '
                'Pass counts observed arrivals at ' + LOOP + ' excluding holds. '
                'Only adjacent matching labels, kind, pass and occurrence are paired. '
                'Empty windows stay null. A sampled transition does not verify OLED timing or causality.',
                budget_ms=1000/30, target_excess_ms=0,
                control={k:v for k,v in first.items() if k not in ('intervals','paired_loop')},
                candidate={k:v for k,v in second.items() if k not in ('intervals','paired_loop')},
                **pair(first['intervals'], second['intervals']))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--candidate', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    result = compare(args.candidate)
    with args.output.open('x', encoding='utf-8') as out:
        json.dump(result, out, indent=2)
        out.write('\n')
    print(json.dumps(result['windows'], indent=2))


if __name__ == '__main__':
    main()
