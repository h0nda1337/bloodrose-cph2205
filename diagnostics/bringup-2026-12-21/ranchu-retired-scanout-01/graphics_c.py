"""Build the C EROFS directly from the measured B volume in a private WSL mount namespace."""
import argparse
from pathlib import Path
import sys

HERE=Path(__file__).resolve().parent
CADENCE=HERE.parent/"drm-cadence-01"
sys.path.insert(0,str(CADENCE))
from graphics import build
from package_pair import ARMS

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--receipt-sha256",required=True)
    p.add_argument("--composer-sha256",required=True)
    p.add_argument("--output",type=Path,required=True)
    args=p.parse_args()
    _,manifest,pin=ARMS["fast"]
    build(args.output.resolve(),manifest_file=manifest,manifest_pin=pin,candidate=HERE/"artifacts-01",
          candidate_receipt=args.receipt_sha256,old_elf="bc8e24bace8b1b46fc3d9b352c15f4ca3777977a4b2e88b748ca6dd84e8603cd",
          new_elf=args.composer_sha256)
