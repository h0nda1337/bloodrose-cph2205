"""Validate BRCPU/1 after matching phase and movie records from kernel #22."""
import argparse
import base64
from hashlib import sha256
import json
from pathlib import Path
import struct
import sys
import time
from zlib import crc32

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "drm-movie-observer-01"))
from movie_receive import Decoder, decode_movie, decode_movie_phases, display_line, receive_with_movies

HEADER = struct.Struct("<IIQ")
ROW = struct.Struct("<QIIIBB")
LIMIT = 3840
MAGIC = 0x31504342


def decode_cpu_phases(lines):
    """The #22 scheduler sample is taken outside the timed opaque blit."""
    return decode_movie_phases(lines) | {"kernel_build": 22}


def decode_cpu(phase_wire, movie_wire, cpu_wire):
    """Join by pre-filter index. Preserve flagged samples as null, never shift them."""
    if len(phase_wire) > 32768 or len(movie_wire) > 640 or len(cpu_wire) > LIMIT:
        raise ValueError("Oversize CPU observation input")
    movie = decode_movie(phase_wire, movie_wire)
    if movie["status"] != "observed":
        raise ValueError("No matching movie observation")
    reader = Decoder()
    for line in phase_wire.splitlines(keepends=True)[:-1]:
        reader.take(line)
    if cpu_wire == b"BRCPU/1 unavailable\n":
        return {"status": "unavailable"}
    count = len(reader.times)
    prefix = f"BRCPU/1 {count} {reader.times[-1]} ".encode()
    if not cpu_wire.startswith(prefix) or not cpu_wire.endswith(b"\n"):
        raise ValueError("Different CPU count, final timestamp or framing")
    text, separator, crc = cpu_wire[len(prefix):-1].partition(b" ")
    size = HEADER.size + count * ROW.size
    if not separator or len(crc) != 8 or len(text) != 4 * ((size + 2) // 3):
        raise ValueError("Bad CPU payload length")
    raw = base64.b64decode(text, validate=True)
    if len(raw) != size or text != base64.b64encode(raw) or crc != f"{crc32(raw):08x}".encode():
        raise ValueError("Noncanonical or corrupted CPU payload")
    if HEADER.unpack_from(raw) != (MAGIC, count, reader.times[-1]):
        raise ValueError("Unexpected kernel CPU snapshot")
    rows = []
    for i, values in enumerate(ROW.iter_unpack(raw[HEADER.size:])):
        start, mask, runnable, span, core, issues = values
        completion = reader.times[i]
        if issues & ~31:
            raise ValueError("Unknown CPU issue flags")
        if not issues and (core >= 32 or not mask & (1 << core) or not start or not runnable or not span or
                           start + span > completion or (i and start < reader.times[i - 1])):
            raise ValueError("Unflagged CPU sampling error")
        if completion < reader.barrier:
            continue
        sample = None
        crosses = not issues and start < reader.barrier
        if not issues and not crosses:
            sample = dict(start_ns=start, span_ns=span, online=mask, runnable=runnable, core=core)
        rows.append(dict(index=i, completion_ns=completion, issues=issues,
                         crosses_barrier=crosses, sample=sample))
    if [(r["index"], r["completion_ns"]) for r in rows] != [
            (r["index"], r["completion_ns"]) for r in movie["rows"]]:
        raise ValueError("CPU and movie windows differ")
    return {"status": "observed", "valid_samples": sum(r["sample"] is not None for r in rows),
            "barrier_ns": reader.barrier, "rows": rows}


def receipt(phase, movie, cpu):
    """Keep wire hashes outside decode_cpu so an invalid receipt still identifies its inputs."""
    return cpu | {"phase_wire_sha256": phase["wire_sha256"],
                  "movie_wire_sha256": movie.get("movie_wire_sha256")}


def receive_with_cpu(connection, evidence, output, deadline=None, *, decode_record=decode_cpu_phases):
    """Only select this reader for an explicitly verified #22 CPU profile."""
    if decode_record is not decode_cpu_phases:
        raise ValueError("Expected the #22 phase decoder")
    deadline = time.monotonic() + 410 if deadline is None else deadline
    phase, movie = receive_with_movies(connection, evidence, output, deadline, decode_record=decode_record)
    cpu = {"status": "no-eligible-trailer"}
    if movie["status"] == "observed":
        raw = None
        try:
            raw = display_line(connection, min(deadline, time.monotonic() + 4), limit=LIMIT)
            with (output / "cpu-wire.bin").open("xb") as stream:
                stream.write(raw)
            first = (output / "phase-wire.bin").read_bytes()
            second = (output / "movie-wire.bin").read_bytes()
            if (sha256(first).hexdigest() != phase["wire_sha256"] or
                    sha256(second).hexdigest() != movie["movie_wire_sha256"]):
                raise ValueError("Recorded phase or movie changed before CPU decode")
            cpu = decode_cpu(first, second, raw)
        except (ValueError, OSError) as exc:
            cpu = {"status": "invalid-or-incomplete", "error": str(exc)}
        if raw is not None:
            cpu["cpu_wire_sha256"] = sha256(raw).hexdigest()
    cpu = receipt(phase, movie, cpu)
    with (output / "cpu.json").open("x", encoding="utf-8") as stream:
        json.dump(cpu, stream, indent=2)
        stream.write("\n")
    return phase, movie, cpu


def read_capture(folder):
    """Replay the three wire records offline. Require an identical CPU receipt."""
    def bounded(name, limit):
        with (folder / name).open("rb") as stream:
            value = stream.read(limit + 1)
            if len(value) > limit:
                raise ValueError(f"Oversize {name}")
            return value
    first = bounded("phase-wire.bin", 32768)
    second = bounded("movie-wire.bin", 640)
    raw = bounded("cpu-wire.bin", LIMIT)
    actual = decode_cpu(first, second, raw) | {
        "cpu_wire_sha256": sha256(raw).hexdigest(), "phase_wire_sha256": sha256(first).hexdigest(),
        "movie_wire_sha256": sha256(second).hexdigest()}
    if actual != json.loads(bounded("cpu.json", 128 * 1024)):
        raise ValueError("CPU receipt differs from the three recorded byte streams")
    return actual


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("capture", type=Path)
    print(json.dumps(read_capture(parser.parse_args().capture), indent=2))
