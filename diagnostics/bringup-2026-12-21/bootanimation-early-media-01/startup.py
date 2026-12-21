"""Use fixed windows and monotonic timestamps to compare two real #20 starts."""
import argparse
from hashlib import sha256
import json
import math
from pathlib import Path
import statistics
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"drm-opaque-copy-01"))
from opaque_receive import decode_opaque
from compare import read_run

BASE=ROOT/"physical-kernel20-opaque-vector-01"
KERNEL="7f4f8772976c8349d804b9b38e7fc77bed030473e5e53c1e8fd6ac10cbad1932"
FPS=30


def window(values):
    v=[n/1e6 for n in values]
    middle=statistics.median(v)
    extra=[max(n-1000/FPS,0) for n in v]
    return dict(count=len(v),median_ms=middle,p95_ms=sorted(v)[math.ceil(.95*len(v))-1],
                mean_ms=statistics.mean(v),max_ms=max(v),median_absolute_deviation_ms=statistics.median(
                    abs(x-middle) for x in v),median_excess_ms=statistics.median(extra),
                within_budget=sum(n*FPS<=1_000_000_000 for n in values),
                pauses_over_100ms=sum(x>100 for x in v),pauses_over_500ms=sum(x>500 for x in v))


def read(directory,variant):
    cap=directory/"capture"
    receipt,times=read_run(cap)
    wire=(cap/"phase-wire.bin").read_bytes()
    phases=decode_opaque(wire.splitlines(keepends=True))
    record=phases|{"wire_sha256":sha256(wire).hexdigest(),"status":"measured"}
    staged=json.loads((cap/"staged.json").read_bytes())
    sealed=ROOT/("bootanimation-early-media-01/media-01" if variant else "drm-cadence-01/graphics-vector-01")
    manifest=json.loads((sealed/"manifest.json").read_bytes())
    if (receipt["kernel_sha256"]!=KERNEL or receipt["phase_source"]!="br_opaque_frame" or
        receipt["manifest_sha256"]!=sha256((sealed/"manifest.json").read_bytes()).hexdigest() or
        receipt["volume_sha256"]!={i["name"]:i["sha256"] for i in manifest["volumes"]} or
        not staged["passed"] or staged["wire_digest"]!=manifest["bundle_sha256"] or
        staged["staged_bytes"]!=manifest["bundle_bytes"] or len(times)!=128 or
        record != json.loads((cap/"phases.json").read_bytes()) or
        record["coverage"]["opaque_timed_updates"]!=128 or
        [int(t) for line in wire.splitlines() if line.startswith(b"BRCAD/1 S ") for t in line.split()[3:]]!=times):
        raise ValueError("Demand an intact #20 run with the selected media and all timing records")
    barrier,=[int(line.split(b"=")[-1]) for line in wire.splitlines() if line.startswith(b"BRCAD/1 ENFORCING ")]
    intervals=[b-a for a,b in zip(times,times[1:])]
    return receipt,dict(source=directory.name,wire_sha256=record["wire_sha256"],
        usb_stage_ms=staged["host_ms"],first_update_since_kernel_ms=times[0]/1e6,
        first_update_after_enforcing_ms=(times[0]-barrier)/1e6,
        second_update_after_enforcing_ms=(times[1]-barrier)/1e6,
        first_gap_ms=intervals[0]/1e6,first_32=window(intervals[:32]),
        last_32=window(intervals[-32:]),all=window(intervals),
        worst_gap_number=intervals.index(max(intervals))+1,
        latest_25_in_71_to_74_ms=sum(71_000_000<=n<=74_000_000 for n in intervals[-25:]))


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--candidate",type=Path)
    p.add_argument("--output",type=Path,required=True)
    a=p.parse_args()
    original,e=read(BASE,False)
    result={"scope":"Framebuffer completions, counted in order from the first update. They may repeat a picture. No movie frame identifiers.",
            "budget_ms":1000/FPS,"target_excess_ms":0,"control":e}
    if a.candidate:
        trial,f=read(a.candidate,True)
        if (original["policy_sha256"]!=trial["policy_sha256"] or
            {n for n,h in original["volume_sha256"].items() if trial["volume_sha256"].get(n)!=h}!={"bootmedia"}):
            raise ValueError("Only bootmedia may differ")
        result["candidate"]=f
        result["delta_candidate_minus_control_ms"]={
            key:f[key]-e[key] for key in ("first_gap_ms","usb_stage_ms","first_update_after_enforcing_ms",
                                           "first_update_since_kernel_ms")}
        for key in ("first_32","last_32","all"):
            result["delta_candidate_minus_control_ms"][key]={m:f[key][m]-e[key][m] for m in
                ("median_ms","p95_ms","max_ms","mean_ms","median_excess_ms","median_absolute_deviation_ms")}
    with a.output.open("x") as out:
        json.dump(result,out,indent=2)
        out.write("\n")
    print(json.dumps(result.get("candidate",e)))


if __name__=="__main__":
    main()
