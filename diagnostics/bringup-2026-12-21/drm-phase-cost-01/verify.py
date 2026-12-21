"""Run isolated host tests, replay #18 wire data and cross-compile the driver."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import re
import shlex
import subprocess as sp
from tempfile import TemporaryDirectory

from measure import decode
from receive import BEGIN, Decoder
from render import HERE, ROOT, KERNEL_SHA, OBSERVER_SHA, kernel, observer, pinned

CACHE = Path("/opt/bloodrose/build/kernel18-display-cadence-01/out-copy")
BUILD_FLAGS = CACHE / "drivers/gpu/drm/tiny/.simpledrm.o.cmd"


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def cross_compile(stage, generated):
    source = stage / "simpledrm.c"
    source.write_text(generated)
    target = stage / "simpledrm.o"
    args = shlex.split(BUILD_FLAGS.read_text().splitlines()[0].split(" := ", 1)[1])
    out = args.index("-o") + 1
    if (args[out] != "drivers/gpu/drm/tiny/simpledrm.o" or
            not args[out+1].endswith("/tiny/simpledrm.c") or
            "-Werror" not in args or "--target=aarch64-linux-gnu" not in args):
        raise ValueError("Unexpected #18 kernel build flags")
    args[out:out+2] = [str(target), str(source)]
    args = [flag for flag in args if not flag.startswith("-Wp,-MMD,")]
    # Keep the random temporary directory out of debug info and __FILE__.
    args.append(f"-ffile-prefix-map={stage}/=bloodrose/phase-cost/")
    sp.run(args, cwd=CACHE, check=True)
    info = sp.check_output(["llvm-readelf-19", "-h", target], text=True)
    symbols = sp.check_output(["llvm-nm-19", target], text=True)
    assert "AArch64" in info and all(name in symbols for name in
                                    ("br_phase_read", "br_phases", "br_cadence_ns"))
    assert "__BIN_ATTR(bloodrose_recovery_cadence, 0400, br_phase_read, NULL, PAGE_SIZE)" in generated
    return {"driver_object_sha256": digest(target), "flags_sha256": digest(BUILD_FLAGS),
            "rendered_driver_sha256": digest(source), "architecture": "AArch64"}


def observer_elf(stage):
    # Use the immutable launcher sources so changes to the active D experiment
    # cannot alter the receiver under test.
    previous = ROOT / "drm-cadence-01/launcher-baseline-01"
    build = json.loads(pinned(previous / "compile.json",
                              "bd4c44efb22a08189219a79b844fdee16a686f2c4c0daed66bb99cb1b4ff192e"))
    base = ROOT / "physical-callback-compat17-01/compile-01/compile.json"
    flags = json.loads(pinned(base, build["physical_baseline_compile_sha256"]))["flags"]
    folder = stage / "launcher"
    header = "handoff/ram14/observer.h"
    if build["pinned_source_sha256"][header] != OBSERVER_SHA:
        raise ValueError("Different #18 observer in the launcher")
    for name, expected in build["pinned_source_sha256"].items():
        source = previous / "source" / name
        if digest(source) != expected:
            raise ValueError(f"Different #18 launcher input: {name}")
        destination = folder / name
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes(observer().encode() if name == header else source.read_bytes())

    def windows(path):
        return sp.check_output(["wslpath", "-w", path], text=True).strip()

    zig = ROOT / "tools/zig/zig-x86_64-windows-0.17.1/zig.exe"
    target = stage / "test-physical-init"
    sp.run([zig, *flags, "-I", windows(folder), windows(folder / "handoff/ram14/physical_ram14.c"),
            windows(folder / "handoff/transition/transition.c"), "-o", windows(target)], check=True)
    info = sp.check_output(["llvm-readelf-19", "-hl", target], text=True)
    assert "AArch64" in info and "INTERP" not in info
    assert b"BRBLIT/1 " in target.read_bytes() and b"BRCAD/1 END" in target.read_bytes()
    return {"observer_sha256": digest(folder / header), "static_aarch64_linked": True,
            "elf_bytes": target.stat().st_size, "retained": False}


def replay_hardware():
    comparison = ROOT / "drm-cadence-01/physical-comparison-01.json"
    report = json.loads(comparison.read_bytes())
    rows = {}
    for case, arm in [("baseline", "baseline"), ("candidate", "fast")]:
        path = ROOT / f"physical-kernel18-cadence-{arm}-02/receiver/cadence.jsonl"
        assert digest(path) == report["evidence"][case]["cadence.jsonl"]
        wire = []
        for line in path.read_bytes().splitlines():
            event = json.loads(line)
            if event["event"] == "begin":
                wire.append(BEGIN)
            elif event["event"] == "enforcing":
                wire.append(f"BRCAD/1 ENFORCING from_ns={event['from_ns']}\n".encode())
            elif event["event"] == "samples":
                times = " ".join(map(str, event["monotonic_ns"]))
                wire.append(f"BRCAD/1 S {event['first']} {times}\n".encode())
            elif event["event"] == "end":
                count = event["statistics"]["valid_updates"]
                wire.append(f"BRCAD/1 END reason={event['reason']} count={count}\n".encode())
            else:
                raise ValueError("Unexpected historical event")
        result = decode(wire)
        assert result["phases"] is None and result["cadence"]["statistics"] == report[case]
        rows[case] = {"sha256": digest(path), "cadence": result["cadence"]["statistics"],
                      "phases": None}
    return rows


def host_tests(stage, generated):
    # Use the driver's actual clip accumulator, completion ledger and sysfs callback.
    excerpt = generated[generated.index("#define BR_CADENCE_CAP "):
                        generated.index("static struct bin_attribute br_cadence_attr =")]
    excerpt = re.sub(r"^#include <linux/(?:fs|mm)\.h>$", "", excerpt, flags=re.MULTILINE)
    (stage / "kernel_test.h").write_text(excerpt)
    (stage / "observer.h").write_text(observer())
    binary = stage / "test_host"
    sp.run(["cc", "-std=c11", "-O2", "-Wall", "-Wextra", "-Werror", "-Wno-unused-function",
            "-Wno-unused-parameter", "-fsanitize=undefined", "-fno-sanitize-recover=undefined",
            "-I", stage, HERE / "test_host.c", "-o", binary], check=True)
    fixtures = {}
    for case in ["full", "partial", "empty", "drift", "policy", "error", "overlap", "overflow", "long"]:
        raw = sp.check_output([binary, case], timeout=5).splitlines(keepends=True)
        parsed = decode(raw)
        legacy = Decoder()
        for line in raw:
            terminal = legacy.take(line)
            if legacy.end:
                break
        assert terminal == parsed["cadence"]
        phases = parsed["phases"]
        if case in {"drift", "policy", "empty"}:
            assert phases is None
            assert terminal["measurable"] == (case == "drift")
        else:
            expected = {"full": 127, "partial": 11, "long": 11}.get(case, 9)
            assert phases["paired_intervals"] == expected
            assert phases["drm_fb_blit"]["median_ms"] == 7.0
            assert phases["outside_drm_fb_blit"]["median_ms"] == 43.0
            assert all(row["clips"] == 2 for row in phases["samples"])
            if case == "long":
                assert phases["samples"][5]["blit_ns"] == 7957000000
            else:
                assert phases["blit_fraction_of_observed_span"] == .14
        fixtures[case] = {"end": terminal["reason"],
                          "paired_intervals": phases["paired_intervals"] if phases else None}
        if case == "partial":
            sample = raw
    trailer = sample[-1]
    corrupt = [b"BRBLIT/1 12 1 12,2\n", trailer[:-1], trailer.replace(b" 12 ", b" 13 ", 1),
               trailer.replace(b"7000000,2", b"0,2", 1), trailer.replace(b"7000000,2", b"1,256", 1),
               trailer.replace(b"7000000,2", b"281474976710656,2", 1),
               trailer.replace(b"7000000,2", b"50000001,2"), trailer.replace(b" 7000000,2", b"", 1)]
    for bad in corrupt:
        try:
            decode(sample[:-1] + [bad])
        except ValueError:
            continue
        raise AssertionError("Accepted malformed phase telemetry")
    # Cross-boundary, then two valid intervals. Only their second endpoint's
    # clip total enters the decomposition.
    boundary = [BEGIN, b"BRCAD/1 ENFORCING from_ns=15\n", b"BRCAD/1 S 0 10 20 30 40\n",
                b"BRCAD/1 END reason=deadline count=4\n", b"BRBLIT/1 4 40 4,1 6,1 1,1 2,1\n"]
    paired = decode(boundary)["phases"]
    assert [s["index"] for s in paired["samples"]] == [2, 3]
    assert paired["drm_fb_blit"]["total_ns"] == 3 and paired["outside_drm_fb_blit"]["total_ns"] == 17
    return {"observer_sha256": digest(stage / "observer.h"), "cases": fixtures,
            "invalid_trailers_rejected": len(corrupt), "synthetic_blit_ns": 7000000,
            "synthetic_non_blit_ns": 43000000, "enforcement_boundary_verified": True}


def verify(output):
    if output.parent != HERE or output.exists():
        raise ValueError("Use a fresh result in this experiment")
    with TemporaryDirectory(dir=HERE) as work:
        stage = Path(work)
        generated = kernel()
        evidence = {
            "scope": "Offline driver object, host observer tests and #18 historical stream replay",
            "base_source_sha256": KERNEL_SHA, "base_observer_sha256": OBSERVER_SHA,
            "cross_build": cross_compile(stage, generated),
            "launcher": observer_elf(stage),
            "synthetic": host_tests(stage, generated),
            "historical": replay_hardware(),
            "kernel_linked": False, "phone_used": False, "vm_started": False,
            "physical_phase_costs_observed": False,
        }
    with output.open("x", encoding="utf-8") as target:
        json.dump(evidence, target, indent=2)
        target.write("\n")
    print("AArch64 object, synthetic observer tests and #18 historical replay passed")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True, type=Path)
    verify(parser.parse_args().output.resolve())
