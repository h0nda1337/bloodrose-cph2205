"""Pair observed, adjacent #22 frame labels without filling gaps in either run."""
from collections import Counter
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'android-cpu-groups-01'))
from compare_cpu import NAMES, LOOP, summarize, physical_movie

BLACK = 'sampled-black'
INDEX = {name: i for i, name in enumerate(NAMES)}
GROUPS = ('black_to_orange', 'introduction', 'loop_first_visit', 'loop_return', 'held')


def segment(rows):
    """A pass counts witnessed part1 entries, never an inferred skipped loop."""
    if len(rows) < 2:
        raise ValueError('Need at least two post-enforcement updates')
    changes = physical_movie.movement(rows)['intervals']
    matched, milestones, skipped = {}, {}, []
    visits = Counter()
    first = next((i for i, r in enumerate(rows) if r['movie']), None)
    orange = black = None
    if first is not None:
        if rows[first]['movie'] == NAMES[0]:
            orange = rows[first]['completion_ns']
        if first and rows[first-1]['kind'] == BLACK:
            black = rows[first-1]['completion_ns']
    # A loop already in progress at the start has no known pass number.
    passed = None if rows[0]['movie'] and rows[0]['movie'].startswith('part1/') else 0
    last_intro = -1
    for i, row in enumerate(rows):
        name, now = row['movie'], row['completion_ns']
        if name is not None and name not in INDEX:
            raise ValueError('Unknown image name')
        if i:
            edge = changes[i-1]
            prev = rows[i-1]['movie']
            if name == LOOP and prev and prev.startswith('part0/') and passed == 0:
                passed = 1
            elif passed and prev == NAMES[-1] and name == LOOP:
                passed += 1
            elif passed and (not prev or not name or INDEX[name] < INDEX[prev]):
                # A missing boundary, restart or unknown sample makes the pass ambiguous.
                passed = None
            elif name and name.startswith('part1/') and passed == 0:
                passed = None
            elif passed == 0 and name and (INDEX[name] < last_intro or
                                           (INDEX[name] == last_intro and name != prev)):
                passed = None
        if name and passed == 0:
            last_intro = INDEX[name]
        if name and passed is not None:
            key = (name, passed or 1)
            milestones.setdefault(key, dict(index=row['index'],
                from_black_ns=now-black if black is not None else None,
                from_orange_ns=now-orange if orange is not None else None))
        if not i:
            continue
        if first == i and black is not None and orange is not None:
            group = 'black_to_orange'
        elif not prev or not name or passed is None:
            skipped.append(edge)
            continue
        elif prev == name:
            group = 'held'
        elif not passed:
            group = 'introduction'
        else:
            group = 'loop_first_visit' if passed == 1 else 'loop_return'
        key = (edge['previous'], edge['current'], edge['kind'], passed or 1)
        visits[key] += 1
        matched[key + (visits[key],)] = dict(edge, group=group, pass_number=key[-1],
                                             occurrence=visits[key])
    return matched, skipped, milestones


def pair(control, candidate):
    left, excluded_a, marks_a = segment(control)
    right, excluded_b, marks_b = segment(candidate)
    pairs = []
    for key, a in left.items():
        if key not in right:
            continue
        b = right[key]
        if a['group'] != b['group']:
            raise ValueError('Inconsistent transition groups')
        pairs.append(dict(previous=a['previous'], current=a['current'], kind=a['kind'],
                          group=a['group'], pass_number=a['pass_number'], occurrence=a['occurrence'],
                          control_index=a['index'], candidate_index=b['index'],
                          control_ns=a['ns'], candidate_ns=b['ns'], delta_ns=b['ns'] - a['ns']))
    def unmatched(side, other, excluded):
        return sorted(excluded + [r for k, r in side.items() if k not in other], key=lambda r:r['index'])
    elapsed = []
    for (name, number), a in marks_a.items():
        b = marks_b.get((name, number))
        if not b:
            continue
        def delta(field):
            return b[field] - a[field] if a[field] is not None and b[field] is not None else None
        elapsed.append(dict(movie=name, pass_number=number, control=a, candidate=b,
                            delta_from_black_ns=delta('from_black_ns'),
                            delta_from_orange_ns=delta('from_orange_ns')))
    loop = [r for r in pairs if r['group'] in ('loop_first_visit','loop_return')]
    passes = sorted({r['pass_number'] for r in loop})
    return dict(paired_count=len(pairs), pairs=pairs,
                windows={g:summarize([r for r in pairs if r['group']==g]) for g in GROUPS},
                part1_by_pass={str(n):summarize([r for r in loop if r['pass_number']==n]) for n in passes},
                unmatched_control=unmatched(left, right, excluded_a),
                unmatched_candidate=unmatched(right, left, excluded_b),
                common_endpoints=elapsed)
