"""Check the exact copy path, legacy fallback markers and AArch64 generated code."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import re
import shlex
import subprocess as sp
from tempfile import TemporaryDirectory

from render import BASE, BASE_SHA, HERE, HOOK, kernel

BUILD = Path("/opt/bloodrose/build")
CACHE = BUILD / BASE.name / "out-copy"
FLAGS = CACHE / "drivers/gpu/drm/tiny/.simpledrm.o.cmd"
HELPER = BUILD / "selinux-xattr-kernel-11/source/drivers/gpu/drm/drm_format_helper.c"
FLAGS_SHA = "0af33b23eeeade5ab1e6c221ec55969d5176232038e654e3ddd7016cd9f6b4d0"
HELPER_SHA = "d94dac34ba0da72c26e67806c2777e2381239d94e614f928326e0bd3ed0a2305"


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def require(condition, evidence):
    if not condition:
        raise ValueError(evidence)


def compile_driver(work, text, show):
    require(digest(FLAGS) == FLAGS_SHA, "Changed build flags")
    args = shlex.split(FLAGS.read_text().splitlines()[0].split(" := ", 1)[1])
    output = args.index("-o") + 1
    src, obj = work / "simpledrm.c", work / "simpledrm.o"
    src.write_text(text)
    require(args[output] == "drivers/gpu/drm/tiny/simpledrm.o" and
            args[output+1].endswith("/tiny/simpledrm.c") and
            "-Werror" in args and "--target=aarch64-linux-gnu" in args, "Unexpected #19 compiler")
    args[output:output+2] = [str(obj), str(src)]
    args = [a for a in args if not a.startswith("-Wp,-MMD,")]
    args.append(f"-ffile-prefix-map={work}/=bloodrose/opaque/")
    sp.run(args, cwd=CACHE, check=True)
    info = sp.check_output(["llvm-readelf-19", "-h", obj], text=True)
    code = sp.check_output(["aarch64-linux-gnu-objdump", "-d", "--disassemble=br_opaque_frame",
                            obj.name], cwd=work, text=True)
    if show:
        print(code)
    require("AArch64" in info and "<br_opaque_frame>:" in code and
            not re.search(r"\bbl[r]?\s", code) and
            len(re.findall(r"\bstr\s+x", code)) >= 4 and "0xff000000ff000000" in code,
            "Missing direct opaque stores or unexpected calls")
    return {"source_sha256": digest(src), "object_sha256": digest(obj), "flags_sha256": FLAGS_SHA,
            "architecture": "AArch64", "helper_disassembly_sha256": sha256(code.encode()).hexdigest()}


def segment(text, start, stop):
    begin = text.index(start)
    return text[begin:text.index(stop, begin)]


def test_host(work, code):
    require(digest(HELPER) == HELPER_SHA, "Reference kernel helper changed")
    ref = segment(HELPER.read_text(), "static void drm_fb_xrgb8888_to_argb8888_line(", "\n/**")
    record = segment(code, "#define BR_CADENCE_CAP ", "static ssize_t br_cadence_show(")
    record = re.sub(r"^#include <linux/(?:fs|mm)\.h>$", "", record, flags=re.MULTILINE)
    fast = segment(code, "static noinline bool br_opaque_frame(", HOOK)
    call = segment(code, "		if (br_opaque_frame(", "		copied = true;")
    (work / "reference.h").write_text(ref)
    (work / "implementation.h").write_text(record + fast)
    (work / "dispatch.h").write_text(call)
    binary = work / "host"
    sp.run(["gcc", "-std=gnu11", "-O2", "-Wall", "-Wextra", "-Werror",
            "-fsanitize=address,undefined", "-fno-sanitize-recover=all", "-fno-omit-frame-pointer",
            "-I", work, HERE / "test_host.c", "-o", binary], check=True)
    return json.loads(sp.check_output([binary]))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--show", action="store_true")
    parser.add_argument("--record", action="store_true")
    args = parser.parse_args()
    generated = kernel()
    with TemporaryDirectory() as first, TemporaryDirectory() as second:
        cross = compile_driver(Path(first), generated, args.show)
        require(cross == compile_driver(Path(second), generated, False), "Different isolated objects")
        tests = test_host(Path(first), generated)
    result = {"source_19_sha256": BASE_SHA, "reference_sha256": HELPER_SHA,
              "copy_fragment_sha256": digest(HERE / "opaque.h"), "cross_build": cross,
              "synthetic": tests, "physical_execution": False,
              "scope": "Only fully optimized updates have non-zero BRBLIT pairs. "
                       "Generic and mixed updates retain cadence but have a 0,0 timing pair."}
    if args.record:
        with (HERE / "verification.json").open("x") as out:
            json.dump(result, out, indent=2)
            out.write("\n")
    print(json.dumps(result, indent=2))
