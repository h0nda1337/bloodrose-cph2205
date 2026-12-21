"""Paired host-only timing of original and stored PNGs, one CPU, memory inputs."""
import argparse
from hashlib import sha256
from io import BytesIO
import json
import math
import os
from pathlib import Path
import platform
import statistics
from time import perf_counter_ns, thread_time_ns
from zipfile import ZipFile
import zlib

from repack import (ARCHIVE_SHA, HERE, HEIGHT, LIBPNG, ROW, c, decode, digest, original, require, split_png)


def summary(values):
    return {"median_ms": statistics.median(values) / 1e6, "mean_ms": statistics.mean(values) / 1e6,
            "p95_ms": sorted(values)[math.ceil(0.95 * len(values)) - 1] / 1e6,
            "max_ms": max(values) / 1e6, "sum_ms": sum(values) / 1e6}


def compare(rows, field):
    left = [statistics.median(row[field][0]) for row in rows]
    right = [statistics.median(row[field][1]) for row in rows]
    return {"frames": len(left), "original": summary(left), "stored": summary(right),
            "faster_frames": sum(y < x for x, y in zip(left, right)),
            "median_paired_speedup": statistics.median(x / y for x, y in zip(left, right))}


def main(folder, output):
    require(folder.parent == HERE and output.parent == HERE and not output.exists(), "Choose fresh local paths")
    movie = folder / "bootanimation.zip"
    receipt = json.loads((folder / "verification.json").read_bytes())
    require(receipt["donor_zip_sha256"] == ARCHIVE_SHA and receipt["zip_sha256"] == digest(movie), "Changed archive")
    cpus = sorted(os.sched_getaffinity(0))
    cpu = cpus[len(cpus) // 2]
    os.sched_setaffinity(0, {cpu})
    buffers = [c.create_string_buffer(ROW * HEIGHT) for _ in range(2)]
    rows = []
    with ZipFile(BytesIO(original())) as stock, ZipFile(movie) as updated:
        require(stock.namelist() == updated.namelist(), "Changed ZIP member order")
        for index, name in enumerate(n for n in stock.namelist() if n.endswith(".png")):
            raw = stock.read(name), updated.read(name)
            chunks = [split_png(source) for source in raw]
            require(chunks[0][::2] == chunks[1][::2], "Changed PNG metadata")
            for i in (0, 1):
                decode(raw[i], buffers[i])
            require(buffers[0].raw == buffers[1].raw and
                    sha256(buffers[1]).hexdigest() == receipt["frames"][name]["rgba_sha256"], "Pixel mismatch")
            row = {"name": name, "png_wall_ns": [[], []], "png_cpu_ns": [[], []], "inflate_wall_ns": [[], []]}
            for trial in range(4):
                order = (0, 1) if (trial + index) % 2 == 0 else (1, 0)
                for i in order:
                    cpu_start = thread_time_ns()
                    start = perf_counter_ns()
                    decode(raw[i], buffers[i])
                    row["png_wall_ns"][i].append(perf_counter_ns() - start)
                    row["png_cpu_ns"][i].append(thread_time_ns() - cpu_start)
            require(buffers[0].raw == buffers[1].raw, "Timed decode mismatch")
            for trial in range(2):
                order = (0, 1) if (trial + index) % 2 == 0 else (1, 0)
                for i in order:
                    start = perf_counter_ns()
                    filtered = zlib.decompress(chunks[i][1])
                    row["inflate_wall_ns"][i].append(perf_counter_ns() - start)
                    require(len(filtered) == HEIGHT * (ROW + 1), "Unexpected decoded scanline size")
                    del filtered
            rows.append(row)
            if len(rows) % 25 == 0:
                print(len(rows), compare(rows, "png_wall_ns"), flush=True)
    require(len(rows) == 102, "Expected 102 benchmark pairs")
    result = {"scope": "Host only. Memory-to-RGBA decode, separate DEFLATE timings. No EGL, I/O or upload.",
              "method": "One warmup plus four alternating libpng trials per frame, two alternating inflate trials. "
                        "Arrays are [original, stored]. Statistics use per-frame medians.",
              "host": platform.machine(), "logical_cpu": cpu, "libpng": LIBPNG, "zlib": zlib.ZLIB_RUNTIME_VERSION,
              "original_sha256": ARCHIVE_SHA, "stored_sha256": receipt["zip_sha256"],
              "script_sha256": digest(Path(__file__)), "identical_rgba_frames": len(rows),
              "png_wall": compare(rows, "png_wall_ns"), "png_cpu": compare(rows, "png_cpu_ns"),
              "inflate_wall": compare(rows, "inflate_wall_ns"),
              "by_part": {part: compare([r for r in rows if r["name"].startswith(part + "/")], "png_wall_ns")
                          for part in ("part0", "part1")}, "trials": rows}
    with output.open("x") as f:
        json.dump(result, f, indent=2)
        f.write("\n")
    print(json.dumps({k: v for k, v in result.items() if k != "trials"}, indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("candidate", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    main(args.candidate.resolve(), args.output.resolve())
