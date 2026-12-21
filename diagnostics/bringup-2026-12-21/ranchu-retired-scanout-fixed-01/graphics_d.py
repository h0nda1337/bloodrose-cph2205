"""Rebuild the verified C graphics EROFS with the ARM64 public-entry fix."""

import argparse
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "drm-cadence-01"))
from graphics import build
from package_pair import ARMS


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    _, manifest, manifest_sha = ARMS["pool"]
    build(
        parser.parse_args().output.resolve(),
        manifest_file=manifest,
        manifest_pin=manifest_sha,
        candidate=HERE / "artifacts-01",
        candidate_receipt="0e4a8209ad9cebdc8e9befdf2ff012b8f3768629014a7af590d9fd9c7fa7a748",
        old_elf="c8c8de9f2812c8750580c6d121e82f369f6742e405acec6a577e853769bf240a",
        new_elf="428640aafddee2b95de212d85b776c14dce92821b5abb32ec6795273366bae63",
    )
