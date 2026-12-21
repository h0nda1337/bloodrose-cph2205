"""Render only the #22 observer. The #21 input is the CPU groups launcher."""
import argparse
from hashlib import sha256
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
PARENT = ROOT / "android-cpu-groups-01/launcher-01"
PARENT_SHA = "1a42f34191cf2202b518c2ff8471b7bfce6610a6c6c28eb2d8b1e29316c23d83"
FILE = "handoff/ram14/observer.h"
BASE = PARENT / "source" / FILE
CONTROL = ROOT / "drm-movie-observer-01/launcher-01/source" / FILE
PIN = "099f279bcaeae76ac3b70712ce9e3c0ec537469d15b5ba054d5cbae6a163affa"
ABI = ROOT / "drm-cpu-probe-01/cpu_record.h"
ABI_SHA = "79168fdfcd62467affabf22af80ca3729f83f0f8580893856bc04cd7dd01c27d"
USB = HERE / "cpu_usb.h"


def once(text, old, new):
    if text.count(old) != 1:
        raise ValueError("Changed #21 observer anchor: " + old)
    return text.replace(old, new)


def render():
    receipt = (PARENT / "compile.json").read_bytes()
    baseline = BASE.read_bytes()
    if (sha256(receipt).hexdigest() != PARENT_SHA or
            json.loads(receipt)["pinned_source_sha256"][FILE] != PIN or
            sha256(baseline).hexdigest() != PIN or baseline != CONTROL.read_bytes()):
        raise ValueError("Expected the unchanged CPU profile and #21 observer")
    abi = ABI.read_bytes()
    if sha256(abi).hexdigest() != ABI_SHA:
        raise ValueError("Unexpected CPU protocol header")
    extra = once(USB.read_bytes().decode(), '#include "cpu_record.h"', abi.decode())
    start = "/* Only called after a checked phase record"
    old = '    (void)brcad_send(line);\n    return;\nunavailable:\n    (void)brcad_send("BRMOVIE/1 unavailable\\n");'
    text = once(baseline.decode(), old, old.replace("(void)brcad_send(line);",
                                                   "if (!brcad_send(line)) br_cpu_send(&movie);"))
    return once(text, start, extra + "\n" + start).encode()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    data = render()
    if args.output:
        with args.output.open("xb") as out:
            out.write(data)
    print(sha256(data).hexdigest())
