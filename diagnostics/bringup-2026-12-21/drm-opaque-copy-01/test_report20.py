"""Exercise report statistics with synthetic captures and reject mismatched evidence."""

import json
from pathlib import Path
from tempfile import TemporaryDirectory

from physical_report20 import ROOT, SOURCES, check_capture, check_install, compare, read_run
from rehearse import Replay, capture, receive_phases, stream, trailer


def simulate(cap, number, pairs):
    cap.mkdir()
    method, decoder = SOURCES[number][1:]
    raw = stream(128, "full") + b" ".join(trailer(128).split()[:3] + pairs) + b"\n"
    link = Replay(f"BRDISPLAY/2 BEGIN kernel={number}\n".encode() +
                  b"BRDISPLAY/2 STATE outcome=applied-stable\nBRDISPLAY/2 CONTINUE\n" + raw)
    with (cap / "display.jsonl").open("x") as display:
        stable = capture.panel(link, display, number)
    with (cap / "cadence.jsonl").open("x") as evidence:
        phases = receive_phases(link, evidence, cap, decode_record=decoder)
    receipt = {"measurable": stable and phases["cadence"]["measurable"], "staged": True,
               "phase_measurable": bool(phases["phases"]), "phase_status": phases["status"]}
    if number == 20:
        receipt.update(phase_source=method, kernel_build=number)
    (cap / "run.json").write_text(json.dumps(receipt))
    return check_capture(cap, number, *read_run(cap))


def rejected(function, *args):
    try:
        function(*args)
    except ValueError:
        return
    raise AssertionError("Accepted an inconsistent record")


def run(tmp):
    normal, regular = simulate(tmp / "regular", 19, [b"3000000,1"] * 128)
    cases = [b"1999999,1"] * 128
    cases[2] = b"2000000,1"
    cases[120] = b"0,0"
    cap = tmp / "mixed"
    fast, current = simulate(cap, 20, cases)
    assert normal["overall"]["drm_fb_blit"]["median_ms"] == 3
    assert fast["generic_or_unmeasurable_updates"] == 1
    assert fast["eligible_timed_updates"]["strictly_below_2_ms"] == 126
    assert fast["overall"]["br_opaque_frame"]["strictly_below_2_ms"] == 124
    assert fast["first_32"]["br_opaque_frame"]["strictly_below_2_ms"] == 31
    assert fast["last_32"]["br_opaque_frame"]["strictly_below_2_ms"] == 30
    assert fast["last_32"]["outside_br_opaque_frame"]["total_ns"] == 30 * 48_000_001
    comparison = compare(regular, current)
    assert len(comparison["common_eligible_indices"]) == 125
    assert comparison["kernel19"]["paired_intervals"] == comparison["kernel20"]["paired_intervals"] == 125
    assert comparison["kernel20"]["br_opaque_frame"]["total_ns"] == 124 * 1_999_999 + 2_000_000
    empty, gaps = simulate(tmp / "gaps", 20, [b"0,0"] * 128)
    assert empty["overall"]["paired_intervals"] == 0 and not gaps
    assert "median_ms" not in empty["overall"]["br_opaque_frame"]
    rejected(check_capture, cap, 19, *read_run(cap))
    evidence = cap / "phase-wire.bin"
    evidence.write_bytes(evidence.read_bytes().replace(b"1999999,1", b"1000000,1", 1))
    rejected(check_capture, cap, 20, *read_run(cap))
    # Verify that the earlier D run cannot be used for E if the evidence is present.
    old = ROOT / "physical-kernel19-phase-pool-fixed-01"
    if (old / "capture/run.json").exists():
        receipt, times = read_run(old / "capture")
        check_capture(old / "capture", 19, receipt, times)
        rejected(check_install, old, 19, receipt)


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("Enable Python assertions for this test")
    with TemporaryDirectory(dir=Path(__file__).resolve().parent) as folder:
        run(Path(folder))
    print("PASS strict 2 ms bound, fixed windows, gaps, paired E indices and rejection checks")
