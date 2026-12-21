"""Offline-only comparison of sealed #22 movie-sched and movie-player evidence."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import re
import sys

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT/'drm-cpu-observer-01'))
import physical22
from cpu_receive import decode_cpu_phases, decode_movie, read_capture, Decoder
from package_pair import (AndroidV2, RAM_KERNELS, inflate_ramdisk, parse_newc, load_pins,
                          read_pinned, verify_takeover_image, verify_ram14_preflight)
from prepare_run import profile
from volumes import pins_header
from segments import pair

CONTROL = ROOT/'physical-kernel22-movie-sched-01'
BASE, PLAYER = 'movie-sched', 'movie-player'
CONTROL_REPORT = 'af57afd8d84d0786d6011e8992891cc23d348e9efc0e11bfeb02fe4859c58b57'
CONTROL_LAUNCHER = '48691993316b04f034dd4dffcb46e128b16fffff533a2eaa150a7dd858c9a37f'
REPORT = dict(kernel_build=22, protocol='BRDISPLAY/2', cadence_protocol='BRCAD/1',
              phase_protocol='BRBLIT/1', phase_source='br_opaque_frame',
              movie_protocol='BRMOVIE/1', cpu_protocol='BRCPU/1')
PRIVATE = 'private-graphics'
LAYOUT = 'handoff/layout.h'


def require(ok, why):
    if not ok:
        raise ValueError(why)


def digest(data):
    return sha256(data).hexdigest()


def read(path):
    return json.loads(path.read_bytes())


def registered(arm):
    require(arm in (BASE, PLAYER), 'Only #22 movie-sched and movie-player are supported')
    try:
        return profile(arm)
    except KeyError as err:
        raise ValueError(f'{arm} is not registered in drm-cadence-01/prepare_run.py. '
                         'No candidate can be verified.') from err


def inputs(arm):
    folder, pin, manifest, mhash, policy = registered(arm)
    launcher = json.loads(read_pinned(folder/'compile.json', pin))
    vols = load_pins(manifest, mhash, folder/'compile.json', pin)
    require(launcher['display_report'] == REPORT and launcher['policy_sha256'] == policy
            and launcher['manifest_sha256'] == mhash and len(vols) == 5,
            'Unexpected #22 observer, manifest or policy')
    if arm == BASE:
        require(pin == CONTROL_LAUNCHER, 'Changed #22 reference launcher')
    sources = {k:read_pinned(folder/'source'/k, v) for k,v in launcher['pinned_source_sha256'].items()}
    require(sources['volume_pins.h'] == pins_header(vols).encode('ascii'), 'Wrong compiled BRVOL pins')
    binary = read_pinned(folder/launcher['binary'], launcher['elf_sha256'])
    require(len(binary) == launcher['elf_bytes'] and
            all(v.sha.encode() in binary for v in vols) and
            launcher['provisional_bundle_sha256'].encode() in binary and policy.encode() in binary,
            'Launcher does not contain the reviewed pins')
    return dict(arm=arm, compile=pin, policy=policy, manifest=manifest.relative_to(ROOT).as_posix(),
                manifest_sha=mhash, launcher=launcher, sources=sources, vols=vols,
                hashes={v.name:v.sha for v in vols})


def single_change(base, trial):
    require(base['policy'] == trial['policy'], 'Changed SELinux policy')
    a, b = base['hashes'], trial['hashes']
    require(a.keys() == b.keys() and {k for k in a if a[k] != b[k]} == {PRIVATE}
            and base['vols'][:4] == trial['vols'][:4], 'Expected only private-graphics to change')
    old = base['sources']
    bind = b'    {4, "surfaceflinger", "system/bin/surfaceflinger", 1, 1},\n'
    addition = b'    {4, "bootanimation", "system/bin/bootanimation", 1, 1},\n'
    require(old[LAYOUT].count(bind) == 1 and addition not in old[LAYOUT], 'Unexpected base layout')
    expected = old | {LAYOUT:old[LAYOUT].replace(bind, bind+addition),
                      'volume_pins.h':pins_header(trial['vols']).encode('ascii')}
    require(trial['sources'] == expected, 'Unexpected launcher changes outside player bind and volume pins')


def installation(run, cfg, receipt):
    """Same chain as physical_report20.check_install, with closed #22 profile selection."""
    require(run.parent == ROOT and re.fullmatch(r'physical-kernel22-[a-z0-9-]+', run.name),
            'Expected an independent physical #22 run directory under BloodRose')
    pkg = run/'package'
    sealed = read(pkg/'pack-summary.json')
    pre = read(pkg/'fastboot-preinstall.json')
    staged = read(run/'capture/staged.json')
    build = json.loads(read_pinned(pkg/'build.json', sealed['build_sha256']))
    binary = cfg['launcher']
    require(sealed['arm'] == cfg['arm'] and sealed['manifest'] == cfg['manifest']
            and sealed['compile_receipt_sha256'] == cfg['compile'] == receipt['compile_sha256']
            and sealed['volume_manifest_sha256'] == cfg['manifest_sha'] == receipt['manifest_sha256']
            and sealed['policy_sha256'] == receipt['policy_sha256'] == cfg['policy']
            == build['asset_files']['fixtures/policy.bin']['sha256']
            and sealed['kernel_sha256'] == receipt['kernel_sha256'] == build['kernel_sha256'] == RAM_KERNELS[22].sha256
            and sealed['candidate_sha256'] == receipt['recovery_sha256'] == build['candidate_sha256'] == pre['image_sha256']
            and build['init_sha256'] == binary['elf_sha256'] == receipt['launcher_sha256']
            and build['kernel_build'] == 22 and sealed['build_sha256'] == receipt['recovery_build_sha256']
            and not build.get('fixture_only') and build['trial'] == RAM_KERNELS[22].trial
            and build['stock_avb_properties_verified'] and build['dt_preserved'] and build['ramdisk_round_trip']
            and pre['write_target'] == 'recovery' and pre['product'] == 'k79v1_64'
            and re.search(rb"Writing 'recovery'\s+OKAY", (pkg/'flash.log').read_bytes())
            and receipt['error'] is None and receipt['staged'] and receipt['volume_sha256'] == cfg['hashes']
            and staged['verified'] == staged['mounted'] == 5 and staged['staged'] and staged['passed']
            and staged['wire_digest'] == binary['provisional_bundle_sha256']
            and staged['staged_bytes'] == binary['provisional_bundle_bytes'], 'Inconsistent #22 installation receipts')
    raw = read_pinned(pkg/'recovery.img', sealed['candidate_sha256'])
    verify_takeover_image(raw, build)
    verify_ram14_preflight(raw, read(run/'preflight.json'))
    children = parse_newc(inflate_ramdisk(AndroidV2(raw).components['ramdisk']))
    files = {item.name:item.data for item in children}
    require(list(files) == build['initramfs_entries'] and len(files) == len(children)
            and digest(files['init']) == binary['elf_sha256']
            and digest(files['fixtures/policy.bin']) == cfg['policy']
            and files['fixtures/self.pin'] == f"{binary['elf_bytes']} {binary['elf_sha256']}\n".encode(),
            'Recovery does not contain the registered #22 observer and policy')


