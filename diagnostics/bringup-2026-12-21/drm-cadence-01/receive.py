"""Decode post-STAGED recovery cadence. The evidence uses kernel, never USB, timestamps."""
import json
import math
import os
import re
import statistics
import time

CAP = 128
BEGIN = b"BRCAD/1 BEGIN cap=128 clock=monotonic event=simpledrm_blit_complete\n"
NUMBER = rb"(?:0|[1-9][0-9]{0,19})"
END = rb"BRCAD/1 END reason=(full|deadline|exited|failed|setup|policy-status|enforcing|label|clock|usb|read|format|sequence) count=(" + NUMBER + rb")\n"


def metrics(times, barrier):
    values = [t for t in times if t >= barrier]
    deltas = [b-a for a,b in zip(values, values[1:])]
    if not deltas:
        return {"valid_updates": len(values), "intervals": 0}
    span = values[-1] - values[0]
    return {"valid_updates": len(values), "intervals": len(deltas), "elapsed_ns": span,
            "mean_interval_ms": span/len(deltas)/1e6, "median_interval_ms": statistics.median(deltas)/1e6,
            "p95_interval_ms": sorted(deltas)[math.ceil(0.95*len(deltas))-1]/1e6,
            "max_interval_ms": max(deltas)/1e6, "intervals_over_30hz_budget": sum(30*d > 10**9 for d in deltas),
            "simpledrm_updates_per_second": len(deltas)*1e9/span}


class Decoder:
    def __init__(self):
        self.begin = False
        self.barrier = None
        self.times = []
        self.end = None

    def take(self, raw):
        if self.end is not None or len(raw) > 3072 or not raw.endswith(b"\n"):
            raise ValueError("Malformed or extra cadence line")
        if not self.begin:
            if raw != BEGIN: raise ValueError("Missing cadence BEGIN")
            self.begin = True
            return {"event": "begin", "cap": CAP, "clock": "monotonic", "source": "simpledrm_blit_complete"}
        end = re.fullmatch(END, raw)
        if end:
            self.end = end[1].decode()
            if int(end[2]) != len(self.times) or (self.end == "full" and len(self.times) != CAP):
                raise ValueError("Inconsistent cadence END")
            ok = self.barrier is not None and self.end in ("full", "deadline", "exited")
            summary = metrics(self.times, self.barrier) if ok else {}
            return {"event": "end", "reason": self.end, "measurable": ok and summary["intervals"] > 0,
                    "statistics": summary}
        armed = re.fullmatch(rb"BRCAD/1 ENFORCING from_ns=(" + NUMBER + rb")\n", raw)
        if armed:
            if self.barrier is not None or not 0 < int(armed[1]) < 2**64:
                raise ValueError("Invalid enforcing boundary")
            self.barrier = int(armed[1])
            return {"event": "enforcing", "from_ns": self.barrier}
        data = re.fullmatch(rb"BRCAD/1 S (" + NUMBER + rb")((?: " + NUMBER + rb"){1,128})\n", raw)
        if not data or self.barrier is None or int(data[1]) != len(self.times):
            raise ValueError("Out-of-order cadence batch")
        samples = list(map(int, data[2].split()))
        combined = self.times + samples
        if len(combined) > CAP or combined[0] < 1 or combined[-1] >= 2**64 or any(b <= a for a,b in zip(combined, combined[1:])):
            raise ValueError("Invalid kernel sample count or timestamp order")
        self.times = combined
        return {"event": "samples", "first": int(data[1]), "monotonic_ns": samples}


def receive(connection, stream, deadline=None):
    """Call with the same tty after successful STAGED and BRDISPLAY handoff. Its read timeout must be bounded."""
    decoder = Decoder()
    deadline = time.monotonic() + 410 if deadline is None else deadline
    def save(row):
        stream.write(json.dumps(row) + "\n")
        stream.flush()
        os.fsync(stream.fileno())
    try:
        while not decoder.end:
            line = bytearray()
            while len(line) < 3072 and time.monotonic() < deadline:
                piece = connection.read(1)
                if piece:
                    line += piece
                    if piece == b"\n": break
            if not line.endswith(b"\n"):
                raise TimeoutError("Cadence report expired or exceeded the line limit")
            row = decoder.take(bytes(line))
            save(row)
        return row["measurable"]
    except (OSError, ValueError) as error:
        save({"event": "error", "message": str(error), "received_updates": len(decoder.times)})
        return False
