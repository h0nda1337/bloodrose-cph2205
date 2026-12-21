"""Validate the #19 package against #18 D and simulate the USB stream without devices."""

import argparse
from datetime import datetime, timedelta
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
CADENCE = HERE.parent / "drm-cadence-01"
sys.path.insert(0, str(CADENCE))
import capture
import prepare_run
from package_pair import (ARMS, AndroidV2, POLICY_SHA, PREFLIGHT, PREFLIGHT_SHA, RAM_KERNELS,
                          inflate_ramdisk, parse_newc, read_pinned)
from receive import BEGIN
from phase_receive import receive_phases


class Replay:
    def __init__(self, raw):
        self.rx = BytesIO(raw)
        self.tx = BytesIO()

    def read(self, n):
        data = self.rx.read(n)
        if not data:
            raise OSError("Simulated disconnect")
        return data

    def write(self, data):
        return self.tx.write(data)


def stream(n, reason="deadline"):
    times = [100_000_000 + 50_000_000 * i for i in range(n)]
    raw = BEGIN + b"BRCAD/1 ENFORCING from_ns=90000000\n"
    for i in range(0, n, 8):
        raw += f"BRCAD/1 S {i} ".encode() + b" ".join(str(t).encode() for t in times[i:i+8]) + b"\n"
    raw += f"BRCAD/1 END reason={reason} count={n}\n".encode()
    return raw


def trailer(n):
    return f"BRBLIT/1 {n} {100_000_000 + (n-1)*50_000_000}".encode() + b" 7000000,2" * n + b"\n"


def check_receiver(tmp):
    cases = {
        "full": (stream(128, "full") + trailer(128), "measured"),
        "deadline": (stream(2) + trailer(2), "measured"),
        "exited": (stream(3, "exited") + trailer(3), "measured"),
        "short": (stream(1), "no-eligible-trailer"),
        "empty": (stream(0), "no-eligible-trailer"),
        "failed": (stream(3, "failed"), "no-eligible-trailer"),
        "unavailable": (stream(3) + b"BRBLIT/1 unavailable\n", "unavailable"),
        "disconnected": (stream(3), "invalid-or-incomplete"),
        "mismatch": (stream(3) + trailer(2), "invalid-or-incomplete"),
        "truncated": (stream(3) + trailer(3)[:-1], "invalid-or-incomplete"),
        "malformed": (stream(3) + trailer(3).replace(b"7000000,2", b"0,2"), "invalid-or-incomplete"),
    }
    summary = {}
    for case, (wire, expected) in cases.items():
        out = tmp / case
        out.mkdir()
        link = Replay(wire)
        with (out / "cadence.jsonl").open("x") as evidence:
            actual = receive_phases(link, evidence, out)
        assert not link.rx.read() and actual["status"] == expected, case
        assert bool(actual["phases"]) == (expected == "measured")
        assert actual == json.loads((out / "phases.json").read_bytes())
        if expected == "measured":
            assert actual["wire_sha256"] == sha256(wire).hexdigest()
            assert actual["phases"]["drm_fb_blit"]["median_ms"] == 7
            assert actual["phases"]["outside_drm_fb_blit"]["median_ms"] == 43
        summary[case] = expected
    return summary


