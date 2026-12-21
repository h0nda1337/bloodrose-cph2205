"""Read-only #22 comparison of movie-player and a separately recorded movie-pack."""
from argparse import ArgumentParser
import json
from pathlib import Path
from statistics import median
import sys

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
DEVICE_CHECK = HERE.parent/'device-check'
sys.path.insert(0, str(DEVICE_CHECK))
import check_player as player
from check_player import digest, pair, pins_header, read_pinned, require
from segments import BLACK, NAMES, physical_movie

ARM = 'movie-pack'
CONTROL = player.ROOT/'physical-kernel22-movie-player-01'
RECEIPT = 'a893f47a817a58f5d9a1e3ee673a792361481ad8e1860dd7895b7c7f7abac4db'
CHANGES = ('graphics', 'private-graphics')
HEADER = 'volume_pins.h'
# Index of the ending completion in the fixed control, inclusive at both ends.
WINDOWS = {
    'black_to_00': (1, 1), '00_to_10': (2, 11), '00_to_60': (2, 61),
    '60_to_99': (62, 102), 'loop_again_including_wrap': (103, 127),
    'first_24_loop_pairs': (63, 86), 'same_24_on_return': (104, 127),
    'orange_only': (2, 127), 'full': (1, 127),
}


def source_inventory(folder, declared):
    source = folder/'source'
    files = {p.relative_to(source).as_posix() for p in source.rglob('*') if p.is_file()}
    require(files == set(declared), 'Source tree differs from the declared launcher files')


def packed_inputs():
    # check_player.inputs intentionally accepts only its two original arms.
    try:
        folder, pin, manifest, mhash, policy = player.profile(ARM)
    except KeyError as err:
        raise ValueError('movie-pack is not registered in drm-cadence-01/prepare_run.py') from err
    launcher = json.loads(read_pinned(folder/'compile.json', pin))
    vols = player.load_pins(manifest, mhash, folder/'compile.json', pin)
    require(launcher['display_report'] == player.REPORT and launcher['policy_sha256'] == policy
            and launcher['manifest_sha256'] == mhash and len(vols) == 5, 'Invalid #22 profile')
    source_inventory(folder, launcher['pinned_source_sha256'])
    sources = {k:read_pinned(folder/'source'/k, v) for k,v in launcher['pinned_source_sha256'].items()}
    binary = read_pinned(folder/launcher['binary'], launcher['elf_sha256'])
    require(len(binary) == launcher['elf_bytes'] and all(v.sha.encode() in binary for v in vols)
            and launcher['provisional_bundle_sha256'].encode() in binary and policy.encode() in binary,
            'Unverified pins in movie-pack launcher')
    return dict(arm=ARM, compile=pin, policy=policy, manifest=manifest.relative_to(player.ROOT).as_posix(),
                manifest_sha=mhash, launcher=launcher, sources=sources, vols=vols,
                hashes={v.name:v.sha for v in vols})


def check_changes(base, trial):
    require((base['arm'], trial['arm']) == (player.PLAYER, ARM), 'Unexpected profiles')
    require(base['policy'] == trial['policy'], 'Changed SELinux policy')
    a, b = base['vols'], trial['vols']
    require(len(a) == len(b) == 5 and a[:3] == b[:3]
            and tuple(v.name for v in b[3:]) == CHANGES
            and all(x.name == y.name and x.witness == y.witness and x.sha != y.sha
                    for x,y in zip(a[3:],b[3:])), 'Expected only graphics and private-graphics changes')
    for cfg in (base,trial):
        require(cfg['hashes'] == {v.name:v.sha for v in cfg['vols']}, 'Inconsistent volume lookup')
    expected = base['sources'] | {HEADER:pins_header(b).encode('ascii')}
    require(trial['sources'] == expected and expected[HEADER] != base['sources'][HEADER],
            'Only volume_pins.h may change in the launcher. Keep the existing layout.')


