"""Compare the same number of verified post-enforcement KMS updates in two sealed runs."""
import argparse
import json
from pathlib import Path

from receive import metrics


def read_run(folder):
    run = json.loads((folder / "run.json").read_bytes())
    rows = [json.loads(s) for s in (folder / "cadence.jsonl").read_bytes().splitlines()]
    if not (run["measurable"] and run["staged"] and rows[0]["event"] == "begin"
            and rows[-1]["event"] == "end" and rows[-1]["measurable"]):
        raise ValueError(f"Incomplete run: {folder}")
    (barrier,) = [r["from_ns"] for r in rows if r["event"] == "enforcing"]
    samples = []
    for row in rows:
        if row["event"] == "samples":
            if len(samples) != row["first"]: raise ValueError("Inconsistent sample indices")
            samples.extend(row["monotonic_ns"])
    if (len(samples) > 128 or any(a >= b for a,b in zip(samples,samples[1:])) or
            metrics(samples,barrier) != rows[-1]["statistics"]):
        raise ValueError("Recorded statistics differ from monotonic kernel samples")
    return run, [t for t in samples if t >= barrier]


def compare(a,b):
    first, before = read_run(a)
    second, after = read_run(b)
    if (first["kernel_sha256"] != second["kernel_sha256"] or first["policy_sha256"] != second["policy_sha256"] or
            first["volume_sha256"].keys() != second["volume_sha256"].keys() or
            {k for k in first["volume_sha256"] if first["volume_sha256"][k] != second["volume_sha256"][k]} != {"graphics"}):
        raise ValueError("A/B requires identical instrumented kernel, policy, and all four non-composer volumes")
    common = min(len(before),len(after))
    if common < 2: raise ValueError("No comparable post-enforcement interval")
    return {"kernel_sha256":first["kernel_sha256"],"policy_sha256":first["policy_sha256"],
            "common_observed_updates":common,"baseline_graphics":first["volume_sha256"]["graphics"],
            "candidate_graphics":second["volume_sha256"]["graphics"],"baseline":metrics(before[:common],0),
            "candidate":metrics(after[:common],0),"source":"simpledrm completed primary-framebuffer copies"}


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("baseline",type=Path)
    p.add_argument("candidate",type=Path)
    args=p.parse_args()
    print(json.dumps(compare(args.baseline,args.candidate),indent=2))
