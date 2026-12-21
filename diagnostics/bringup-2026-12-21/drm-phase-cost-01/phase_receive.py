"""Retain the #19 cadence and the optional blit record on the original CDC link."""

from hashlib import sha256
import json
import os
from pathlib import Path
import sys
import time

from measure import decode
from receive import Decoder

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "kernel14-physical-launcher-01"))
from transport import display_line


def receive_phases(connection, evidence, output, deadline=None, *, decode_record=decode):
    deadline = time.monotonic() + 410 if deadline is None else deadline
    decoder = Decoder()
    result = {"cadence": {"measurable": False}, "phases": None, "status": "no-eligible-trailer"}
    path = output / "phase-wire.bin"
    with path.open("xb") as wire:
        try:
            while decoder.end is None:
                line = display_line(connection, deadline, limit=3072)
                wire.write(line)
                row = decoder.take(line)
                evidence.write(json.dumps(row) + "\n")
                evidence.flush()
                wire.flush()
            result["cadence"] = row
            # The launcher emits exactly one extension after these terminal records.
            # Read it before returning to the caller, which will close the USB port.
            if decoder.end in ("full", "deadline", "exited") and len(decoder.times) >= 2:
                trailer = display_line(connection, min(deadline, time.monotonic() + 4), limit=3072)
                wire.write(trailer)
                wire.flush()
                if row["measurable"]:
                    with path.open("rb") as recorded:
                        result.update(decode_record(recorded))
                    if result["phases"]:
                        result["status"] = "measured"
                    elif trailer == b"BRBLIT/1 unavailable\n":
                        result["status"] = "unavailable"
                    else:
                        result["status"] = "no-valid-pairs"
        except (ValueError, OSError) as exc:
            result["status"] = "invalid-or-incomplete"
            result["error"] = str(exc)
            if result["cadence"].get("event") != "end":
                evidence.write(json.dumps({"event": "error", "message": str(exc),
                                           "received_updates": len(decoder.times)}) + "\n")
        evidence.flush()
        os.fsync(evidence.fileno())
        os.fsync(wire.fileno())
    result["wire_sha256"] = sha256(path.read_bytes()).hexdigest()
    with (output / "phases.json").open("x", encoding="utf-8") as report:
        json.dump(result, report, indent=2)
        report.write("\n")
    return result
