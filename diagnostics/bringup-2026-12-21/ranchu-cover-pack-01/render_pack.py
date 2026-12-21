"""Derive the narrow RGB packing change from the verified E filter."""
from hashlib import sha256
from pathlib import Path
import json
import sys

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
E = ROOT / 'ranchu-cover-vector-01'
LAB = ROOT / 'ranchu-cover-direct-source-lab-01'
PROFILE = ROOT / 'ranchu-bootanimation-cover-profile-01'
HEADER = 'DirectMovieCover.h'
BASE = E / 'artifacts-01'
BASE_PIN = 'd3720bbae17fcffd9d11af46e817f3b93d96e60abfcb9454178d2639c71298a3'
ORIGINAL = '66317f82b73c9d6ad50402a586031ed3b71e395c2ed2f3499e13ead25bb20afc'
ORACLE = '453583dc45769f7a3e536de25230f6bc329847ca0ece4a7c8652ecbc20472e1d'
OLD = b'''            for (int x = 0; x < 720; ++x)
                __builtin_memcpy(rgb.data()+x*3,row+x*4,3);'''
NEW = b'''            // Load exactly 16 interleaved RGBA/X pixels. Hash RGB only,
            // preserving the byte order used by all 102 movie digests.
            static_assert(720 % 16 == 0);
            for (int x = 0; x < 720; x += 16) {
                const uint8x16x4_t rgba = vld4q_u8(row + x*4);
                const uint8x16x3_t triplets{{rgba.val[0], rgba.val[1], rgba.val[2]}};
                vst3q_u8(rgb.data() + x*3, triplets);
            }'''


def require(ok, why):
    if not ok:
        raise ValueError(why)


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def read(path, pin):
    data = path.read_bytes()
    require(path.resolve() == path and sha256(data).hexdigest() == pin, 'Unexpected input '+str(path))
    return data


def render():
    report = json.loads(read(BASE/'build.json',BASE_PIN))
    require(report['source_sha256'][HEADER] == ORIGINAL and digest(BASE/report['binary']) ==
            report['candidate_sha256'] == '80dc399e427aca67c313b73d142a809938af345f0527e7a4c6653b192ab7c8cd',
            'Unexpected E compositor')
    src = read(E/HEADER, ORIGINAL)
    require(src == read(BASE/'review-source'/HEADER, ORIGINAL), 'Unexpected E filter')
    anchor = b'#include "SimpleDrmCopy.h"\n'
    require(src.count(OLD) == src.count(anchor) == 1, 'Unexpected E packing loop')
    return src.replace(anchor, anchor+b'#include <arm_neon.h>\n').replace(OLD, NEW)


def verify():
    require(render() == (HERE/HEADER).read_bytes(), 'Unexpected source change')


def new(path):
    require(path.parent == HERE and path.resolve() == path and not path.exists(), 'Use a new local output')
    return path


if __name__ == '__main__':
    with new(HERE/HEADER).open('xb') as output:
        output.write(render())
    verify()
    print(digest(HERE/HEADER))