def phases(wire, cadence_rows, saved):
    """Accept a smaller window only after a valid terminal line and matching trailer."""
    lines = wire.splitlines(keepends=True)
    decoder = Decoder()
    record = decode_cpu_phases(lines)
    events = [decoder.take(s) for s in lines[:-1]]
    require(events == cadence_rows and decoder.end in ('full','deadline','exited')
            and record['cadence']['measurable'] and record['phases']
            and saved == (record | dict(status='measured', wire_sha256=digest(wire))),
            'Invalid terminal, phase coverage or cadence receipt')
    times = [t for t in decoder.times if t >= decoder.barrier]
    return record, times


def observation(cap, receipt):
    cpu = read_capture(cap)
    display = [json.loads(line) for line in (cap/'display.jsonl').read_bytes().splitlines()]
    require(len(display) == 3 and display[0] == dict(event='begin', kernel_build=22)
            and display[1]['event'] == 'driver_state' and display[1]['driver_verified'] is True
            and display[1]['raw'].split()[0] in ('outcome=applied-stable', 'outcome=already-retired')
            and display[-1] == dict(event='handoff_complete', verified=True), 'Unverified panel handoff')
    wire, movie = (cap/'phase-wire.bin').read_bytes(), (cap/'movie-wire.bin').read_bytes()
    events = [json.loads(s) for s in (cap/'cadence.jsonl').read_bytes().splitlines()]
    record, times = phases(wire, events, read(cap/'phases.json'))
    movies = decode_movie(wire, movie)
    known = sum(bool(r['movie']) for r in movies['rows'])
    require(movies['status'] == 'observed' and cpu['status'] == 'observed'
            and digest(wire) == cpu['phase_wire_sha256'] and digest(movie) == cpu['movie_wire_sha256']
            and movies | dict(movie_wire_sha256=digest(movie), phase_wire_sha256=digest(wire)) == read(cap/'movies.json')
            and receipt['phase_source'] == 'br_opaque_frame' and receipt['kernel_build'] == 22
            and receipt['phase_status'] == 'measured' and receipt['movie_status'] == receipt['cpu_status'] == 'observed'
            and all(receipt[k] is True for k in ('measurable','phase_measurable','movie_measurable','cpu_measurable'))
            and receipt['known_movie_samples'] == known >= 2 and receipt['valid_cpu_samples'] == cpu['valid_samples'] >= 2
            and [r['completion_ns'] for r in cpu['rows']] == times, 'Disagreement in #22 raw or decoded evidence')
    joined = physical22.join(cpu, movies['rows'])
    evidence = dict(cpu_wire_sha256=cpu['cpu_wire_sha256'], phase_wire_sha256=digest(wire),
                    movie_wire_sha256=digest(movie), cadence=record['cadence'], coverage=record['coverage'],
                    post_enforcement_updates=len(times), first_retained_index=movies['rows'][0]['index'],
                    phases={k:v for k,v in record['phases'].items() if k!='samples'},
                    **{k:v for k,v in joined.items() if k not in ('intervals','paired_loop')})
    return evidence, movies['rows']


