"""Offline #20 recovery and CDC checks using E on both sides of the comparison."""

import argparse
from datetime import datetime
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "drm-phase-cost-01"))
from rehearse import (AndroidV2, PREFLIGHT, PREFLIGHT_SHA, RAM_KERNELS, Replay, capture, inflate_ramdisk,
                      parse_newc, prepare_run, read_pinned, receive_phases, stream, trailer)
from rehearse_vector import profile_data, vector_capture
from opaque_receive import decode_opaque


def check_protocol(tmp):
    mixed = b"BRBLIT/1 5 300000000 7000000,2 7000000,2 0,0 7000000,2 7000000,2\n"
    cases = {
        "fast": (stream(5) + trailer(5), "measured"),
        "mixed": (stream(5) + mixed, "measured"),
        "all-gaps": (stream(5) + mixed.replace(b"7000000,2", b"0,0"), "no-valid-pairs"),
        "isolated": (stream(3) + b"BRBLIT/1 3 200000000 0,0 7000000,2 0,0\n", "no-valid-pairs"),
        "disconnected": (stream(5), "invalid-or-incomplete"),
        "bad-count": (stream(5) + trailer(3), "invalid-or-incomplete"),
        "bad-pair": (stream(5) + mixed.replace(b"0,0", b"2,0"), "invalid-or-incomplete"),
        "unavailable": (stream(5) + b"BRBLIT/1 unavailable\n", "unavailable"),
    }
    for case, (raw, expected) in cases.items():
        out = tmp / case
        out.mkdir()
        with (out / "cadence.jsonl").open("x") as record:
            actual = receive_phases(Replay(raw), record, out, decode_record=decode_opaque)
        assert actual["status"] == expected and actual["cadence"]["measurable"], case
        assert "drm_fb_blit" not in json.dumps(actual)
        if actual["phases"]:
            assert actual["phases"]["br_opaque_frame"]["median_ms"] == 7
            assert actual["phases"]["outside_br_opaque_frame"]["median_ms"] == 43
            assert actual["phases"]["opaque_fraction_of_observed_span"] == 0.14
            assert actual["phases"]["paired_intervals"] == (2 if case == "mixed" else 4)
        if case == "mixed":
            assert actual["coverage"]["opaque_timed_updates"] == 4
            assert actual["coverage"]["generic_or_unmeasurable_updates"] == 1
            assert [s["index"] for s in actual["phases"]["samples"]] == [1, 4]
        if case == "all-gaps":
            assert actual["coverage"]["opaque_timed_updates"] == 0
            assert not actual["phases"]
    legacy = Replay(b"BRDISPLAY/2 BEGIN kernel=19\n")
    try:
        capture.panel(legacy, BytesIO(), 20)
    except ValueError as exc:
        assert "#20" in str(exc) and not legacy.tx.getvalue()
    else:
        raise AssertionError("Accepted a #19 handoff for a #20 run")
    return {case: status for case, (_, status) in cases.items()}


def opaque_capture(run):
    compiled, hashes = profile_data("opaque-vector")
    prior, baseline = profile_data("phase-vector")
    assert baseline == hashes and compiled["policy_sha256"] == prior["policy_sha256"]
    assert compiled["display_report"]["phase_source"] == "br_opaque_frame"
    sources = compiled["pinned_source_sha256"]
    expected = prior["pinned_source_sha256"]
    assert sources.keys() == expected.keys()
    changed = sorted(n for n in sources if sources[n] != expected[n])
    assert changed == ["handoff/ram14/physical_entry.h", "handoff/ram14/physical_handoff16.h"]
    wire = (b"BRDISPLAY/2 BEGIN kernel=20\nBRDISPLAY/2 STATE outcome=applied-stable\n"
            b"BRDISPLAY/2 CONTINUE\n" + stream(128, "full") + trailer(128))

    def stage(preflight, volumes, after_staged):
        assert {v.name: v.sha for v in volumes} == hashes
        link = Replay(wire)
        after_staged(link, {"marker": "synthetic #20 STAGED", "staged": True})
        assert not link.rx.read() and link.tx.getvalue() == b"BRDISPLAY/2 READY\nBRDISPLAY/2 ACK\n"
        return {"staged": True}

    with patch.object(capture, "capture_staged", stage):
        assert prepare_run.collect(run) == 0
    report = json.loads((run / "capture/run.json").read_bytes())
    actual = json.loads((run / "capture/phases.json").read_bytes())
    assert report["measurable"] and report["phase_measurable"] and report["volume_sha256"] == hashes
    assert report["phase_source"] == "br_opaque_frame" and actual["phase_source"] == "br_opaque_frame"
    assert actual["coverage"]["opaque_timed_updates"] == 128
    assert actual["phases"]["paired_intervals"] == 127 and "drm_fb_blit" not in json.dumps(actual)
    return {"launcher_source_delta": changed, "volume_sha256": hashes, "synthetic_paired_intervals": 127}


def fixture(tmp, arm, number):
    folder = tmp / arm
    folder.mkdir()
    raw = read_pinned(PREFLIGHT, PREFLIGHT_SHA)
    (folder / "preflight.json").write_bytes(raw)
    pins = prepare_run.pack(folder, arm, utc=datetime.fromisoformat(json.loads(raw)["observed_utc"]))
    build = json.loads(read_pinned(folder / "package/build.json", pins["build_sha256"]))
    sections = AndroidV2(read_pinned(folder / "package/recovery.img", pins["candidate_sha256"])).components
    entries = parse_newc(inflate_ramdisk(sections["ramdisk"]))
    assert build["kernel_build"] == number and pins["kernel_sha256"] == RAM_KERNELS[number].sha256
    assert build["stock_avb_properties_verified"] and build["dt_preserved"] and build["ramdisk_round_trip"]
    assert build["init_sha256"] == profile_data(arm)[0]["elf_sha256"]
    files = {item.name: (item.fields[1], sha256(item.data).hexdigest()) for item in entries}
    assert files["fixtures/policy.bin"][1] == pins["policy_sha256"]
    return pins, build, files


def check_packages(tmp):
    old, before, a = fixture(tmp, "phase-vector", 19)
    vector_capture(tmp / "phase-vector")
    new, after, b = fixture(tmp, "opaque-vector", 20)
    assert old["policy_sha256"] == new["policy_sha256"] and old["volume_manifest_sha256"] == new["volume_manifest_sha256"]
    assert before["inherited_sections"] == after["inherited_sections"] and before["cmdline_delta"] == after["cmdline_delta"]
    assert a.keys() == b.keys() and all(a[name][0] == b[name][0] for name in a)
    delta = sorted(name for name in a if a[name] != b[name])
    assert delta == ["fixtures/self.pin", "init"]
    return {"fixture_19": old, "fixture_20": new, "ramdisk_delta": delta, "verified_by_installer_checks": True}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True, type=Path)
    output = parser.parse_args().output.resolve()
    if output.parent != HERE or output.exists() or not __debug__:
        parser.error("Choose a fresh local output and enable Python assertions")
    with TemporaryDirectory(dir=HERE) as work:
        tmp = Path(work)
        cases = check_protocol(tmp)
        proof = check_packages(tmp) | opaque_capture(tmp / "opaque-vector")
    proof.update(synthetic_observation_only=True, physical_execution=False, receiver_cases=cases,
                 rejected_prior_handoff=True, kernel20_phase_source="br_opaque_frame")
    with output.open("x") as out:
        json.dump(proof, out, indent=2)
        out.write("\n")
    print(json.dumps(proof, indent=2))
