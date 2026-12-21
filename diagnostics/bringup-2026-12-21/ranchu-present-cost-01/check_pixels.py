"""Check all 102 full-frame outputs, fingerprint indices and negative controls."""
import argparse
import ctypes as ct
import json
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
from types import SimpleNamespace

from render_present import HERE, FILES, baseline, digest, instrument, replace
from test_vector import lab


def oracle(root, src, ids):
    text = (lab.HERE / "direct.cpp").read_text()
    text = replace(text, '#include "direct.generated.h"', '''#include "DirectMovieCover.h"
static int matched = -1;
extern "C" int get_id(){ return matched; }''')
    text = replace(text, "  const auto start =", "  matched = -1;\n  const auto start =")
    text = replace(text, "result = int(DirectTint(", """::bloodrose::cost::Record cost;
    cost.begin(true);
    result = int(direct::DirectTint(""")
    text = replace(text, "destination, destinationPitch));", """destination, destinationPitch, destinationBytes, cost));
    matched = cost.id;
    if (result == int(ContentTint::Covered)) {
        if (cost.id < 0 || cost.id >= 102 || !cost.flushBegin || cost.flushBegin > cost.exteriorBegin ||
            cost.exteriorBegin > cost.digestBegin || cost.digestBegin > cost.scaleBegin ||
            cost.scaleBegin > cost.scaleEnd) return -3;
    } else if (cost.id != -1) return -4;""")
    text = replace(text, "if (!mode || result !=", "if (mode && result == int(ContentTint::Layout)) return -2;\n  if (!mode || result !=")
    (root / "test.cpp").write_text(text)
    lib = root / "test.so"
    subprocess.run(["clang++-19", "-std=c++17", "-O2", "-Wall", "-Wextra", "-Werror", "-fPIC", "-shared",
                    "-I", str(src), str(root / "test.cpp"), "-o", str(lib)], check=True)
    native = ct.CDLL(str(lib))
    native.run.argtypes = [ct.c_int, ct.c_void_p, ct.c_uint64, ct.c_uint, ct.c_uint, ct.c_void_p, ct.c_uint64,
                           ct.c_uint, ct.c_uint, ct.c_uint, ct.c_int, ct.POINTER(ct.c_double)]
    native.run.restype = ct.c_int

    def tested(*args):
        decision = native.run(*args)
        if args[0] == 1:
            if decision == 5:
                ids.append(native.get_id())
            elif native.get_id() != -1:
                raise ValueError("Unknown content received a frame identity")
        return decision
    return tested


def main(out):
    if out.parent != HERE or out.exists():
        raise ValueError("Expected fresh local output")
    with TemporaryDirectory() as temp:
        folder = Path(temp)
        src = folder / "hwc3"
        baseline(src)
        instrument(src)
        ids = []
        lab.library = lambda path: oracle(path, src, ids)
        result = folder / "results.json"
        lab.main(SimpleNamespace(output=result, repeats=1))
        report = json.loads(result.read_bytes())
        filenames = [line.split(" // ")[1] for line in (src / "bootanimation-rgb-fingerprints.h").read_text().splitlines()
                     if "poweron_" in line]
        names = [r["frame"] for r in report["measurements"]]
        if (sorted(ids) != list(range(102)) or filenames != sorted(names)
                or [filenames[i] for i in ids] != names or not report["all_pixels_oracle"]):
            raise ValueError("Frame ID or output regression")
        report["source_sha256"] = {n: digest(src / n) for n in FILES}
        report["matched_ids"] = ids
        report["ordered_stage_times_checked"] = 102
        with out.open("x") as output:
            json.dump(report, output, indent=2)
            output.write("\n")
        print("PASS all 102 panel outputs, frame identities, timing order and four rejection cases")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    main(parser.parse_args().output.resolve())
