"""Compile the generated observers in a mocked host process. Never invoke kbuild."""
import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import struct
import subprocess
from tempfile import TemporaryDirectory

from render_cpu import BASE, CONFIG_PIN, DRIVER_PIN, HERE, kernel

HEADER = struct.Struct('<IIQ')
ROW = struct.Struct('<QIIIBBH')
SIZE = HEADER.size + 128 * ROW.size


def decode(raw, completions):
    """Join a complete PID 1 snapshot with the same, unfiltered BRCAD event list."""
    if len(raw) != SIZE or not 1 <= len(completions) <= 128:
        raise ValueError('Bad snapshot size or event count')
    if completions[0] <= 0 or any(a >= b for a,b in zip(completions, completions[1:])):
        raise ValueError('Cadence order')
    if HEADER.unpack_from(raw) != (0x31504342, len(completions), completions[-1]):
        raise ValueError('Different cadence snapshot')
    rows = []
    for i, fields in enumerate(ROW.iter_unpack(raw[HEADER.size:])):
        start, mask, runnable, span, core, issues, reserved = fields
        if i >= len(completions):
            if any(fields):
                raise ValueError('Nonzero tail')
            continue
        if reserved or issues & ~31:
            raise ValueError('Unknown ABI')
        if issues:
            rows.append(dict(index=i, issues=issues, sample=None))
            continue
        if (core >= 32 or not (mask & (1 << core)) or not runnable or not start or
                not span or start + span > completions[i] or (i and start < completions[i-1])):
            raise ValueError('Unflagged sampling error')
        rows.append(dict(index=i, issues=0,
                         sample=dict(start_ns=start, span_ns=span, online=mask,
                                     runnable=runnable, core=core)))
    return rows


def run():
    code = kernel()
    base = (BASE/'simpledrm.c').read_text()
    # The blitter, movie match and DRM dispatch must be identical to #21.
    for left, right in (('static noinline bool br_opaque_frame(', 'static void simpledrm_primary_plane_helper_atomic_disable('),
                        ('static noinline __u8 br_movie_sample(', 'struct br_phase_update {')):
        if code[code.index(left):code.index(right)] != base[base.index(left):base.index(right)]:
            raise ValueError('Unexpected alteration in the original display path')
    region = code[code.index('#define BR_CADENCE_CAP '):code.index('static void br_cadence_unregister(')]
    region = re.sub(r'^#include <linux/(?:fs|mm|smp|cpumask|sched/stat)\.h>$', '', region, flags=re.M)
    with TemporaryDirectory(dir=HERE) as tmp:
        tmp = Path(tmp)
        (tmp/'implementation.h').write_text(region)
        env = dict(os.environ, TMPDIR=str(tmp))
        subprocess.run(['gcc', '-std=gnu11', '-O2', '-Wall', '-Wextra', '-Werror',
                        '-Wno-unused-parameter', '-Wno-unused-function', '-no-pie',
                        '-fsanitize=address,undefined', '-fno-sanitize-recover=all',
                        '-I', tmp, HERE/'test_host.c', '-o', tmp/'host'], cwd=tmp, env=env, check=True)
        data = subprocess.check_output([tmp/'host'], cwd=tmp, env=env)
    raw = data[:SIZE]
    times = struct.unpack('<128Q', data[SIZE:])
    rows = decode(raw, times)
    bad = {r['index']:r['issues'] for r in rows if r['sample'] is None}
    if bad != {1:1, 2:2, 3:4, 4:8, 5:16, 6:16, 7:2, 9:8}:
        raise ValueError('Unexpected issue codes')
    def flip(i):
        return raw[:i] + bytes([raw[i]^1]) + raw[i+1:]
    # Sizes, magic, count, final timestamp, bad core, unknown issue flags,
    # reserved bytes, mismatched snapshots, ordering, nonzero tail.
    truncated = HEADER.pack(0x31504342, 1, times[0]) + raw[HEADER.size:]
    padded = truncated[:HEADER.size+ROW.size] + bytes(127*ROW.size)
    if decode(padded, times[:1]) != rows[:1]:
        raise ValueError('Partial snapshot failed')
    failures = [(raw[:-1], times), (raw+b'\0',times), (flip(0), times), (flip(4), times),
                (flip(8), times), (flip(24), times), (flip(38), times),
                (raw[:36]+b'\xff'+raw[37:], times), (raw[:37]+b'\x80'+raw[38:], times),
                (raw, times[:-1]), (raw, times[::-1]), (truncated, times[:1])]
    for invalid, stamps in failures:
        try:
            decode(invalid, stamps)
        except ValueError:
            continue
        raise ValueError('Corruption accepted')
    return dict(scope='Linux host mocks only. No kernel compile, link, hardware or VM run.',
                driver_sha256=DRIVER_PIN, config_sha256=CONFIG_PIN,
                rendered_sha256=sha256(code.encode()).hexdigest(),
                checksums={n:sha256((HERE/n).read_bytes()).hexdigest() for n in
                           ('cpu_record.h','cpu_sample.h','render_cpu.py','test_host.c','check_cpu.py')},
                sanitizers=['address','undefined'], samples=len(rows), excluded_by_index=bad,
                snapshot_bytes=SIZE, offset=4096, rejected_snapshots=len(failures),
                checked=['PID1-only read', 'original movie, phase and text reads', 'fixed cap and zero tail',
                         'single completion clock', 'mask change', 'offline and out-of-range core',
                         'zero runnable count', 'clock reversal and overflow', 'overlap',
                         'no polling while disabled or after cap', 'unchanged DRM dispatch and movie matcher'],
                excluded_metrics=['per-CPU idle time','CPU frequency','per-process utilization'],
                measured_overhead_ns=None)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path)
    args = parser.parse_args()
    result = run()
    if args.output:
        if args.output.resolve().parent != HERE:
            parser.error('Choose a new output beside the script')
        with args.output.open('x') as f:
            json.dump(result, f, indent=2)
            f.write('\n')
    print(json.dumps(result, indent=2))
