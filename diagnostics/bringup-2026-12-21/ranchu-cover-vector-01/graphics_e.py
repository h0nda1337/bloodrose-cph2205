"""Repack D with only the verified, vectorized HWC ELF replaced."""
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent/"drm-cadence-01"))
from graphics import build
from package_pair import ARMS

if __name__ == "__main__":
    _, manifest, pin = ARMS["pool-fixed"]
    build(HERE.parent/"drm-cadence-01/graphics-vector-01",
          manifest_file=manifest,manifest_pin=pin,candidate=HERE/"artifacts-01",
          candidate_receipt="d3720bbae17fcffd9d11af46e817f3b93d96e60abfcb9454178d2639c71298a3",
          old_elf="428640aafddee2b95de212d85b776c14dce92821b5abb32ec6795273366bae63",
          new_elf="80dc399e427aca67c313b73d142a809938af345f0527e7a4c6653b192ab7c8cd")
