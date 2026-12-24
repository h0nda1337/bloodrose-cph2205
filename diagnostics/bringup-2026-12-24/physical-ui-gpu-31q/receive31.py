"""Validate, then collect the exact CPH2205 #31 profile."""
import profile31 as r
import touch_report
import gpu_report as screen_report
from profile31 import ROOT, BUNDLE_SHA, BUNDLE_BYTES
from hashlib import sha256
import gzip, json, sys
from pathlib import Path
control = r.parent.host.dependencies()
_check_helpers=control._check_helpers
capture,transport,cpu_receive=control.capture,control.transport,control.cpu_receive
_read_json=control._read_json

def profile31():
    _check_helpers()
    r.check_inputs()
    r.kernel()
    # launcher() checks source, binary and the signed-off manifest via ui_volumes.load_pins.
    folder, compiled, volumes = r.launcher(31, r.COMPILE31, r.MANIFEST31)
    r.need(folder == r.LAUNCHER and compiled["display_report"] == dict(
        kernel_build=31, protocol="BRDISPLAY/2", cadence_protocol="BRCAD/1",
        phase_protocol="BRBLIT/1", phase_source="br_opaque_frame",
        movie_protocol="BRMOVIE/1", cpu_protocol="BRCPU/1", touch_protocol="BRTCH/2", input_protocol="BRINPUT/7"), "Unexpected display protocol")
    r.need(len(volumes) == 5 and tuple(v.name for v in volumes) == r.volumes.ROLES and
           sum(v.size for v in volumes) == BUNDLE_BYTES and
           r.volumes.bundle_digest(volumes) == BUNDLE_SHA, "Wrong five-volume UI bundle")
    return compiled, volumes


def _check_summary(summary, build, build_sha, compiled):
    r.need(summary == dict(
        arm="gpu-31q", candidate_sha256=build["candidate_sha256"], kernel_sha256=r.IMAGE_SHA,
        policy_sha256=compiled["policy_sha256"], build_sha256=build_sha,
        compile_receipt_sha256=r.COMPILE31, volume_manifest_sha256=r.MANIFEST31,
        manifest=(r.LAUNCHER/"manifest.json").relative_to(ROOT).as_posix()),
        "Pack receipt does not match the #31 launcher")
    r.need(build.get("retained_image") is True and not build.get("fixture_only") and
           build["kernel_build"] == 31 and build["kernel_sha256"] == r.IMAGE_SHA and
           build["init_sha256"] == r.ELF31 and build["trial"] == r.PROFILE.trial and
           build["candidate_size_bytes"] == r.pack.PARTITION_SIZE and
           build["stock_avb_properties_verified"] and build["ramdisk_round_trip"] and
           r.dt_receipt(build) and build["protected_header_matches_requested"] and
           build["oem_signature"] is False and build["physical_execution_verified"] is False,
           "Unsupported recovery receipt")


def _check_image(raw, build, compiled, preflight, canonical):
    """Validate the retained candidate against its real preflight, never the rehearsal fixture."""
    pack = r.pack
    r.need(len(raw) == pack.PARTITION_SIZE and pack.sha(raw) == build["candidate_sha256"],
           "Recovery size or digest changed")
    parent = pack.AndroidV2(r.read(pack.PARENT, pack.PARENT_SHA, pack.PARTITION_SIZE))
    expected, delta = pack.append_cmdline_tokens(parent.header, [*r.BASE_TOKENS, r.BRD])
    parsed = pack.AndroidV2(raw)
    r.need(parsed.page == parent.page == 2048 and build["cmdline_delta"] == delta and
           pack.protected_rebuild_header(parsed.header) == pack.protected_rebuild_header(expected) and
           not any(parsed.header[pack.EXTRA_CMDLINE]) and
           parsed.header[pack.PRIMARY_CMDLINE] == expected[pack.PRIMARY_CMDLINE],
           "Unexpected protected header or command line")
    parts = parsed.components
    r.need(all(parts[k] == parent.components[k] for k in ("dtb", "second")) and
           parts["recovery_dtbo"] == r.table(parent.components["recovery_dtbo"]) and
           pack.properties(raw) == pack.properties(r.read(pack.STOCK, pack.STOCK_SHA, pack.PARTITION_SIZE)) and
           gzip.decompress(parts["kernel"]) == r.read(r.PROFILE.image, r.IMAGE_SHA, r.PROFILE.size),
           "Unexpected AVB properties, inherited sections or kernel")
    with r.paths():
        r.verify_ram14_preflight(raw, preflight)
        r.helper_pair(31)[1](raw, build)
    entries = pack.parse_newc(pack.inflate_ramdisk(parts["ramdisk"]))
    data = {"fixtures/policy.bin": r.read(r.POLICY, compiled["policy_sha256"]),
            "fixtures/self.pin": f"{compiled['elf_bytes']} {r.ELF31}\n".encode(),
            "host-preflight.txt": canonical}
    data.update(r.gpu_assets())
    assets = {name: (0o400, payload) for name, payload in sorted(data.items())}
    expected_assets = {k: dict(mode="0400", sha256=pack.sha(v), bytes=len(v)) for k,v in data.items()}
    launcher = r.read(r.LAUNCHER / compiled["binary"], r.ELF31)
    r.need(entries == pack.archive_entries(launcher, r.DIRECTORIES, assets) and
           [e.name for e in entries] == build["initramfs_entries"] and
           build["asset_files"] == expected_assets, "Unexpected initramfs or launcher assets")


