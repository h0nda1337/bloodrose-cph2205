"""Compare sustained slot and callback behavior in two completed, isolated RAM guests."""

from collections import Counter, defaultdict
from hashlib import sha256
import json
from pathlib import Path
import sys


def receipt(candidate):
    data = json.loads((candidate / "buffer-evidence.json").read_text())
    run = json.loads((candidate / "run.json").read_text())
    inventory = json.loads((candidate / "probe-inventory.json").read_text())
    armed = {key for key, item in data["probe_status"].items() if item["registered"]}
    required = {probe["name"] for probe in inventory["events"]}
    rows = data["events"]
    inflight = defaultdict(list)
    codes = defaultdict(Counter)
    queued = defaultdict(list)
    freed = []
    for row in rows:
        event, tid = row["event"], row["tid"]
        if event == "moto_receive":
            inflight[tid].append(row["code"])
        if event == "moto_receive_ret" and inflight[tid]:
            codes[inflight[tid].pop()][row["result"]] += 1
        if event == "moto_queue":
            queued[tid].append(row["slot"])
        if event == "moto_release_ret":
            freed.append(row["result"])
    return {
        "candidate": candidate.name,
        "console_sha256": data["console_sha256"],
        "evidence_sha256": sha256((candidate / "buffer-evidence.json").read_bytes()).hexdigest(),
        "runtime": {"kernel_sha256": run["kernel_sha256"], "initrd_sha256": run["initrd_sha256"],
                    "shape": run["geometry"], "panel_cover": run["panel_cover_requested"],
                    "no_block_devices": run["block_inventory_checked_before_cpu_start"] and run["attached_block_drives"] == 0,
                    "bounded_exit": data["guest_observation_deadline_reached"] and run["qemu_exit_code"] == 0,
                    "probe_count": len(armed), "all_probes_armed": required == armed},
        "moto_receive_code_returns": {str(code): dict(statuses) for code, statuses in codes.items()},
        "moto_queue_slots_first_16_by_tid": {str(tid): slots[:16] for tid, slots in queued.items()},
        "moto_queue_slot_histogram_by_tid": {str(tid): dict(Counter(slots)) for tid, slots in queued.items()},
        "same_thread_slot_reuse": any(len(set(slots)) < len(slots) for slots in queued.values()),
        "moto_consumer_release_return_codes": dict(Counter(freed)),
        "moto_blast_release_callback_count": data["probe_status"]["moto_callback"]["hits"],
        "original_frames_distinct": data["distinct_exact_rgb"],
        "total_framebuffer_samples": data["count_scanouts_observed"],
        "total_framebuffer_commits": len(data["guest_time_simpledrm_commits"]),
        "simpledrm_last_commit_at_guest_s": max(data["guest_time_simpledrm_commits"], default=None),
    }


if __name__ == "__main__":
    original, changed = map(Path, sys.argv[1:3])
    base, trial = receipt(original), receipt(changed)
    prerequisites = all(item["runtime"]["all_probes_armed"] and item["runtime"]["bounded_exit"]
                        and item["runtime"]["no_block_devices"] for item in (base, trial))
    fixed = (prerequisites and base["original_frames_distinct"] == 3 and trial["original_frames_distinct"] > 3
             and not base["same_thread_slot_reuse"] and trial["same_thread_slot_reuse"]
             and trial["moto_consumer_release_return_codes"].get(0, 0) > 0
             and trial["moto_receive_code_returns"].get("1", {}).get(0, 0) > 0)
    report = {"original": base, "candidate": trial, "observed_frame_and_callback_recovery_in_vm": fixed,
              "scope": "Both guests run in isolated QEMU. The panel geometry is shared; the visual framing and userspace probe sets differ."}
    with (changed / "callback-comparison.json").open("x") as out:
        json.dump(report, out, indent=2)
        out.write("\n")
    print(json.dumps(report, indent=2))
