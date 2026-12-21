#!/usr/bin/env python3
"""Generate the #17 simpledrm translation unit from the pinned stock #14 unit."""
import argparse
import hashlib
from pathlib import Path

HERE = Path(__file__).resolve().parent
PREVIOUS = HERE.parent / "cph2205-display-takeover-01"
parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("--source", required=True, type=Path)
parser.add_argument("--output", required=True, type=Path)
args = parser.parse_args()
contents = args.source.read_bytes()
if hashlib.sha256(contents).hexdigest() != "110a919a9388d162fc5d4acf755b065634905be7a19ef611f78210fdc89b9e2e":
    parser.error("expected the stock #14 translation unit")
source = contents.decode()
previous = (PREVIOUS / "handoff.h").read_text()
profile = (HERE / "profile.h").read_text()
helpers = previous[previous.index("struct br_maps {"):previous.index("static bool br_has_picture")]
include = previous[:previous.index("static bool br_takeover_requested;")]
glyph = (HERE.parent / "cph2205-display-takeover-02/glyph.h").read_text()
code = "\n".join([include, profile, helpers, glyph, (HERE / "observe.h").read_text(),
                  (HERE / "histogram.h").read_text(), (HERE / "control.h").read_text()])
for before, after in [
        ("struct simpledrm_device {", "struct simpledrm_device {\n\tstruct mutex br_lock;\n\tbool br_done;\n\tchar br_status[2048];\n\tchar br_observed[1250];"),
        ("static int simpledrm_probe(", code + "\nstatic int simpledrm_probe("),
        ("\tdrm_fbdev_generic_setup(dev, color_mode);", "\tdrm_fbdev_generic_setup(dev, color_mode);\n\tbr_control_register(pdev, sdev);")]:
    if source.count(before) != 1:
        parser.error("unexpected hook location")
    source = source.replace(before, after)
with args.output.open("x", encoding="utf-8", newline="\n") as file:
    file.write(source)
print(hashlib.sha256(args.output.read_bytes()).hexdigest(), args.output)
