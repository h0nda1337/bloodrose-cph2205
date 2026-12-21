"""Correlate the dispatch, typed nested reads and completion status on the same receiver thread."""

from collections import defaultdict


def correlate(inventory, rows):
    probes = {probe["name"]: probe for probe in inventory["events"]}
    open_by_tid = defaultdict(list)
    sessions = []
    for row in sorted(rows, key=lambda event: event["time"]):
        name = row["event"]
        stack = open_by_tid[row["tid"]]
        if name == "moto_receive":
            message = {"tid": row["tid"], "code": row.get("code"), "start": row["time"],
                       "end": None, "status": None, "first_negative_status": None, "calls": []}
            stack.append(message)
            sessions.append(message)
        elif name == "moto_receive_ret" and stack:
            message = stack.pop()
            message.update(end=row["time"], status=row.get("result"))
        elif stack and name.startswith("moto_"):
            probe = probes[name]
            kind = probe.get("probe_type")
            if kind not in ("method_entry", "method_status", "call_status", "call_scalar"):
                continue
            message = stack[-1]
            call = {"time": row["time"], "event": name, "pc": hex(probe["file_offset"]),
                    "kind": kind, "method": probe["symbol"]}
            if "callee" in probe:
                call["callee"] = probe["callee"]
            value = row.get("value", row.get("result"))
            if value is not None:
                call["value"] = value
                if (kind in ("method_status", "call_status") and value < 0
                        and message["first_negative_status"] is None):
                    message["first_negative_status"] = call
            message["calls"].append(call)
    return sessions
