"""Verify exact RGB when Android service PIDs and kernel PIDs use different namespaces."""

import argparse
from hashlib import sha256
import json
from pathlib import Path
import re
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]

sys.path.insert(0, str(ROOT / 'simpledrm-vm-panel-01'))
from verify_animation import PngReader, bloodrose_palette, movie_archive, panel_frame, verify
from verify_scanout import BOOTANIM, EXEC, KERNEL_SUFFIX, PRODUCT_PATH


def warm_frame_digests(size, bloodrose_color):
    reader = PngReader()
    with movie_archive() as movie:
        names = [name for name in movie.namelist() if name.endswith('.png')]
        if len(names) != 102:
            raise ValueError('Unexpected pinned Motorola animation member count')
        digests = set()
        for name in names:
            pixels = panel_frame(reader.read(movie.read(name)), size)
            expected = bloodrose_palette(pixels) if bloodrose_color else pixels
            digests.add(sha256(expected).hexdigest())
    return digests


def nested_runtime(transcript):
    kernel_boot = re.findall(r'sched_process_exec: filename=/system/bin/bootanimation pid=(\d+)', transcript)
    service_start = re.findall(r"init: \.\.\. started service 'bootanim' has pid (\d+)", transcript)
    shell = {pid for name, pid in EXEC.findall(transcript) if name == 'surfaceflinger'}
    loaded, timing = set(), set()
    for row in transcript.splitlines():
        match = BOOTANIM.fullmatch(KERNEL_SUFFIX.split(row, 1)[0].rstrip())
        if match:
            pid, message = match.groups()
            if message == f'{PRODUCT_PATH} is loaded successfully':
                loaded.add(pid)
            if re.fullmatch(r'Boot(?:Logo)?AnimationShownTiming start time:\s*\d+\s*ms', message):
                timing.add(pid)
    nested = loaded & timing & set(service_start)
    # One uniquely identified boot animation exec and one Android service start
    # permit correlation without assuming the same PID numbers across namespaces.
    certified = bool(shell and len(kernel_boot) == 1 and len(service_start) == 1 and nested)
    return {'kernel_bootanim_exec_pids': kernel_boot, 'android_init_bootanim_service_pids': service_start,
            'android_movie_and_timing_pids': sorted(nested), 'kernel_surfaceflinger_exec_pids': sorted(shell),
            'passed': certified}


def verify_nested(frames, console, bloodrose_color=False):
    result = verify(frames, console, bloodrose_color)
    runtime = nested_runtime(console.read_text(errors='replace'))
    result['nested_pid_namespace_runtime'] = runtime
    result['passed'] = bool(result['exact_distinct_movie_frames'] >= 2 and result['simpledrm_update_traced'] and runtime['passed'])
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--candidate', type=Path, required=True)
    args = parser.parse_args()
    directory = args.candidate.resolve()
    frames = sorted(directory.glob('bootanimation-*.ppm'))
    console = directory / 'guest-console.log'
    if not frames or not console.is_file():
        parser.error('Provide completed VM captures and guest-console.log in the candidate directory')
    prepared = json.loads((directory / 'prepared.json').read_text())
    result = verify_nested(frames, console, prepared.get('profile') == 'oppo-guest-palette')
    print(json.dumps(result, indent=2))
    if result['passed']:
        with (directory / 'namespace-rgb.json').open('x', encoding='utf-8') as evidence:
            json.dump(result, evidence, indent=2)
            evidence.write('\n')
    else:
        raise SystemExit(1)


if __name__ == '__main__':
    main()
