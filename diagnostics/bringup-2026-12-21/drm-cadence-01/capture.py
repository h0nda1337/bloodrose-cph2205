"""Receive a #18 through #22 run after its ordinary device preflight."""
import argparse
import json
import os
from pathlib import Path
import re
import sys
import time

from receive import receive

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT / "kernel14-physical-launcher-01"))
from transport import base, capture_staged, display_line, load_pins, read_verified_json, save_staged


def panel(connection, stream, kernel_build=18):
    def write(raw):
        base.write_exact(connection, raw, time.monotonic()+1)
    def save(row):
        stream.write(json.dumps(row)+"\n")
        stream.flush()
        os.fsync(stream.fileno())
    if display_line(connection, time.monotonic()+8) != f"BRDISPLAY/2 BEGIN kernel={kernel_build}\n".encode():
        raise ValueError(f"Expected #{kernel_build} panel handoff")
    save({"event":"begin", "kernel_build":kernel_build})
    write(b"BRDISPLAY/2 READY\n")
    line = display_line(connection, time.monotonic()+45, limit=2112)
    result = re.fullmatch(rb"BRDISPLAY/2 STATE (outcome=[a-z-]+(?: [a-z][a-z0-9_]*=[A-Za-z0-9_./:+-]+)*)\n", line)
    if result:
        raw = result[1].decode()
        items = [w.split("=",1) for w in raw.split()]
        if len(items) != len(dict(items)):
            raise ValueError("Repeated driver field")
        ok = dict(items)["outcome"] in ("applied-stable", "already-retired")
        save({"event":"driver_state","raw":raw,"driver_verified":ok})
    elif re.fullmatch(rb"BRDISPLAY/2 ERROR stage=(?:watchdog|attribute|command|readback) errno=[0-9]+\n", line):
        save({"event":"driver_error", "raw":line.decode().rstrip()})
        ok = False
    else:
        raise ValueError("Malformed handoff result")
    write(b"BRDISPLAY/2 ACK\n")
    if display_line(connection, time.monotonic()+6) != b"BRDISPLAY/2 CONTINUE\n":
        raise ValueError("Driver did not acknowledge the handoff")
    save({"event":"handoff_complete","verified":ok})
    return ok


