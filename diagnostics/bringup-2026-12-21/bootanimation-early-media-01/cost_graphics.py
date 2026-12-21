"""Package the timing observer for a diskless VM, keeping the original movie."""
import argparse
from hashlib import sha256
import json
import sys
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'drm-cadence-01'))
from graphics import build


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--artifacts',required=True,type=Path)
    parser.add_argument('--receipt-sha256',required=True)
    args=parser.parse_args()
    src=args.artifacts.resolve()
    raw=(src/'build.json').read_bytes()
    if src.parent!=ROOT/'ranchu-frame-cost-01' or sha256(raw).hexdigest()!=args.receipt_sha256:
        raise ValueError('Wrong frame diagnostic')
    data=json.loads(raw)
    baseline='80dc399e427aca67c313b73d142a809938af345f0527e7a4c6653b192ab7c8cd'
    if data['parent_sha256']!=baseline or data['baseline_sha256']!=baseline:
        raise ValueError('Expected the E composer as the parent')
    if (src/data['binary']).read_bytes().count(b'BRHWCOST/1 n=')!=1:
        raise ValueError('Missing bounded timing event')
    build(ROOT/'drm-cadence-01/graphics-cost-01',
          manifest_file=ROOT/'drm-cadence-01/graphics-vector-01/manifest.json',
          manifest_pin='3961c2a8a61fbeee75827f843deea797cd2c797be5e36a22c7277d90b32bb6f2',
          candidate=src,candidate_receipt=args.receipt_sha256,old_elf=baseline,new_elf=data['candidate_sha256'])
