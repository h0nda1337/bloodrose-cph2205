"""Opt-in receiver for the separate trailer after the original phase stream."""
from hashlib import sha256
import json
from pathlib import Path
import re
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
for path in ("drm-phase-cost-01", "bootanimation-early-media-01", "drm-opaque-copy-01"):
    sys.path.insert(0, str(ROOT / path))
from frame_times import table
from phase_receive import receive_phases, display_line
from measure import decode
from receive import Decoder
from opaque_receive import decode_opaque


def decode_movie_phases(lines):
    # #21 samples the image after ending #20's opaque blit timer.
    return decode_opaque(lines) | {"kernel_build": 21}


def decode_movie(phase_wire, movie_wire):
    lines = phase_wire.splitlines(keepends=True)
    result = decode(lines)
    if not result["cadence"]["measurable"] or not lines[-1].startswith(b"BRBLIT/1 "):
        raise ValueError("Missing measurable cadence or phase trailer")
    if lines[-1] == b"BRBLIT/1 unavailable\n":
        raise ValueError("Missing phase snapshot")
    reader = Decoder()
    for line in lines[:-1]:
        reader.take(line)
    if movie_wire == b"BRMOVIE/1 unavailable\n":
        return {"status": "unavailable"}
    prefix = f"BRMOVIE/1 {len(reader.times)} {reader.times[-1]} ".encode()
    if len(movie_wire) > 640 or not movie_wire.startswith(prefix) or not movie_wire.endswith(b"\n"):
        raise ValueError("Mismatched movie count, timestamp or framing")
    tokens = movie_wire[len(prefix):-1].split(b" ")
    if len(tokens) != len(reader.times) or not all(
            re.fullmatch(rb"0|[1-9][0-9]{0,2}", x) and int(x) <= 103 for x in tokens):
        raise ValueError("Malformed tags")
    names = table()
    clips = [int(p.split(b",")[1]) for p in lines[-1].split()[3:]]
    rows = []
    for i, (ns, tag) in enumerate(zip(reader.times, map(int, tokens), strict=True)):
        if tag and clips[i] != 1:
            raise ValueError("Tag without exactly one measured full-frame copy")
        if ns < reader.barrier:
            continue
        rows.append(dict(index=i, completion_ns=ns, tag=tag,
                         kind="unknown" if tag == 0 else "sampled-black" if tag == 103 else "match",
                         movie=names[tag-1] if 1 <= tag <= 102 else None))
    return {"status": "observed", "rows": rows}


def receive_with_movies(connection, evidence, output, deadline=None, *, decode_record):
    """Call only for a movie-enabled build. Supply the matching phase decoder."""
    deadline = time.monotonic() + 410 if deadline is None else deadline
    phase = receive_phases(connection, evidence, output, deadline, decode_record=decode_record)
    movie = {"status": "no-eligible-trailer"}
    if phase["status"] in ("measured", "no-valid-pairs"):
        raw = None
        try:
            raw = display_line(connection, min(deadline, time.monotonic() + 4), limit=640)
            with (output / "movie-wire.bin").open("xb") as f:
                f.write(raw)
            movie = decode_movie((output / "phase-wire.bin").read_bytes(), raw)
        except (OSError, ValueError) as error:
            movie = {"status": "invalid-or-incomplete", "error": str(error)}
        if raw is not None:
            movie["movie_wire_sha256"] = sha256(raw).hexdigest()
    movie["phase_wire_sha256"] = phase["wire_sha256"]
    with (output / "movies.json").open("x", encoding="utf-8") as f:
        json.dump(movie, f, indent=2)
        f.write("\n")
    return phase, movie
