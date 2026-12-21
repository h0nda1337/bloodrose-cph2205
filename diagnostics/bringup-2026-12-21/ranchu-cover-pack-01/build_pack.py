"""Build the isolated Android ARM64 compositor using E's original recipe."""
import argparse
import json
from pathlib import Path
import sys
from unittest.mock import patch

from render_pack import BASE, BASE_PIN, E, HEADER, HERE, digest, new, read, require, verify

BUILDER = 'e1ef229de88bc99f3946c6ec680b8c58040beedbf3ca0015a830ed4b0d366bc1'
PIXEL_PIN = '5d258db75e23fd5507e381c03ca2d4ee8ece46172574485ca239c1a8900aad80'


def build(out, pixels):
    verify()
    proof = json.loads(read(pixels, PIXEL_PIN))
    require(proof['matched_e_output_bytes'] and proof['visible_rgb_pixels'] == 264384000 and
            proof['source_sha256']['test_pack.py'] == digest(HERE/'test_pack.py') and
            proof['source_sha256']['test-host/arm_neon.h'] == digest(HERE/'test-host/arm_neon.h'),
            'Incomplete model test')
    read(E/'build_e.py',BUILDER)
    sys.path.insert(0,str(E))
    import build_e
    with patch.object(build_e,'HERE',HERE):
        build_e.build(out,pixels)
    original = json.loads(read(BASE/'build.json',BASE_PIN))
    actual = json.loads((out/'build.json').read_bytes())
    name = original['binary']
    parent, child = BASE/name, out/name
    require(actual['source_sha256'] == original['source_sha256'] | {HEADER:digest(HERE/HEADER)} and
            actual['candidate_sha256'] == digest(child) != digest(parent) and
            actual['translation_units'] == original['translation_units'] == 28 and
            build_e.imports(child) == build_e.imports(parent) and build_e.needed(child) == build_e.needed(parent),
            'Unexpected production change or ABI')
    verify()


if __name__ == '__main__':
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('--output',type=Path,required=True)
    cli.add_argument('--pixels',type=Path,required=True)
    args = cli.parse_args()
    build(new(args.output.absolute()),args.pixels.absolute())
