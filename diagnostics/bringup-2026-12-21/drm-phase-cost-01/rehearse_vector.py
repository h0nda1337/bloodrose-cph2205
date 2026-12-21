"""Offline D/E package comparison and simulated #19 handoff. No device access."""

import argparse
from datetime import datetime
from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from rehearse import (HERE, AndroidV2, Replay, capture, check_capture, check_package, inflate_ramdisk,
                      parse_newc, prepare_run, read_pinned, stream, trailer)
from package_pair import load_pins


def profile_data(arm):
    directory, pin, manifest, manifest_sha, _ = prepare_run.profile(arm)
    receipt = directory / "compile.json"
    compiled = json.loads(read_pinned(receipt, pin))
    volumes = load_pins(manifest, manifest_sha, receipt, pin)
    return compiled, {v.name: v.sha for v in volumes}


def vector_capture(run):
    link = Replay(b"BRDISPLAY/2 BEGIN kernel=19\nBRDISPLAY/2 STATE outcome=applied-stable\n"
                  b"BRDISPLAY/2 CONTINUE\n" + stream(128, "full") + trailer(128))
    summary = run / "package/pack-summary.json"
    saved = summary.read_bytes()
    compiled, hashes = profile_data("phase-vector")
    prior, baseline = profile_data("phase")
    assert [v for v in hashes if hashes[v] != baseline[v]] == ["graphics"]
    assert compiled["display_report"] == prior["display_report"]
    sources = compiled["pinned_source_sha256"]
    expected = prior["pinned_source_sha256"]
    assert sources.keys() == expected.keys() and [n for n in sources if sources[n] != expected[n]] == ["volume_pins.h"]

    def stage(preflight, volumes, after_staged):
        assert {v.name: v.sha for v in volumes} == hashes
        after_staged(link, {"marker": "synthetic E STAGED", "staged": True})
        assert not link.rx.read() and link.tx.getvalue() == b"BRDISPLAY/2 READY\nBRDISPLAY/2 ACK\n"
        return {"staged": True}

    with patch.object(capture, "capture_staged", stage):
        # Alter only this temporary test receipt. The receiver must reject it before transport.
        summary.write_text(json.dumps(json.loads(saved) | {"arm": "phase"}))
        try:
            prepare_run.collect(run)
        except ValueError as exc:
            assert "Package receipt differs" in str(exc) and not (run / "capture").exists()
        else:
            raise AssertionError("Accepted E as D")
        finally:
            summary.write_bytes(saved)
        assert prepare_run.collect(run) == 0
    report = json.loads((run / "capture/run.json").read_bytes())
    timing = json.loads((run / "capture/phases.json").read_bytes())
    assert report["measurable"] and report["phase_measurable"] and report["volume_sha256"] == hashes
    assert timing["phases"]["paired_intervals"] == 127
    return hashes


def image(path, pins):
    raw = read_pinned(path / "package/recovery.img", pins["candidate_sha256"])
    sections = AndroidV2(raw).components
    files = parse_newc(inflate_ramdisk(sections["ramdisk"]))
    build = json.loads(read_pinned(path / "package/build.json", pins["build_sha256"]))
    assert build["kernel_build"] == 19 and build["stock_avb_properties_verified"] and build["dt_preserved"]
    assert build["ramdisk_round_trip"] and build["init_sha256"] == profile_data(pins["arm"])[0]["elf_sha256"]
    return build, {entry.name: (entry.fields[1], sha256(entry.data).hexdigest()) for entry in files}


def vector_package(tmp):
    base, run = tmp / "baseline", tmp / "vector"
    old, _ = check_package(base)
    check_capture(base)
    run.mkdir()
    raw = (base / "preflight.json").read_bytes()
    (run / "preflight.json").write_bytes(raw)
    new = prepare_run.pack(run, "phase-vector", utc=datetime.fromisoformat(json.loads(raw)["observed_utc"]))
    assert old["kernel_sha256"] == new["kernel_sha256"] and old["policy_sha256"] == new["policy_sha256"]
    before, a = image(base, old)
    after, b = image(run, new)
    assert before["inherited_sections"] == after["inherited_sections"] and before["cmdline_delta"] == after["cmdline_delta"]
    assert a.keys() == b.keys() and all(a[name][0] == b[name][0] for name in a)
    changed = sorted(name for name in a if a[name] != b[name])
    assert changed == ["fixtures/self.pin", "init"] and new["policy_sha256"] == b["fixtures/policy.bin"][1]
    return {"fixture_D": old, "fixture_E": new, "ramdisk_delta": changed}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True, type=Path)
    output = parser.parse_args().output.resolve()
    if output.parent != HERE or output.exists() or not __debug__:
        parser.error("Choose a fresh local output and enable Python assertions")
    with TemporaryDirectory(dir=HERE) as work:
        tmp = Path(work)
        proof = vector_package(tmp)
        volumes = vector_capture(tmp / "vector")
    proof.update(synthetic_observation_only=True, physical_execution=False, mixed_receipt_rejected=True,
                 launcher_source_delta=["volume_pins.h"], verified_by_installer_checks=True,
                 synthetic_paired_intervals=127, volume_sha256=volumes)
    with output.open("x") as out:
        json.dump(proof, out, indent=2)
        out.write("\n")
    print(json.dumps(proof, indent=2))
