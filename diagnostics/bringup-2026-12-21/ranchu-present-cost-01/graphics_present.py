"""Rebuild just the local diagnostic composer on top of physical E."""
from pathlib import Path
import sys
import json

HERE=Path(__file__).resolve().parent
ROOT=HERE.parent
sys.path.insert(0,str(ROOT/'drm-cadence-01'))
from graphics import build
from package_pair import read_pinned

BUILD='f38cca2344ec2791bd2bd746d8e6b9347d25b7b602da822507584c01ebc14216'
if __name__=='__main__':
    compiled=json.loads(read_pinned(HERE/'artifacts-01/build.json',BUILD))
    paths=json.loads((HERE/'paths-01.json').read_bytes())
    pixels=json.loads((HERE/'pixels-01.json').read_bytes())
    if (paths['build_sha256']!=BUILD or paths['display']['pairs_emitted']!=119 or
        pixels['source_sha256']!=compiled['source_sha256'] or
        sorted(pixels['matched_ids'])!=list(range(102)) or not pixels['all_pixels_oracle']):
        raise ValueError('Missing compositor tests')
    build(ROOT/'drm-cadence-01/graphics-present-01',
          manifest_file=ROOT/'drm-cadence-01/graphics-vector-01/manifest.json',
          manifest_pin='3961c2a8a61fbeee75827f843deea797cd2c797be5e36a22c7277d90b32bb6f2',
          candidate=HERE/'artifacts-01',candidate_receipt=BUILD,
          old_elf=compiled['parent_sha256'],new_elf=compiled['candidate_sha256'])
