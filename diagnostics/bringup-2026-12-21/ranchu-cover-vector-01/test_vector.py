"""Compare the ARM-compatible vector path with the complete existing movie oracle."""
import argparse
import ctypes as ct
import hashlib
import json
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "ranchu-cover-direct-source-lab-01"))
import test_direct as lab


def library(directory):
    source = (lab.HERE / "direct.cpp").read_text()
    source = lab.replace(source,'#include "direct.generated.h"','#include "DirectMovieCover.h"')
    source = lab.replace(source,"int(DirectTint(", "int(direct::DirectTint(")
    source = lab.replace(source,"destination, destinationPitch));","destination, destinationPitch, destinationBytes));")
    # Never allow a missing system digest provider to hide a vector-path
    # failure under a successful scalar fallback in the host comparison.
    source = lab.replace(source,"if (!mode || result !=", "if (mode && result == int(ContentTint::Layout)) return -2;\n  if (!mode || result !=")
    source_file = directory / "test.cpp"
    source_file.write_text(source)
    target = directory / "test.so"
    subprocess.run(["clang++-19","-std=c++17","-O2","-Wall","-Werror","-Wextra","-fPIC","-shared",
                    "-I",str(HERE),"-I",str(lab.REVIEW),"-I",str(lab.COMMON),"-I",str(lab.COPY),
                    str(source_file),"-o",str(target)],check=True)
    run = ct.CDLL(str(target)).run
    run.argtypes=[ct.c_int,ct.c_void_p,ct.c_uint64,ct.c_uint,ct.c_uint,ct.c_void_p,ct.c_uint64,
                  ct.c_uint,ct.c_uint,ct.c_uint,ct.c_int,ct.POINTER(ct.c_double)]
    run.restype=ct.c_int
    return run


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output",required=True,type=Path)
    parser.add_argument("--repeats",type=int,choices=range(1,10),default=3)
    args = parser.parse_args()
    lab.library = library
    lab.main(args)
    receipt = json.loads(args.output.read_bytes())
    receipt["source_sha256"] = {p.name:hashlib.sha256(p.read_bytes()).hexdigest()
        for p in (HERE/"DirectMovieCover.h",HERE/"test_vector.py",lab.HERE/"test_direct.py",lab.HERE/"direct.cpp")}
    receipt["direct_ms"] = "Full HWC pixel path with vectorized filter, including content recognition"
    args.output.write_text(json.dumps(receipt,indent=2)+"\n")
