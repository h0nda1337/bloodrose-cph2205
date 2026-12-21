"""Collate VM trace evidence without treating an unarmed probe as a missing callback."""

from collections import Counter, defaultdict
from hashlib import sha256
import json
from pathlib import Path
import re
import sys


def report(candidate):
    log = (candidate / "guest-console.log").read_text(errors="replace")
    inventory = json.loads((candidate / "probe-inventory.json").read_text())
    legacy_callback_layout = any(probe["name"] == "moto_callback" and "buffer=+0(%x1)" in probe["definition"]
                                 for probe in inventory["events"])
    configured = {name: [int(add), int(enabled)] for name, add, enabled in
                  re.findall(r"BRBUF configure=(\w+) add_errno=(-?\d+) enable_errno=(-?\d+)", log)}
    scheduled = {name: pid for name, pid in re.findall(
        r"sched_process_exec: filename=/system/bin/(surfaceflinger|bootanimation) pid=(\d+)", log)}
    registered = set(configured)
    raw = []
    clocks = {}
    counts = Counter()
    counters_by_tid = defaultdict(Counter)
    for line in log.splitlines():
        m = re.search(r"\[\s*(\d+\.\d+)\]\[\s*T(\d+)\]\s+(?:brbuf:)?((?:cf|moto)_\w+)\s*:\s*(.*)$", line)
        if m and m[3] in registered:
            event, tid = m[3], int(m[2])
            if (m[1], tid, event) in clocks:
                continue
            clocks[m[1], tid, event] = True
            fields = {k: int(v, 0) for k, v in re.findall(r"\b(result|code|buffer|frame|slot|caller|value)=(0x[0-9a-fA-F]+|-?\d+)", m[4])}
            if event == "moto_callback" and legacy_callback_layout:
                # The two older guests sampled the Parcelable vptr and its first u64.
                # Use the independently traced releaseBuffer slot/frame for those guests.
                if "buffer" in fields:
                    fields["vptr"] = fields.pop("buffer")
                if "frame" in fields:
                    fields["buffer"] = fields.pop("frame")
            raw.append({"time": float(m[1]), "tid": tid, "event": event, **fields})
            counts[event] += 1
            counters_by_tid[tid][event] += 1
    status = {name: {"registered": values == [0, 0], "hits": counts[name], "add_errno": values[0],
                     "enable_errno": values[1]} for name, values in configured.items()}
    timeline = [json.loads(row) for row in (candidate / "scanout-timeline.jsonl").read_text().splitlines()]
    stable = [row for row in timeline if row["matches_original_movie"]]
    updates = [float(time) for time in re.findall(r"\[\s*(\d+\.\d+)\]\[\s*T\d+\] br_simpledrm_update:", log)]
    wait = sorted(set(line.strip() for line in log.splitlines() if "waitForFreeSlotThenRelock wait more" in line))
    result = {"process_exec_global_pids": scheduled, "probe_status": status, "hits_by_global_tid": dict(counters_by_tid),
              "events": raw, "guest_time_simpledrm_commits": updates, "producer_wait_messages": wait,
              "declared_capture_limit": "entire guest lifetime / 825s host cap; never gated on 3 frames",
              "distinct_exact_rgb": len({row["rgb_sha256"] for row in stable}),
              "count_scanouts_observed": len(timeline),
              "last_scanout_host_s": timeline[-1]["host_s"] if timeline else None,
              "guest_observation_deadline_reached": "BR_RAM14 stage=runtime-observation-deadline" in log,
              "console_sha256": sha256((candidate / "guest-console.log").read_bytes()).hexdigest()}
    if inventory.get("parcel_reads"):
        from parcel_report import correlate
        messages = correlate(inventory, raw)
        result["listener_transactions"] = messages
        result["callback_dispatch_counts"] = dict(Counter(
            f"code={message['code']} status={message['status']}" for message in messages))
        slot_uses = defaultdict(list)
        for row in raw:
            if row["event"] == "moto_queue" and "slot" in row:
                slot_uses[row["tid"]].append(row["slot"])
        rgb_hashes = [row["rgb_sha256"] for row in stable]
        result["queue_slots_by_tid"] = dict(slot_uses)
        result["positive_slot_reuse"] = any(len(uses) > len(set(uses)) for uses in slot_uses.values())
        result["callback_fields"] = ("Parcelable vptr/+0 and buffer ID/+8; release frame numbers come from moto_release"
                                     if legacy_callback_layout else "buffer ID/+8, frame/+16")
        result["first_distinct_rgb"] = list(dict.fromkeys(rgb_hashes))[:16]
        result["matched_samples"] = len(rgb_hashes)
        result["repeated_exact_rgb_samples"] = len(rgb_hashes) - len(set(rgb_hashes))
        result["original_movie_members_observed"] = list(dict.fromkeys(
            name for row in stable for name in row.get("original_members", ())))
    with (candidate / "buffer-evidence.json").open("x") as output:
        json.dump(result, output, indent=2)
        output.write("\n")
    print(json.dumps({k: v for k, v in result.items() if k not in ("events", "hits_by_global_tid", "probe_status",
                                                                     "listener_transactions")}, indent=2))
    print("Observed probes", dict(counts))


if __name__ == "__main__":
    report(Path(sys.argv[1]))
