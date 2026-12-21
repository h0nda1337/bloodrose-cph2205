"""Summarize the two complete #22 runs. Refuse gaps or a different sequence."""
import hashlib
import json
from pathlib import Path
from statistics import median

HERE = Path(__file__).resolve().parent
RECEIPT = "a893f47a817a58f5d9a1e3ee673a792361481ad8e1860dd7895b7c7f7abac4db"
WINDOWS = {
    "black_to_00": (0, 1), "00_to_10": (1, 11), "00_to_60": (1, 61),
    "60_to_99": (61, 102), "loop_again_including_wrap": (102, 127),
    "first_24_loop_pairs": (62, 86), "same_24_on_return": (103, 127),
    "initial_32_including_black": (0, 32), "last_32": (95, 127),
    "orange_only": (1, 127), "full": (0, 127)
}

def require(condition):
    if not condition:
        raise ValueError("This summary needs the two complete, aligned #22 traces")

def summarize(ns):
    times = [v / 1e6 for v in ns]
    return dict(count=len(ns), total_ms=sum(ns)/1e6, median_ms=median(times),
                worst_ms=max(times), best_ms=min(times),
                within_30hz=sum(v*30 <= 10**9 for v in ns),
                over_500ms=sum(v > 500000000 for v in ns),
                excess_ms=sum(max(v*30-10**9, 0) for v in ns)/30000000)

def report(data):
    pairs = data["pairs"]
    order = (["sampled-black"] + [f"part0/poweron_{n:02d}.png" for n in range(61)] +
             ([f"part1/poweron_{n:02d}.png" for n in [100,101,*range(61,100)]]*2)[:66])
    require(len(pairs) == data["paired_count"] == 127)
    for i,row in enumerate(pairs, 1):
        require(row["previous"] == order[i-1] and row["current"] == order[i])
        require(row["control_index"] == row["candidate_index"] == i)
        require(min(row["control_ns"], row["candidate_ns"]) > 0)
        require(row["candidate_ns"]-row["control_ns"] == row["delta_ns"])
    result = dict(comparison_sha256=RECEIPT,
                  scope="Blit completion to completion. Time zero is sampled black. "
                        "One run per variant. No display refresh or task identity.")
    for arm in ("control", "candidate"):
        times = [p[arm+"_ns"] for p in pairs]
        phases = data[arm]["phases"]
        require(sum(times) == phases["interval"]["total_ns"])
        worst = max(range(1,len(times)), key=times.__getitem__)
        result[arm] = dict(source=data[arm]["source"], recovery_sha256=data[arm]["receipts"]["recovery_sha256"],
            blit_fraction=phases["opaque_fraction_of_observed_span"],
            worst_after_orange=dict(start_from_black_ms=sum(times[:worst])/1e6,
                previous=order[worst], current=order[worst+1], duration_ms=times[worst]/1e6),
            windows={k:summarize(times[i:j]) for k,(i,j) in WINDOWS.items()},
            faster_on_return=sum(b<a for a,b in zip(times[62:86],times[103:127])))
    result["delta_total_ms"] = {k:sum(p["delta_ns"] for p in pairs[i:j])/1e6
                                for k,(i,j) in WINDOWS.items()}
    return result

if __name__ == "__main__":
    raw = (HERE/"comparison-01.json").read_bytes()
    require(hashlib.sha256(raw).hexdigest() == RECEIPT)
    print(json.dumps(report(json.loads(raw)), indent=2))
