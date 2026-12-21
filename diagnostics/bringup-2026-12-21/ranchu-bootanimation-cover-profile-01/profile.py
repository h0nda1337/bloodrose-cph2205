"""Benchmark the physical movie filter on the local CPU. No display/USB device is opened."""

import argparse
import ctypes as C
from hashlib import sha256
import json
import os
from pathlib import Path
import platform
import statistics
import subprocess
import sys
from tempfile import TemporaryDirectory

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
BASE = ROOT / "ranchu-bootanimation-cover-17088453-01"
REVIEW = BASE / "artifacts-01/review-source"
COMMON = Path("/opt/bloodrose/build/ranchu-bootanimation-scanout-palette-17088453-01/source/goldfish-opengl/system/hwc3")
sys.path.insert(0, str(ROOT / "simpledrm-vm-panel-01"))
from verify_panel_cover import bloodrose_palette, cover_frame, movie_archive, panel_frame, PngReader, ZIP_SHA256


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def substitute(text, old, new):
    if text.count(old) != 1:
        raise ValueError(f"Expected one source anchor: {old}")
    return text.replace(old, new)


def compile_library(stage, revision, candidate):
    folder = stage / revision
    folder.mkdir()
    palette = (REVIEW / "BootScanoutPalette.h").read_text()
    cover = (REVIEW / "BootMovieCover.h").read_text()
    if candidate:
        from render import render
        palette, cover = render(palette, cover)
        palette = substitute(palette, "if (!TrySystemMovieSha256(rows, digest)) {",
                             "system_digest = TrySystemMovieSha256(rows, digest);\n  if (!system_digest) {")
    (folder / "BootMovieCover.h").write_text(cover)
    hash_start = "  // Hash exactly the approved" if candidate else "  sha::hash256 hash;"
    for i, anchor in enumerate(["  // Check ALL exterior", hash_start, "  // No writes before"]):
        palette = substitute(palette, anchor, f"  mark_phase({i});\n" + anchor)
    (folder / "BootScanoutPalette.h").write_text(palette)
    target = folder / "profile.so"
    command = ["clang++-19", "-std=c++17", "-O2", "-Wall", "-Wextra", "-Werror", "-shared", "-fPIC",
               "-fvisibility=hidden", "-I", str(folder), "-I", str(HERE), "-I", str(COMMON), str(HERE / "profile.cpp"),
               "-o", str(target)]
    subprocess.run(command, check=True)
    lib = C.CDLL(str(target))
    lib.apply.argtypes = [C.c_void_p, C.c_size_t, C.c_uint, C.c_uint, C.c_uint,
                          C.c_uint, C.POINTER(C.c_double)]
    lib.apply.restype = C.c_int
    lib.verify.argtypes = [C.c_char_p, *([C.c_int] * 4), C.POINTER(C.c_double)]
    lib.verify.restype = C.c_int
    lib.used_provider.restype = C.c_bool
    return lib


def seed_panel(rgba, pitch):
    target = bytearray([0xCB]) * (pitch * 2400 + 32)
    for y in range(2400):
        row = bytearray(4320)
        row[3::4] = bytes([(7 * y) & 0xff, (7 * y + 3) & 0xff]) * 540
        if 394 <= y < 2006:
            start = (y - 394) * 720 * 4
            donor = rgba[start:start + 720 * 4]
            for c in range(3):
                row[720 + c:3600:4] = donor[2 - c::4]
        begin = 11 + pitch * y
        target[begin:begin + 4320] = row
    return target


def rgb_panel(data, pitch):
    # Compact XRGB with independently varying X bytes and pitch for the RGB oracle.
    visible = b"".join(data[11 + y*pitch:11 + y*pitch + 4320] for y in range(2400))
    rgb = bytearray(1080 * 2400 * 3)
    for c in range(3):
        rgb[c::3] = visible[2 - c::4]
    return rgb


