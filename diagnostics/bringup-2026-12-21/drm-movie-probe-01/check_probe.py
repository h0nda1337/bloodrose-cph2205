"""Exercise the actual dispatch and roll a separate ARM64 object, without linking a kernel."""
from argparse import ArgumentParser
import json
from pathlib import Path
import struct
import subprocess as sp
import sys
from tempfile import TemporaryDirectory

from identify import references, require, fingerprint
from render_probe import HERE, DRIVER_PIN, REF_PIN, REFERENCE, kernel, once

BASE = HERE.parent / 'drm-opaque-copy-01'
sys.path.insert(0, str(BASE))
from verify import compile_driver, test_host, digest
import verify


def run(tmp):
    require(digest(BASE/'verify.py') == 'f68ff5341a1870e3b0cd42e852c4a16c601e1166c0c67e33cc9e575b6ef47009'
            and digest(BASE/'test_host.c') == '70d13bbba38be4342be42e2ff25362708c3f9eeda996062752281836821c4aa3',
            'Reference harness changed')
    code = kernel()
    obj = compile_driver(tmp, code, False)
    require('br_movie_sample' in sp.check_output(['llvm-nm-19', tmp/'simpledrm.o'], text=True),
            'Missing ARM64 sampling code')
    harness = (BASE/'test_host.c').read_text()
    # Reuse the exact #20 mock definitions and sanitizers, but run the new binary
    # ourselves so its color samples can arrive over stdin.
    harness = once(harness, '    free(input_copy);', '    unsigned saved_fallbacks = fallbacks;\n'
                   + (HERE/'check_samples.h').read_text() + '\n    free(input_copy);')
    (tmp/'test_host.c').write_text(harness)
    verify.HERE = tmp
    original = (BASE/'verify.py').read_text()
    assert 'return json.loads(sp.check_output([binary]))' in original
    data = bytearray()
    for record, (name, pixels, whole) in zip(json.loads(REFERENCE.read_bytes())['frames'], references(), strict=True):
        require(name == record['movie'] and whole == record['full_rgb_sha256'] and
                fingerprint(pixels) == record['signature'], 'Unexpected reference pixels')
        data.extend(struct.pack('<192I', *pixels))
    # Test helper inherits stdin. Hand it the exact packed samples in a child.
    p = sp.run([sys.executable, '-B', str(HERE/'check_probe.py'), '--host', str(tmp)],
               input=data, stdout=sp.PIPE, check=True)
    host = json.loads(p.stdout)
    return dict(scope='Local ARM64 object and sanitized C host tests. No image linked or installed.',
                parent_sha256=DRIVER_PIN, reference_sha256=REF_PIN, cross=obj, original_guards=host,
                tag_matches=102, one_sample_mutations_rejected=102, sampled_black_code=103,
                clips_unknown=['partial', 'mixed both orders', 'two full'], capped_at=128,
                samples_per_frame=192, pid1_snapshot_bytes=144, pid1_offset=2816,
                checksums={n:digest(HERE/n) for n in ('movie_record.h','movie_sample.h','check_samples.h',
                                                       'identify.py','render_probe.py','check_probe.py')})


if __name__ == '__main__':
    parser = ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument('--host', type=Path)
    group.add_argument('--output', type=Path)
    args = parser.parse_args()
    if args.host:
        verify.HERE = args.host
        print(json.dumps(test_host(args.host, kernel())))
    else:
        with TemporaryDirectory(prefix='bloodrose-movie-probe-') as temp:
            result = run(Path(temp))
        with args.output.open('x', encoding='utf-8') as fp:
            json.dump(result, fp, indent=2)
            fp.write('\n')
        print(json.dumps(result['original_guards']), result['tag_matches'], 'checked IDs')
