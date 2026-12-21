"""Decode a #20 BRBLIT/1 stream whose valid samples cover br_opaque_frame."""

import argparse
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "drm-phase-cost-01"))
from measure import decode


def decode_opaque(lines):
    # Verify the count, time ordering, enforcing barrier, pair syntax and final
    # timestamp with the ordinary phase parser before counting explicit gaps.
    wire = list(lines)
    result = decode(wire)
    result["phase_source"] = "br_opaque_frame"
    result["kernel_build"] = 20
    result["coverage"] = None
    trailer = wire[-1]
    if not trailer.startswith(b"BRBLIT/1 ") or trailer == b"BRBLIT/1 unavailable\n":
        return result
    entries = trailer.split()[3:]
    gaps = entries.count(b"0,0")
    result["coverage"] = {
        "reported_updates": len(entries),
        "opaque_timed_updates": len(entries) - gaps,
        "generic_or_unmeasurable_updates": gaps,
    }
    raw = result["phases"]
    if raw is not None:
        # The generic parser already discards both intervals adjacent to a 0,0
        # entry. A nonzero pair here covers validation and the opaque copy.
        result["phases"] = {
            "paired_intervals": raw["paired_intervals"],
            "interval": raw["interval"],
            "br_opaque_frame": raw["drm_fb_blit"],
            "outside_br_opaque_frame": raw["outside_drm_fb_blit"],
            "opaque_fraction_of_observed_span": raw["blit_fraction_of_observed_span"],
            "samples": [{
                "index": row["index"], "clips": row["clips"], "interval_ns": row["interval_ns"],
                "opaque_ns": row["blit_ns"], "outside_opaque_ns": row["outside_blit_ns"],
            } for row in raw["samples"]],
        }
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("wire", type=Path)
    wire = parser.parse_args().wire
    if wire.stat().st_size > 32 * 1024:
        parser.error("Expected a bounded #20 cadence stream")
    with wire.open("rb") as recorded:
        print(json.dumps(decode_opaque(recorded), indent=2))
