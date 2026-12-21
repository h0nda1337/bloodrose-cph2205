"""Join a BRBLIT/1 diagnostic trailer to an unmodified BRCAD/1 stream."""
import argparse
import json
import math
from pathlib import Path
import re
import statistics
import sys

HERE = Path(__file__).resolve().parent
sys.path.append(str(HERE.parent / "drm-cadence-01"))
from receive import Decoder


def summarize_ns(values):
    return {
        "median_ms": statistics.median(values) / 1e6,
        "p95_ms": sorted(values)[math.ceil(0.95 * len(values)) - 1] / 1e6,
        "total_ns": sum(values),
    }


def decode(lines):
    stream = iter(lines)
    decoder = Decoder()
    for raw in stream:
        terminal = decoder.take(raw)
        if decoder.end:
            break
    else:
        raise ValueError("Incomplete BRCAD/1 record")
    result = {"cadence": terminal, "phases": None}
    trailer = next(stream, None)
    if next(stream, None) is not None:
        raise ValueError("Unexpected data after phase record")
    if trailer in (None, b"BRBLIT/1 unavailable\n"):
        return result
    if not terminal["measurable"] or len(trailer) > 3072:
        raise ValueError("No valid baseline for this phase record")
    expected = f"BRBLIT/1 {len(decoder.times)} {decoder.times[-1]} ".encode()
    if not trailer.startswith(expected) or not trailer.endswith(b"\n"):
        raise ValueError("Different cadence count or final timestamp")
    pairs = trailer[len(expected):-1].split(b" ")
    if len(pairs) != len(decoder.times):
        raise ValueError("Incomplete timing pairs")
    updates = []
    for token in pairs:
        if not re.fullmatch(rb"(0|[1-9][0-9]{0,14}),(0|[1-9][0-9]{0,2})", token):
            raise ValueError("Malformed timing pair")
        ns, clips = map(int, token.split(b","))
        if ns >= 2**48 or clips > 255 or bool(ns) != bool(clips):
            raise ValueError("Invalid blit duration or clip count")
        updates.append((ns, clips))

    samples = []
    for index, (last, now) in enumerate(zip(decoder.times, decoder.times[1:]), 1):
        ns, clips = updates[index]
        if ns > now - last:
            raise ValueError("Blit duration exceeds completion interval")
        if last < decoder.barrier or not updates[index - 1][1] or not clips:
            continue
        samples.append({"index": index, "clips": clips, "interval_ns": now - last,
                        "blit_ns": ns, "outside_blit_ns": now - last - ns})
    if samples:
        intervals = [row["interval_ns"] for row in samples]
        blit = [row["blit_ns"] for row in samples]
        outside = [row["outside_blit_ns"] for row in samples]
        result["phases"] = {
            "paired_intervals": len(samples),
            "interval": summarize_ns(intervals),
            "drm_fb_blit": summarize_ns(blit),
            "outside_drm_fb_blit": summarize_ns(outside),
            "blit_fraction_of_observed_span": sum(blit) / sum(intervals),
            "samples": samples,
        }
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("wire", type=Path)
    with parser.parse_args().wire.open("rb") as stream:
        print(json.dumps(decode(stream), indent=2))