def verify(run, cfg):
    receipt = read(run/'capture/run.json')
    installation(run, cfg, receipt)
    evidence, rows = observation(run/'capture', receipt)
    return dict(source=run.name, arm=cfg['arm'], receipts=receipt, **evidence), rows


def control():
    saved = json.loads(read_pinned(ROOT/'drm-cpu-observer-01/physical-01.json', CONTROL_REPORT))
    require(physical22.physical(CONTROL) == saved, 'Original #22 scheduler receipt changed')
    return verify(CONTROL, inputs(BASE))


def compare(candidate):
    trial = inputs(PLAYER)
    single_change(inputs(BASE), trial)
    require(candidate != CONTROL, 'A separate candidate capture is required')
    a, left = control()
    b, right = verify(candidate, trial)
    require(a['phase_wire_sha256'] != b['phase_wire_sha256'], 'Duplicate phase record')
    return dict(scope='One pair of #22 simpledrm completion windows. Tags sample 192 points. '
                'Only observed adjacent labels with the same kind, pass and occurrence are paired. '
                'Cumulative times use observed endpoints, including gaps. Delta is candidate minus control. '
                'No OLED timing, producer identity, utilization or causal interpretation.',
                changed_volume=PRIVATE, control=a, candidate=b, **pair(left, right))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--candidate', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    out = args.output.resolve()
    if out.parent != HERE or out.suffix != '.json' or out.exists():
        parser.error('Choose a fresh JSON filename in device-check')
    try:
        result = compare(args.candidate.resolve())
    except (OSError, ValueError, KeyError, IndexError, TypeError) as error:
        parser.error(str(error))
    with out.open('x', encoding='utf-8') as f:
        json.dump(result, f, indent=2)
        f.write('\n')
    print(json.dumps(dict(paired_count=result['paired_count'], windows=result['windows'])))