def capture(folder, cfg):
    # verify() checks installation receipts and replays the three wire records.
    evidence, rows = player.verify(folder, cfg)
    raw = (folder/'capture/phase-wire.bin').read_bytes()
    require(digest(raw) == evidence['phase_wire_sha256'], 'Phase record changed during verification')
    samples = player.decode_cpu_phases(raw.splitlines(keepends=True))['phases']['samples']
    return evidence, rows, samples


def control():
    cfg = player.inputs(player.PLAYER)
    source_inventory(player.profile(player.PLAYER)[0], cfg['sources'])
    player.single_change(player.inputs(player.BASE), cfg)
    saved = json.loads(read_pinned(DEVICE_CHECK/'comparison-01.json', RECEIPT))
    evidence, rows, samples = capture(CONTROL, cfg)
    order = [BLACK, *NAMES, *NAMES[61:86]]
    require(saved['candidate'] == evidence and evidence['cadence']['reason'] == 'full'
            and [r['movie'] or r['kind'] for r in rows] == order
            and [r['index'] for r in rows] == list(range(128)) and len(samples) == 127,
            'The reference must be the sealed 128-update movie-player capture')
    return cfg, evidence, rows, samples


def initial_wait(folder, evidence, rows):
    raw = (folder/'capture/phase-wire.bin').read_bytes()
    require(digest(raw) == evidence['phase_wire_sha256'], 'Unexpected cadence record')
    decoder = player.Decoder()
    for part in raw.splitlines(keepends=True)[:-1]:
        decoder.take(part)
    first = next((r for r in rows if r['movie']), None)
    orange = first['completion_ns'] if first and first['movie'] == NAMES[0] else None
    black = rows[0]['completion_ns'] if rows[0]['kind'] == BLACK else None
    return dict(enforcing_to_first_retained_ms=(rows[0]['completion_ns']-decoder.barrier)/1e6,
                enforcing_to_initial_black_ms=(black-decoder.barrier)/1e6 if black else None,
                enforcing_to_initial_00_ms=(orange-decoder.barrier)/1e6 if orange else None,
                initial_black_to_00_ms=(orange-black)/1e6 if black and orange else None)


