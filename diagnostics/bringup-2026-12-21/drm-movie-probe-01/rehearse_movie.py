"""Compare temporary recovery fixtures and simulate USB delivery. No device access."""
from argparse import ArgumentParser
from hashlib import sha256
import json
from pathlib import Path
import struct
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch

from render_probe import HERE, REFERENCE, kernel
ROOT = HERE.parent
sys.path.insert(0, str(ROOT/'drm-opaque-copy-01'))
from rehearse_opaque import (fixture, profile_data, capture, prepare_run, opaque_capture, Replay,
                             stream, trailer, RAM_KERNELS)
sys.path.insert(0, str(ROOT/'kernel-build/kernel21-display-movie-01'))
from render_kernel import tested_driver


def check_kernel():
    current = RAM_KERNELS[21].image.parent
    prior = RAM_KERNELS[20].image.parent
    for number, folder in [(20, prior), (21, current)]:
        receipt = json.loads((folder/'verification.json').read_bytes())
        assert receipt['kernel_build'] == number
        for name, file in receipt['files'].items():
            blob = (folder/name).read_bytes()
            assert len(blob) == file['bytes'] and sha256(blob).hexdigest() == file['sha256']
    assert (current/'candidate.config').read_bytes() == (prior/'candidate.config').read_bytes()
    assert tested_driver() == (current/'simpledrm.c').read_bytes() == kernel().encode()
    image = (current/'Image').read_bytes()
    assert sha256(image).hexdigest() == RAM_KERNELS[21].sha256 and b'#21 SMP ' in image
    names = {s.split()[-1] for s in (current/'System.map').read_text().splitlines() if s.strip()}
    required = {'br_movie_sample', 'br_movie_sample.signatures', 'br_movie', 'br_phase_read',
                'br_cadence_attr', 'br_opaque_frame', 'drm_fb_blit'}
    assert required <= names
    signatures = b''.join(struct.pack('<Q', int(r['signature'], 16))
                          for r in json.loads(REFERENCE.read_bytes())['frames'])
    assert image.count(signatures) == 1
    return dict(same_config=True, table_bytes=len(signatures), linked_symbols=sorted(required))


def simulated_capture(folder):
    compiled, hashes = profile_data('movie-vector')
    old, baseline = profile_data('opaque-vector')
    assert hashes == baseline and compiled['policy_sha256'] == old['policy_sha256']
    before = old['pinned_source_sha256']
    after = compiled['pinned_source_sha256']
    assert before.keys() == after.keys()
    delta = sorted(n for n in after if after[n] != before[n])
    assert delta == ['handoff/ram14/observer.h', 'handoff/ram14/physical_entry.h',
                     'handoff/ram14/physical_handoff16.h']
    phases = stream(128, 'full') + trailer(128).replace(b'7000000,2', b'3700000,1')
    tags = [103, 0] + list(range(1, 103)) + list(range(62, 86))
    movie = b'BRMOVIE/1 128 6450000000 ' + b' '.join(str(t).encode() for t in tags) + b'\n'
    wire = (b'BRDISPLAY/2 BEGIN kernel=21\nBRDISPLAY/2 STATE outcome=applied-stable\n'
            b'BRDISPLAY/2 CONTINUE\n' + phases + movie)

    def staging(preflight, volumes, after_staged):
        assert {v.name: v.sha for v in volumes} == hashes
        replay = Replay(wire)
        after_staged(replay, {'marker': 'synthetic #21 STAGED', 'staged': True})
        assert not replay.rx.read() and replay.tx.getvalue() == b'BRDISPLAY/2 READY\nBRDISPLAY/2 ACK\n'
        return {'staged': True}

    with patch.object(capture, 'capture_staged', staging):
        assert prepare_run.collect(folder) == 0
    d = folder/'capture'
    assert (d/'phase-wire.bin').read_bytes() == phases and (d/'movie-wire.bin').read_bytes() == movie
    report = json.loads((d/'run.json').read_bytes())
    assert report['movie_measurable'] and report['phase_measurable'] and report['known_movie_samples'] == 126
    assert report['kernel_build'] == 21 and report['volume_sha256'] == hashes
    measured = json.loads((d/'phases.json').read_bytes())
    assert measured['kernel_build'] == 21 and measured['phases']['paired_intervals'] == 127
    rows = json.loads((d/'movies.json').read_bytes())['rows']
    assert [r['tag'] for r in rows] == tags
    assert rows[0]['kind'] == 'sampled-black' and rows[1]['kind'] == 'unknown'
    assert rows[2]['movie'] == 'part0/poweron_00.png' and rows[63]['movie'] == 'part1/poweron_100.png'
    return dict(launcher_delta=delta, volume_sha256=hashes, simulated_observations=len(rows),
                simulated_known=126, original_timing_wire_preserved=True)


def check(tmp):
    link = check_kernel()
    a, old, afiles = fixture(tmp, 'opaque-vector', 20)
    opaque_capture(tmp/'opaque-vector')
    b, new, bfiles = fixture(tmp, 'movie-vector', 21)
    assert a['policy_sha256'] == b['policy_sha256'] and a['volume_manifest_sha256'] == b['volume_manifest_sha256']
    assert old['inherited_sections'] == new['inherited_sections'] and old['cmdline_delta'] == new['cmdline_delta']
    assert afiles.keys() == bfiles.keys() and all(afiles[f][0] == bfiles[f][0] for f in afiles)
    delta = sorted(f for f in afiles if afiles[f] != bfiles[f])
    assert delta == ['fixtures/self.pin', 'init']
    return dict(link=link, fixture_20=a, fixture_21=b, ramdisk_delta=delta, installer_validation=True,
                physical_execution=False, simulated=simulated_capture(tmp/'movie-vector'))


if __name__ == '__main__':
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    out = parser.parse_args().output.resolve()
    if out.parent != HERE or out.exists() or not __debug__:
        parser.error('Use a new output in this folder with assertions enabled')
    with TemporaryDirectory(dir=HERE) as tmp:
        result = check(Path(tmp))
    with out.open('x') as f:
        json.dump(result, f, indent=2)
        f.write('\n')
    print(json.dumps(result['simulated']))