def check_package(run):
    old = json.loads(read_pinned(PREFLIGHT, PREFLIGHT_SHA))
    instant = datetime.fromisoformat(old["observed_utc"])
    properties = {"ro.product.model": "CPH2205", "ro.product.manufacturer": "OPPO", "sys.boot_completed": "1",
                  "ro.bootmode": "normal", "ro.build.version.release": "13", "ro.build.version.ota": prepare_run.target.OTA}
    replies = {("shell", "getprop", name): value for name, value in properties.items()}
    replies[("get-serialno",)] = old["serial"]
    replies[("shell", "uname", "-r")] = "4.19.191+"
    replies[("shell", "dumpsys", "battery")] = f"level: {old['battery_percent']}\nscale: 100\n"
    prepare_run.preflight(run, reader=lambda *args: replies[args], utc=instant)
    assert json.loads((run / "preflight.json").read_bytes()) == old
    try:
        prepare_run.pack(run, "phase", utc=instant + timedelta(seconds=121))
    except ValueError as exc:
        assert "120 seconds" in str(exc)
    else:
        raise ValueError("A stale synthetic preflight was accepted")
    packed = prepare_run.pack(run, "phase", utc=instant)
    baseline = CADENCE / "cd-fixture-01/pool-fixed"
    prior = json.loads((baseline / "build.json").read_bytes())
    build = json.loads((run / "package/build.json").read_bytes())
    assert build["kernel_build"] == 19 and build["kernel_sha256"] == RAM_KERNELS[19].sha256
    assert build["dt_preserved"] and build["stock_avb_properties_verified"] and build["ramdisk_round_trip"]
    assert build["cmdline_delta"] == prior["cmdline_delta"] and build["inherited_sections"] == prior["inherited_sections"]
    assert packed["policy_sha256"] == POLICY_SHA and packed["volume_manifest_sha256"] == ARMS["pool-fixed"][2]
    before = json.loads(read_pinned(CADENCE / "launcher-pool-fixed-01/compile.json", ARMS["pool-fixed"][0]))
    after = json.loads(read_pinned(prepare_run.PHASE_LAUNCHER / "compile.json", prepare_run.PHASE_COMPILE))
    sources = after["pinned_source_sha256"]
    assert sources.keys() == before["pinned_source_sha256"].keys()
    changed = sorted(name for name in sources if sources[name] != before["pinned_source_sha256"][name])
    assert changed == ["handoff/ram14/observer.h", "handoff/ram14/physical_entry.h",
                       "handoff/ram14/physical_handoff16.h"]

    def members(path, expected):
        image = AndroidV2(read_pinned(path, expected))
        files = parse_newc(inflate_ramdisk(image.components["ramdisk"]))
        return {entry.name: (entry.fields[1], entry.data) for entry in files}

    a = members(baseline / "recovery.fixture.img", prior["candidate_sha256"])
    b = members(run / "package/recovery.img", packed["candidate_sha256"])
    assert a.keys() == b.keys() and all(a[name][0] == b[name][0] for name in a)
    assert sorted(name for name in a if a[name] != b[name]) == ["fixtures/self.pin", "init"]
    assert sha256(b["init"][1]).hexdigest() == after["elf_sha256"]
    assert sha256(b["fixtures/policy.bin"][1]).hexdigest() == POLICY_SHA
    return packed, changed


def check_capture(run):
    wire = (b"BRDISPLAY/2 BEGIN kernel=19\nBRDISPLAY/2 STATE outcome=applied-stable\nBRDISPLAY/2 CONTINUE\n"
            + stream(128, "full") + trailer(128))
    baseline = json.loads((CADENCE / "cd-fixture-01/verification.json").read_bytes())["arms"]["pool-fixed"]
    def stage(preflight, volumes, after_staged):
        assert {v.name: v.sha for v in volumes} == baseline["volume_sha256"]
        link = Replay(wire)
        after_staged(link, {"marker": "offline synthetic STAGED", "staged": True})
        assert not link.rx.read() and link.tx.getvalue() == b"BRDISPLAY/2 READY\nBRDISPLAY/2 ACK\n"
        return {"staged": True}

    with patch.object(capture, "capture_staged", stage):
        assert prepare_run.collect(run) == 0
    evidence = run / "capture"
    result = json.loads((evidence / "run.json").read_bytes())
    phases = json.loads((evidence / "phases.json").read_bytes())
    assert result["measurable"] and result["phase_measurable"]
    assert phases["phases"]["paired_intervals"] == 127
    return result["volume_sha256"]


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    output = parser.parse_args().output.resolve()
    if output.parent != HERE or output.exists() or not __debug__:
        parser.error("Use a fresh path in this experiment with Python assertions enabled")
    with TemporaryDirectory(dir=HERE) as folder:
        tmp = Path(folder)
        cases = check_receiver(tmp)
        packed, delta = check_package(tmp / "trial")
        volumes = check_capture(tmp / "trial")
    proof = {"synthetic_observation_only": True, "physical_execution": False, "fixture_package": packed,
             "changed_launcher_sources": delta, "verified_by_installer_checks": True,
             "old_preflight_rejected": True, "volume_sha256": volumes, "receiver_cases": cases,
             "synthetic_paired_intervals": 127}
    with output.open("x") as f:
        json.dump(proof, f, indent=2)
        f.write("\n")
    print(json.dumps(proof, indent=2))
