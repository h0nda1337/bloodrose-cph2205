#!/usr/bin/env python3
"""Emit a private derivative of the exact ACK #14 simpledrm translation unit."""
import argparse
import hashlib
from pathlib import Path

HERE = Path(__file__).resolve().parent
parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("--source", type=Path, required=True)
parser.add_argument("--output", type=Path, required=True)
args = parser.parse_args()
if args.source.resolve() == args.output.resolve():
    parser.error("select a separate output path")
original = args.source.read_bytes()
if hashlib.sha256(original).hexdigest() != "110a919a9388d162fc5d4acf755b065634905be7a19ef611f78210fdc89b9e2e":
    parser.error("unrecognized simpledrm source; expected ACK #14")
source = original.decode()
anchor = "static void simpledrm_primary_plane_helper_atomic_update("
call = "\t\t\t    fb, &damage);"
if source.count(anchor) != 1 or source.count(call) != 1:
    parser.error("unexpected simpledrm hook location")
body = (HERE / "profile.h").read_text() + "\n" + (HERE / "handoff.h").read_text()
source = source.replace(anchor, body + "\n" + anchor)
source = source.replace(call, call + "\n\t\tbr_first_picture(sdev, &dst_clip);")
with args.output.open("x", encoding="utf-8", newline="\n") as f:
    f.write(source)
print(hashlib.sha256(args.output.read_bytes()).hexdigest(), args.output)