def quantiles(values):
    values = sorted(values)
    return {"median_ms": round(statistics.median(values), 3),
            "p95_ms": round(values[(95 * len(values) + 99) // 100 - 1], 3)}


def main(args):
    cpu = min(os.sched_getaffinity(0))
    os.sched_setaffinity(0, {cpu})
    old_build = json.loads((BASE / "artifacts-01/build.json").read_bytes())
    if any(digest(REVIEW / name) != pin for name, pin in old_build["source_sha256"].items()):
        raise ValueError("The physically tested palette/scaler source differs")
    variants = ["baseline", "candidate"] if args.compare else ["baseline"]
    phases = ("exterior", "recognition", "rescale", "total")
    rows = []
    with TemporaryDirectory(prefix="br-cover-profile-") as temp:
        libraries = {v: compile_library(Path(temp), v, v == "candidate") for v in variants}
        reader = PngReader()
        with movie_archive() as movie:
            names = sorted(n for n in movie.namelist() if n.endswith(".png"))
            assert len(names) == 102
            for i, name in enumerate(names):
                rgba = reader.read(movie.read(name))
                pitch = (4320, 4352, 4323)[i % 3]
                source = seed_panel(rgba, pitch)
                reference = cover_frame(bloodrose_palette(panel_frame(rgba, (720, 1612))))
                row = {"frame": name, "pitch": pitch, "reference_rgb_sha256": sha256(reference).hexdigest()}
                order = variants if i % 2 == 0 else variants[::-1]
                for variant in variants:
                    library = libraries[variant]
                    elapsed = C.c_double()
                    if i == 0:
                        for code in range(1, 8):
                            assert not library.verify(rgba, 1080, 2400, 4367, code, C.byref(elapsed)), code
                    assert not library.verify(rgba, 720, 1612, 2899, 0, C.byref(elapsed)), name
                    row[variant] = []
                arrays = {v: bytearray(source) for v in variants}
                for rep in range(args.repeats):
                    for v in order if rep % 2 == 0 else order[::-1]:
                        data = arrays[v]
                        data[:] = source
                        buf = (C.c_ubyte * len(data)).from_buffer(data)
                        times = (C.c_double * 4)()
                        rc = libraries[v].apply(C.byref(buf, 11), (2399 * pitch) + 4320, 1080, 2400, pitch, 0, times)
                        assert rc == 5, (name, v, rc)
                        assert libraries[v].used_provider() == (v == "candidate"), (name, v)
                        row[v].append(list(times))
                        if rep == 0:
                            assert rgb_panel(data, pitch) == reference, (name, v)
                            for y in range(2400):
                                lo = 11 + y*pitch
                                assert data[lo+3:lo+4320:4] == source[lo+3:lo+4320:4]
                                assert data[lo+4320:lo+pitch] == source[lo+4320:lo+pitch]
                            assert data[:11] == source[:11] and data[-21:] == source[-21:]
                rows.append(row)
    summary = {}
    for v in variants:
        by_frame = [[statistics.median(measure[j] for measure in row[v]) for row in rows] for j in range(4)]
        summary[v] = {phase: quantiles(values) for phase, values in zip(phases, by_frame)}
    receipt = {"processor": next(s.split(":")[1].strip() for s in Path("/proc/cpuinfo").read_text().splitlines()
                                  if s.startswith("model name")), "machine": platform.machine(), "single_host_cpu": cpu,
               "compiler": subprocess.check_output(["clang++-19","--version"],text=True).splitlines()[0],
               "frames": len(rows), "repeats_per_variant": args.repeats, "measured_order": list(phases),
               "zip_sha256": ZIP_SHA256, "source_composer_sha256": old_build["candidate_sha256"],
               "phase_scope": "exterior guard, RGB packing + SHA-256 + allowlist, in-place cover, complete filter; host wall clock",
               "exact_panel_pixels_checked_per_variant": len(rows)*1080*2400,
               "negative_controls_per_variant": 7, "native_size_frames_checked_per_variant": len(rows),
               "x_pitch_and_allocation_canaries": True, "summary": summary, "per_frame": rows}
    with args.output.open("x", encoding="utf-8") as out:
        json.dump(receipt, out, indent=2)
        out.write("\n")
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--compare", action="store_true")
    parser.add_argument("--repeats", type=int, choices=range(1, 10), default=3)
    parser.add_argument("--output", required=True, type=Path)
    main(parser.parse_args())
