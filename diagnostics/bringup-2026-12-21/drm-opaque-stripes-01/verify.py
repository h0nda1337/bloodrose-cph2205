"""Host stress and AArch64 object only. No kernel linking, packaging or execution."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import re
import shlex
import subprocess as sp
from tempfile import TemporaryDirectory
from render import BASE, HERE, SOURCE_SHA, kernel, change, END

BUILD = Path("/opt/bloodrose/build")
CACHE = BUILD / BASE.name / "out-copy"
FLAGS = CACHE / "drivers/gpu/drm/tiny/.simpledrm.o.cmd"
FLAGS_SHA = "39032cbef253f856b1d71da87b6a5804427994841443160081f627397a6ef80c"
HELPER = BUILD / "selinux-xattr-kernel-11/source/drivers/gpu/drm/drm_format_helper.c"
HELPER_SHA = "d94dac34ba0da72c26e67806c2777e2381239d94e614f928326e0bd3ed0a2305"


def require(condition, message):
    if not condition:
        raise ValueError(message)


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def cross(work, text):
    require(digest(FLAGS) == FLAGS_SHA, "Unexpected #20 build flags")
    args = shlex.split(FLAGS.read_text().splitlines()[0].split(" := ", 1)[1])
    out = args.index("-o") + 1
    require(args[out] == "drivers/gpu/drm/tiny/simpledrm.o" and
            args[out+1].endswith("/tiny/simpledrm.c") and
            "-Werror" in args and "--target=aarch64-linux-gnu" in args, "Wrong target")
    source, obj = work / "simpledrm.c", work / "simpledrm.o"
    source.write_text(text)
    args[out:out+2] = [str(obj), str(source)]
    args = [a for a in args if not a.startswith("-Wp,-MMD,")]
    args.append(f"-ffile-prefix-map={work}/=bloodrose/stripes/")
    sp.run(args, cwd=CACHE, check=True)
    info = sp.check_output(["llvm-readelf-19", "-h", obj], text=True)
    machine = sp.check_output(["aarch64-linux-gnu-objdump", "-dr", obj], text=True)
    def function(name):
        return machine.split(f"<{name}>:\n", 1)[1].split("\n\n", 1)[0]
    stripe, worker, join = [function(n) for n in ("br_write_stripe", "br_stripe_worker", "br_parallel_copy")]
    require("AArch64" in info and "0xff000000ff000000" in stripe and
            len(re.findall(r"\bstr\s+x", stripe)) >= 4 and
            re.search(r"\bdsb\s+st\b", stripe) and
            re.search(r"<br_write_stripe>.*\bstlrb\s", worker, re.S) and
            re.search(r"flush_work.*\bldarb\s.*flush_work.*\bldarb\s", join, re.S) and
            re.search(r"cpus_read_unlock.*\bdsb\s+sy\b", join, re.S),
            "Missing stores, publication, join or barriers")
    return {"driver_sha256": digest(source), "object_sha256": digest(obj), "flags_sha256": FLAGS_SHA,
            "target": "AArch64", "stripe_barrier": "dsb st", "join_barrier": "dsb sy",
            "worker_handoff": "stlrb / ldarb", "linked": False}


def extract(code, start, stop):
    first = code.index(start)
    return code[first:code.index(stop, first)]


def host(work, code):
    require(digest(HELPER) == HELPER_SHA, "Unexpected reference")
    reference = extract(HELPER.read_text(), "static void drm_fb_xrgb8888_to_argb8888_line(", "\n/**")
    common = extract(code, "#define BR_CADENCE_CAP ", "static ssize_t br_cadence_show(")
    common = re.sub(r"^#include <linux/(?:fs|mm)\.h>$", "", common, flags=re.MULTILINE)
    body = extract(code, "static void br_release_stripes(", END)
    dispatch = extract(code, "		if (br_opaque_frame(", "		copied = true;")
    (work / "reference.h").write_text(reference)
    (work / "implementation.h").write_text(common + body)
    (work / "dispatch.h").write_text(dispatch)
    old = (HERE.parent / "drm-opaque-copy-01/test_host.c").read_text()
    harness = change(old, "    bool br_cadence_enabled;", "    bool br_cadence_enabled;\n"
                     "    struct workqueue_struct *br_stripes;")
    harness = change(harness, "static unsigned stores, fallbacks;", "static unsigned fallbacks;\n"
                     "#include \"thread_mock.h\"")
    harness = change(harness, "return now += 100;", "assert(!pending && !pinned && !held); return now += 100;")
    harness = change(harness, "++stores; *out = value;", "check_store(out); *out = value;")
    harness = change(harness, "struct drm_rect damage = rects[i], dst_clip = damage;",
                     "struct drm_rect damage = rects[i], dst_clip = damage; bool striped;")
    harness = change(harness, "&damage, &clip)", "&damage, &clip, &(bool){true})")
    harness = change(harness, "= { true, {WIDTH, HEIGHT},", "= { true, NULL, {WIDTH, HEIGHT},")
    harness = change(harness, "    verify_options(device, fb, shadow.data[0]);",
                     "    struct platform_device pdev = {0}; base = destination;\n"
                     "    br_prepare_stripes(&pdev, &device); assert(device.br_stripes);\n"
                     "    verify_options(device, fb, shadow.data[0]);")
    harness = change(harness, "    free(input_copy); free(source); free(a); free(b);",
                     "#include \"stress.h\"\n    free(input_copy); free(source); free(a); free(b);")
    (work / "host.c").write_text(harness)
    binary = work / "host"
    sp.run(["gcc", "-std=gnu11", "-O2", "-Wall", "-Wextra", "-Werror", "-pthread",
            "-fsanitize=address,undefined", "-fno-sanitize-recover=all", "-fno-omit-frame-pointer",
            "-I", HERE, "-I", work, work / "host.c", "-o", binary], check=True)
    return [json.loads(line) for line in sp.check_output([binary], timeout=100).splitlines()]


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--object-only", action="store_true")
    parser.add_argument("--record", action="store_true")
    options = parser.parse_args()
    code = kernel()
    with TemporaryDirectory() as first, TemporaryDirectory() as second:
        output = {"parent_driver": SOURCE_SHA, "cross": cross(Path(first), code)}
        if not options.object_only:
            require(output["cross"] == cross(Path(second), code), "Different isolated objects")
            output["host"] = host(Path(first), code)
            output["physical_execution"] = False
            if options.record:
                with (HERE / "verification.json").open("x") as out:
                    json.dump(output, out, indent=2)
                    out.write("\n")
                (HERE / "simpledrm.o").write_bytes((Path(first) / "simpledrm.o").read_bytes())
    print(json.dumps(output, indent=2))