def _decode31(lines):
    # #31 preserves the #22 driver and trailer layout. Bind the phase receipt
    # to the same kernel as the mandatory #31 display handshake.
    return cpu_receive.decode_cpu_phases(lines) | {"kernel_build": 31}


_receive_cpu31 = r.isolated(cpu_receive.receive_with_cpu, decode_cpu_phases=_decode31)


def _record(out, compiled, volumes, build_sha, image_sha, stage):
    out.mkdir()
    staged = stable = False
    phases = movies = cpu = error = None

    def observe(tty, status):
        nonlocal staged, stable, phases, movies, cpu
        r.need(not staged and status.get("passed") is True and status.get("staged") is True and
               status.get("wire_digest") == BUNDLE_SHA and status.get("verified") == status.get("mounted") == 5 and
               status.get("staged_bytes") == BUNDLE_BYTES and
               status.get("marker") == f"BRVOL/1 STAGED {BUNDLE_SHA} 5 {BUNDLE_BYTES}",
               "Unexpected STAGED receipt")
        # The pinned save_staged fsyncs and prints the marker with flush=True
        # before the first display read. The caller can notify the observer now.
        transport.save_staged(out / "staged.json", status)
        staged = True
        with (out / "display.jsonl").open("x", encoding="utf-8") as display:
            stable = capture.panel(tty, display, 31)
        with (out / "cadence.jsonl").open("x", encoding="utf-8") as evidence:
            phases, movies, cpu = _receive_cpu31(tty, evidence, out, decode_record=_decode31)

        if cpu and cpu["status"]=="observed":
            touch_report.capture(tty,out,transport.display_line)
            screen_report.capture(tty,out,transport.display_line)
    try:
        stage(observe)
        r.need(staged, "No valid STAGED result")
    except (OSError, ValueError, RuntimeError) as exc:
        error = str(exc)
    measurable = bool(not error and stable and phases and phases["cadence"]["measurable"])
    phase_ok = bool(measurable and phases["phases"])
    matches = sum(row["kind"] == "match" for row in (movies or {}).get("rows", []))
    samples = (cpu or {}).get("valid_samples", 0)
    movie_ok = phase_ok and matches >= 2
    cpu_ok = bool(movie_ok and cpu and cpu["status"] == "observed" and samples >= 2)
    summary = dict(
        kernel_build=31, kernel_sha256=r.IMAGE_SHA, manifest_sha256=r.MANIFEST31,
        compile_sha256=r.COMPILE31, launcher_sha256=r.ELF31, policy_sha256=compiled["policy_sha256"],
        recovery_sha256=image_sha, recovery_build_sha256=build_sha, error=error,
        volume_sha256={v.name: v.sha for v in volumes}, staged=staged, measurable=measurable,
        phase_source="br_opaque_frame", phase_measurable=phase_ok,
        phase_status=phases["status"] if phases else "no-phase-record",
        movie_status=movies["status"] if movies else "no-movie-record",
        known_movie_samples=matches, movie_measurable=movie_ok,
        cpu_status=cpu["status"] if cpu else "no-cpu-record", valid_cpu_samples=samples, cpu_measurable=cpu_ok)
    with (out / "run.json").open("x", encoding="utf-8") as stream:
        json.dump(summary, stream, indent=2)
        stream.write("\n")
    return 0 if cpu_ok else 1


def _validated31(run):
    run = Path(run).absolute()
    out = run / "capture"
    r.need(run != ROOT and run.is_relative_to(ROOT) and run.resolve(strict=True) == run and
           run.is_dir() and not out.exists() and not out.is_symlink(), "Choose a fresh capture under BloodRose")
    source = run / "preflight.json"
    preflight, preflight_sha = _read_json(source, 4096)
    canonical, _ = r.assets.read_host_preflight(source)
    r.need(preflight_sha != r.PINS[r.PREFLIGHT.relative_to(ROOT).as_posix()], "Rehearsal preflight rejected")
    compiled, volumes = profile31()
    package = run / "package"
    summary, _ = _read_json(package / "pack-summary.json")
    build, build_sha = _read_json(package / "build.json")
    _check_summary(summary, build, build_sha, compiled)
    raw = r.read(package / "recovery.img", build["candidate_sha256"], r.pack.PARTITION_SIZE)
    _check_image(raw, build, compiled, preflight, canonical)
    return run, preflight_sha, compiled, volumes, summary


def validate31(run: Path) -> dict:
    """Read-only offline check of a retained run. Return its exact verified pack-summary.

    The installer's fresh observation and the transport's live stream hashing
    are separate requirements. This check does not open a port or create files.
    """
    return _validated31(run)[-1]


def collect31(run: Path) -> int:
    """Receive only a validated gpu-31q run. Return code denotes telemetry, not Android UI success."""
    run, preflight_sha, compiled, volumes, summary = _validated31(run)
    source = run / "preflight.json"

    def stage(observe):
        r.read(source, preflight_sha, 4096)
        with r.paths():
            if sys.platform == "win32":
                sys.path.insert(0, str(ROOT / "python-deps"))
            transport.capture_staged(source, volumes, after_staged=observe)

    return _record(run / "capture", compiled, volumes, summary["build_sha256"], summary["candidate_sha256"], stage)