def main(args):
    out = args.output.resolve()
    if out.exists() or not out.is_relative_to(ROOT) or not out.parent.is_dir():
        raise ValueError("Choose a fresh evidence directory in BloodRose")
    loader = load_pins
    if args.compile.resolve().parent.parent == ROOT / "physical-ui-preview-01":
        from prepare_run import profile
        ui_profile = {"launcher-01":"ui-preview", "launcher-heap-01":"ui-heap", "launcher-mirror-01":"ui-mirror",
                      "launcher-env-01":"ui-env", "launcher-radio-01":"ui-radio",
                      "launcher-location-01":"ui-location", "launcher-user0-01":"ui-user0"}
        folder, compile_sha, manifest, manifest_sha, _ = profile(ui_profile[args.compile.resolve().parent.name])
        if ((args.compile.resolve(), args.compile_sha256, args.manifest.resolve(), args.manifest_sha256)
                != (folder / "compile.json", compile_sha, manifest, manifest_sha)):
            raise ValueError("Wrong full-product UI profile")
        sys.path.insert(0, str(ROOT / "physical-ui-capacity-01"))
        from ui_volumes import load_pins as loader
    volumes = loader(args.manifest, args.manifest_sha256, args.compile, args.compile_sha256)
    compiled = read_verified_json(args.compile, args.compile_sha256)
    report = compiled.get("display_report", {})
    kernel_build = report.get("kernel_build")
    if ((kernel_build, report.get("phase_protocol"), report.get("phase_source")) not in
            ((18, None, None), (19, "BRBLIT/1", None), (20, "BRBLIT/1", "br_opaque_frame"),
             (21, "BRBLIT/1", "br_opaque_frame"), (22, "BRBLIT/1", "br_opaque_frame")) or
            report.get("movie_protocol") != ("BRMOVIE/1" if kernel_build in (21, 22) else None) or
            report.get("cpu_protocol") != ("BRCPU/1" if kernel_build == 22 else None) or
            (report.get("protocol"), report.get("cadence_protocol")) != ("BRDISPLAY/2", "BRCAD/1")):
        raise ValueError("Wrong kernel or observation protocol")
    image = read_verified_json(args.recovery_build, args.recovery_build_sha256)
    if (image.get("fixture_only") or image["kernel_build"] != kernel_build or image["init_sha256"] != compiled["elf_sha256"] or
            image["asset_files"]["fixtures/policy.bin"]["sha256"] != compiled["policy_sha256"] or
            not re.fullmatch("[0-9a-f]{64}",image["kernel_sha256"])):
        raise ValueError("Recovery build, enforcing policy or launcher differs")
    if kernel_build in (19, 20, 21, 22):
        sys.path.insert(0, str(ROOT / "kernel14-recovery-pack-01"))
        sys.path.insert(0, str(ROOT / "drm-phase-cost-01"))
        from ram_kernel_profiles import RAM_KERNELS
        from phase_receive import receive_phases
        if image["kernel_sha256"] != RAM_KERNELS[kernel_build].sha256:
            raise ValueError(f"Phase timing requires the pinned #{kernel_build} kernel")
        phase_options = {}
        if kernel_build in (20, 21, 22):
            sys.path.insert(0, str(ROOT / "drm-opaque-copy-01"))
            from opaque_receive import decode_opaque
            phase_options["decode_record"] = decode_opaque
        if kernel_build == 21:
            sys.path.insert(0, str(ROOT / "drm-movie-observer-01"))
            from movie_receive import decode_movie_phases, receive_with_movies
            phase_options["decode_record"] = decode_movie_phases
        if kernel_build == 22:
            sys.path.insert(0, str(ROOT / "drm-cpu-observer-01"))
            from cpu_receive import decode_cpu_phases, receive_with_cpu
            phase_options["decode_record"] = decode_cpu_phases
    out.mkdir()
    succeeded = False
    phases = None
    movies = None
    cpu = None
    def observe(tty, staged):
        nonlocal succeeded, phases, movies, cpu
        save_staged(out / "staged.json", staged)
        with (out / "display.jsonl").open("x") as display:
            stable = panel(tty, display, kernel_build)
        with (out / "cadence.jsonl").open("x") as evidence:
            if kernel_build in (19, 20, 21, 22):
                if kernel_build == 22:
                    phases, movies, cpu = receive_with_cpu(tty, evidence, out, **phase_options)
                elif kernel_build == 21:
                    phases, movies = receive_with_movies(tty, evidence, out, **phase_options)
                else:
                    phases = receive_phases(tty, evidence, out, **phase_options)
                completed = phases["cadence"]["measurable"]
            else:
                completed = receive(tty, evidence)
        succeeded = stable and completed
    error = None
    try:
        result = capture_staged(args.host_preflight, volumes, after_staged=observe)
    except (OSError, ValueError, RuntimeError) as exc:
        result = {"staged": (out/"staged.json").exists()}
        error = str(exc)
    summary = {"measurable":succeeded, "staged":result.get("staged",False),
               "manifest_sha256":args.manifest_sha256, "compile_sha256":args.compile_sha256,
               "launcher_sha256":compiled["elf_sha256"], "policy_sha256":compiled["policy_sha256"],
               "kernel_sha256":image["kernel_sha256"], "recovery_sha256":image["candidate_sha256"],
               "recovery_build_sha256":args.recovery_build_sha256, "error":error,
               "volume_sha256":{v.name:v.sha for v in volumes}}
    if kernel_build in (20, 21, 22):
        summary["phase_source"] = report["phase_source"]
        summary["kernel_build"] = kernel_build
    if kernel_build in (19, 20, 21, 22):
        summary["phase_measurable"] = bool(succeeded and phases and phases["phases"])
        summary["phase_status"] = phases["status"] if phases else "no-phase-record"
        succeeded = summary["phase_measurable"]
    if kernel_build in (21, 22):
        summary["movie_status"] = movies["status"] if movies else "no-movie-record"
        summary["known_movie_samples"] = sum(r["kind"] == "match" for r in (movies or {}).get("rows", []))
        summary["movie_measurable"] = bool(succeeded and summary["known_movie_samples"] >= 2)
        succeeded = summary["movie_measurable"]
    if kernel_build == 22:
        summary["cpu_status"] = cpu["status"] if cpu else "no-cpu-record"
        summary["valid_cpu_samples"] = (cpu or {}).get("valid_samples", 0)
        summary["cpu_measurable"] = bool(succeeded and summary["cpu_status"] == "observed"
                                        and summary["valid_cpu_samples"] >= 2)
        succeeded = summary["cpu_measurable"]
    (out/"run.json").write_text(json.dumps(summary,indent=2)+"\n")
    return 0 if succeeded else 1


if __name__ == "__main__":
    p=argparse.ArgumentParser(description=__doc__)
    for key in ("manifest","compile","host-preflight","output","recovery-build"):
        p.add_argument("--"+key,type=Path,required=True)
    p.add_argument("--manifest-sha256",required=True)
    p.add_argument("--compile-sha256",required=True)
    p.add_argument("--recovery-build-sha256",required=True)
    raise SystemExit(main(p.parse_args()))