def stats(values):
    if not values:
        return None
    ordered = sorted(values)
    return dict(count=len(values), sum_ms=sum(values)/1e6, median_ms=median(values)/1e6,
                p95_ms=ordered[(95*len(values)-1)//100]/1e6, worst_ms=ordered[-1]/1e6)


def measures(items):
    if not items:
        return None
    times = [e['ns'] for e in items]
    return dict(interval=stats(times), opaque=stats([e['opaque_ns'] for e in items if e['opaque_ns'] is not None]),
                outside_opaque=stats([e['outside_opaque_ns'] for e in items if e['opaque_ns'] is not None]),
                over_500ms=sum(t > 500_000_000 for t in times), within_30hz=sum(t*30 <= 10**9 for t in times))


def timeline(rows, samples):
    by_index = {r['index']:r for r in samples}
    edges = physical_movie.movement(rows)['intervals']
    require(len(by_index) == len(samples) and by_index.keys() <= {e['index'] for e in edges},
            'Duplicated or out-of-range phase')
    black = next((r['completion_ns'] for r in rows if r['kind'] == BLACK), None)
    orange = next((r['completion_ns'] for r in rows if r['movie'] == NAMES[0]), None)
    start_black = black if black is not None and (orange is None or black < orange) else None
    for edge, earlier in zip(edges, rows[:-1], strict=True):
        s = by_index.get(edge['index'])
        if s is not None:
            require(s['interval_ns'] == edge['ns'] and 0 < s['opaque_ns'] <= edge['ns']
                    and s['opaque_ns'] + s['outside_opaque_ns'] == edge['ns'], 'Inconsistent phase timing')
        edge['opaque_ns'] = s['opaque_ns'] if s else None
        edge['outside_opaque_ns'] = s['outside_opaque_ns'] if s else None
        start = earlier['completion_ns']
        edge['start_from_black_ns'] = start-start_black if start_black is not None and start >= start_black else None
        edge['start_from_00_ns'] = start-orange if orange is not None and start >= orange else None
    after = [e for e in edges if e['start_from_00_ns'] is not None]
    observations = dict(retained_updates=len(rows), all_intervals=measures(edges),
                        after_observed_00=measures(after),
                        worst_after_00=max(after, key=lambda e:e['ns'], default=None),
                        pauses_over_500ms=[e for e in edges if e['ns'] > 500_000_000])
    return {e['index']:e for e in edges}, observations


def window(pairs, a, b, first, last):
    matched = [p for p in pairs if first <= p['control_index'] <= last]
    count = len(matched)
    indexes = [p['candidate_index'] for p in matched]
    complete = count == last-first+1 and indexes == list(range(indexes[0],indexes[0]+count))
    aa = [a[p['control_index']] for p in matched]
    bb = [b[p['candidate_index']] for p in matched]
    change = sum(p['delta_ns'] for p in matched)/1e6 if matched else None
    return dict(expected=last-first+1, paired=count, complete_contiguous=complete,
                control=measures(aa), candidate=measures(bb), delta_paired_sum_ms=change,
                delta_elapsed_ms=change if complete else None)


def align(left, right, samples_a, samples_b):
    result = pair(left, right)
    a, observed_a = timeline(left, samples_a)
    b, observed_b = timeline(right, samples_b)
    for p in result['pairs']:
        for side, series in [('control', a), ('candidate', b)]:
            entry = series[p[side+'_index']]
            require(entry['opaque_ns'] is not None and entry['ns'] == p[side+'_ns'],
                    'Missing measured copy on a matched transition')
            p[side+'_opaque_ns'] = entry['opaque_ns']
        p['delta_opaque_ns'] = p['candidate_opaque_ns'] - p['control_opaque_ns']
    detail = {name:window(result['pairs'], a, b, first, last) for name,(first,last) in WINDOWS.items()}
    return result | dict(matched_windows=detail, observed=dict(control=observed_a, candidate=observed_b))


def compare(candidate):
    require(candidate != CONTROL and candidate != player.CONTROL, 'A separate movie-pack capture is required')
    base, a, left, samples_a = control()
    trial = packed_inputs()
    check_changes(base, trial)
    b, right, samples_b = capture(candidate, trial)
    require(a['phase_wire_sha256'] != b['phase_wire_sha256'], 'Duplicated phase record')
    report = align(left, right, samples_a, samples_b)
    report['initial_wait'] = dict(control=initial_wait(CONTROL,a,left), candidate=initial_wait(candidate,b,right))
    return dict(scope='One pair of #22 simpledrm completion traces. Labels sample 192 points. '
                'Two volumes change together. No separate causal attribution, OLED timing or process timing. '
                'Deltas are movie-pack minus movie-player. Sums include only paired edges. '
                'Elapsed deltas require complete contiguous windows. Observed pauses include unmatched edges.',
                changed_volumes=CHANGES, reference_report_sha256=RECEIPT, control=a, candidate=b, **report)


if __name__ == '__main__':
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('--candidate', required=True, type=Path)
    parser.add_argument('--output', required=True, type=Path)
    args = parser.parse_args()
    path = args.output.resolve()
    if path.parent != HERE or path.suffix != '.json' or path.exists() or args.output.is_symlink():
        parser.error('Choose a fresh JSON filename in packed-check')
    try:
        result = compare(args.candidate.resolve())
    except (OSError, ValueError, KeyError, IndexError, TypeError) as error:
        parser.error(str(error))
    with path.open('x', encoding='utf-8') as f:
        json.dump(result, f, indent=2)
        f.write('\n')
    print(json.dumps(dict(reason=result['candidate']['cadence']['reason'], paired=result['paired_count'],
                          delta_elapsed_ms={k:w['delta_elapsed_ms'] for k,w in result['matched_windows'].items()})))
