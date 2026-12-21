"""Summarize the saved #20 physical trace and the CPU declarations in the recovery DTB."""
from hashlib import sha256
import json
from pathlib import Path
import re
from statistics import median
import subprocess

HERE = Path(__file__).resolve().parent
RUN = HERE.parent / "physical-kernel20-opaque-vector-01"
LOG_SHA = "6fffbf6d1ced6b67938aa0cca6c610f5ad43bff98eaf5776707a2aec1158bbe5"
IMAGE_SHA = "543334ec6ea5efa864fd4d8be07e172207d6a429c2203f1f0eb3699e46eae15e"
DTB_SHA = "4fb1451d147cd7d7d0db340763c7fcc589b1d505db86edf61b42ccfa19483e3b"


def read(path, expected):
    raw = path.read_bytes()
    if sha256(raw).hexdigest() != expected:
        raise ValueError("Changed physical run")
    return raw


def summary(rows):
    return {"first": rows[0]["index"], "last": rows[-1]["index"],
            "median_ms": {k[:-3]: median(row[k] for row in rows) / 1e6
                          for k in ("interval_ns", "opaque_ns", "outside_opaque_ns")}}


def evidence():
    run = json.loads(read(RUN / "capture/phases.json", LOG_SHA))["phases"]
    rows = run["samples"]
    if len(rows) != 127 or any(r["opaque_ns"] + r["outside_opaque_ns"] != r["interval_ns"] for r in rows):
        raise ValueError("Inconsistent #20 trace")
    image = read(RUN / "package/recovery.img", IMAGE_SHA)
    dtb = image[16046144:16046144+148065]
    if sha256(dtb).hexdigest() != DTB_SHA:
        raise ValueError("Unexpected base DTB")
    tree = subprocess.check_output(["dtc", "-qqq", "-I", "dtb", "-O", "dts"], input=dtb).decode()
    cores = re.findall(r"cpu@\w+\s*\{([^{}]+)\}", tree)
    declared = [re.search(r'compatible = "([^"]+)"', c)[1] for c in cores
                if 'enable-method = "psci"' in c and 'status = "disabled"' not in c]
    cmdline = image[64:576] + image[608:1632]
    return {"trace_sha256": LOG_SHA, "recovery_sha256": IMAGE_SHA, "dtb_sha256": DTB_SHA,
            "psci_cores_declared": declared, "online_cores_observed": None,
            "header_caps_cpu_count": bool(re.search(rb"(?:maxcpus=|nr_cpus=|nosmp)", cmdline)),
            "first_16": summary(rows[:16]), "last_16": summary(rows[-16:]),
            "all": summary(rows), "longest": sorted(rows, key=lambda r: -r["interval_ns"])[:2],
            "observed_copy_fraction": run["opaque_fraction_of_observed_span"]}


if __name__ == "__main__":
    print(json.dumps(evidence(), indent=2))
