"""Single-profile CPH2205 receiver. No packaging, flashing or device control."""
from hashlib import sha256
import gzip
import json
from pathlib import Path
import sys

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
HELPERS = {
    "physical-ui-pack-25/rehearse25.py": "5764a21f7d3c2b55e720acf74ad2772deb2c3e51030b68531991e9e4926eb3ce",
    "kernel14-physical-launcher-01/transport.py": "1e43ad6f0fc443311d4729d2e11ffc9435ea50b74cce39d9b8e5229fffbf05a7",
    "recovery-volume-bundle-01/transport.py": "7dcfaf054a9a5754bac2012dbdafa1d48e07d94458c163708d5a655721dd37a8",
    "recovery-volume-bundle-01/volumes.py": "119d502ed33b49655ba43b9f42e3ed4095b30d90470166f7c2bde35220081f8d",
    "probe-source/receive_diagnostic.py": "03716338bde03dfb8c40aaac5c244176440db9b88e4219f721b3ecf4a6a327ea",
    "drm-cadence-01/capture.py": "8f03f45782cef70d90a4e863ee8274be406bd28fdebc2aec9a32c2b68af49093",
    "drm-cadence-01/receive.py": "9101dfcf039036411fc3012a2a87c29c6a8aef84cea8fc99ebcaca2ff185ccfc",
    "drm-phase-cost-01/phase_receive.py": "cf3d9942ae8323adbe8247472bc0bd810a64b3740149fab54690ee59de63774b",
    "drm-phase-cost-01/measure.py": "f9eec0ee50a06ecbe0dfece9aaf3bc62b961c74e455a09fa45643ed055f06d61",
    "drm-opaque-copy-01/opaque_receive.py": "b3ab655e34e021e4adb374ed84e8c55b2e4ae18c7ddd878ea542c67999ede38f",
    "drm-movie-observer-01/movie_receive.py": "8f99dae6eaf934a7ffe09ffaa511a9e50ded0afaee85aab79aa3e27356b5240d",
    "bootanimation-early-media-01/frame_times.py": "d56325b3ff2ff0d03a620bd428074891216e8ded9c87ee0db8e6757e20aaec2b",
    "drm-cpu-observer-01/cpu_receive.py": "5e32312ab02b6c4a7df397076e733ffddbe63b1064fb2ee6acfe7b2417e90fad",
}
BUNDLE_SHA = "d46cdb0901b8cd18a3f1f7c75737b6b3d63000fea5a12a3662f88c6eb1de5806"
BUNDLE_BYTES = 3195592704


def _check_helpers():
    for name, digest in HELPERS.items():
        file = ROOT / name
        if file.resolve(strict=True) != file or sha256(file.read_bytes()).hexdigest() != digest:
            raise ValueError("Unexpected receiver helper " + name)


_check_helpers()
_original_path = sys.path[:]
try:
    sys.path[:0] = [str(ROOT / s) for s in ("physical-ui-pack-25", "kernel14-physical-launcher-01",
                                            "drm-cadence-01", "drm-cpu-observer-01")]
    import rehearse25 as r
    import transport
    import capture
    import cpu_receive
finally:
    sys.path[:] = _original_path

for _file in HELPERS:
    if _file == "recovery-volume-bundle-01/transport.py":
        _module = transport.base
    elif _file == "probe-source/receive_diagnostic.py":
        # Loaded lazily by the transport. Never enumerate ports while validating.
        if "receive_diagnostic" not in sys.modules:
            continue
        _module = sys.modules["receive_diagnostic"]
    else:
        _module = sys.modules[Path(_file).stem]
    r.need(Path(_module.__file__).resolve() == ROOT / _file, "Unexpected module for " + _file)


def profile25():
    _check_helpers()
    r.check_inputs()
    r.kernel()
    # launcher() checks source, binary and the signed-off manifest via ui_volumes.load_pins.
    folder, compiled, volumes = r.launcher(25, r.COMPILE25, r.MANIFEST25)
    r.need(folder == r.LAUNCHER and compiled["display_report"] == dict(
        kernel_build=25, protocol="BRDISPLAY/2", cadence_protocol="BRCAD/1",
        phase_protocol="BRBLIT/1", phase_source="br_opaque_frame",
        movie_protocol="BRMOVIE/1", cpu_protocol="BRCPU/1"), "Unexpected display protocol")
    r.need(len(volumes) == 5 and tuple(v.name for v in volumes) == r.volumes.ROLES and
           sum(v.size for v in volumes) == BUNDLE_BYTES and
           r.volumes.bundle_digest(volumes) == BUNDLE_SHA, "Wrong five-volume UI bundle")
    return compiled, volumes


def _read_json(path, limit=1024**2):
    r.need(path.is_relative_to(ROOT) and path.resolve(strict=True) == path and path.is_file() and
           path.stat().st_size <= limit, "Unexpected evidence input " + path.name)
    with path.open("rb") as stream:
        raw = stream.read(limit + 1)
    r.need(len(raw) <= limit, "Oversize evidence input")
    value = json.loads(raw, object_pairs_hook=r.pack.unique_keys)
    r.need(isinstance(value, dict), "Expected an evidence object")
    return value, sha256(raw).hexdigest()


def _check_summary(summary, build, build_sha, compiled):
    r.need(summary == dict(
        arm="ui-25", candidate_sha256=build["candidate_sha256"], kernel_sha256=r.IMAGE_SHA,
        policy_sha256=compiled["policy_sha256"], build_sha256=build_sha,
        compile_receipt_sha256=r.COMPILE25, volume_manifest_sha256=r.MANIFEST25,
        manifest=(r.LAUNCHER/"manifest.json").relative_to(ROOT).as_posix()),
        "Pack receipt does not match the #25 launcher")
    r.need(build.get("retained_image") is True and not build.get("fixture_only") and
           build["kernel_build"] == 25 and build["kernel_sha256"] == r.IMAGE_SHA and
           build["init_sha256"] == r.ELF25 and build["trial"] == r.PROFILE.trial and
           build["candidate_size_bytes"] == r.pack.PARTITION_SIZE and
           build["stock_avb_properties_verified"] and build["ramdisk_round_trip"] and
           build["dt_preserved"] and build["protected_header_matches_requested"] and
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
    r.need(all(parts[k] == parent.components[k] for k in ("dtb", "recovery_dtbo", "second")) and
           pack.properties(raw) == pack.properties(r.read(pack.STOCK, pack.STOCK_SHA, pack.PARTITION_SIZE)) and
           gzip.decompress(parts["kernel"]) == r.read(r.PROFILE.image, r.IMAGE_SHA, r.PROFILE.size),
           "Unexpected AVB properties, inherited sections or kernel")
    with r.paths():
        r.verify_ram14_preflight(raw, preflight)
        r.helper_pair(25)[1](raw, build)
    entries = pack.parse_newc(pack.inflate_ramdisk(parts["ramdisk"]))
    data = {"fixtures/policy.bin": r.read(r.POLICY, compiled["policy_sha256"]),
            "fixtures/self.pin": f"{compiled['elf_bytes']} {r.ELF25}\n".encode(),
            "host-preflight.txt": canonical}
    assets = {name: (0o400, payload) for name, payload in data.items()}
    expected_assets = {k: dict(mode="0400", sha256=pack.sha(v), bytes=len(v)) for k,v in data.items()}
    launcher = r.read(r.LAUNCHER / compiled["binary"], r.ELF25)
    r.need(entries == pack.archive_entries(launcher, ["fixtures", "tmp"], assets) and
           [e.name for e in entries] == build["initramfs_entries"] and
           build["asset_files"] == expected_assets, "Unexpected initramfs or launcher assets")


def _decode25(lines):
    # #25 preserves the #22 driver and trailer layout. Bind the phase receipt
    # to the same kernel as the mandatory #25 display handshake.
    return cpu_receive.decode_cpu_phases(lines) | {"kernel_build": 25}


_receive_cpu25 = r.isolated(cpu_receive.receive_with_cpu, decode_cpu_phases=_decode25)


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
            stable = capture.panel(tty, display, 25)
        with (out / "cadence.jsonl").open("x", encoding="utf-8") as evidence:
            phases, movies, cpu = _receive_cpu25(tty, evidence, out, decode_record=_decode25)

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
        kernel_build=25, kernel_sha256=r.IMAGE_SHA, manifest_sha256=r.MANIFEST25,
        compile_sha256=r.COMPILE25, launcher_sha256=r.ELF25, policy_sha256=compiled["policy_sha256"],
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


def _validated25(run):
    run = Path(run).absolute()
    out = run / "capture"
    r.need(run != ROOT and run.is_relative_to(ROOT) and run.resolve(strict=True) == run and
           run.is_dir() and not out.exists() and not out.is_symlink(), "Choose a fresh capture under BloodRose")
    source = run / "preflight.json"
    preflight, preflight_sha = _read_json(source, 4096)
    canonical, _ = r.assets.read_host_preflight(source)
    r.need(preflight_sha != r.PINS[r.PREFLIGHT.relative_to(ROOT).as_posix()], "Rehearsal preflight rejected")
    compiled, volumes = profile25()
    package = run / "package"
    summary, _ = _read_json(package / "pack-summary.json")
    build, build_sha = _read_json(package / "build.json")
    _check_summary(summary, build, build_sha, compiled)
    raw = r.read(package / "recovery.img", build["candidate_sha256"], r.pack.PARTITION_SIZE)
    _check_image(raw, build, compiled, preflight, canonical)
    return run, preflight_sha, compiled, volumes, summary


def validate25(run: Path) -> dict:
    """Read-only offline check of a retained run. Return its exact verified pack-summary.

    The installer's fresh observation and the transport's live stream hashing
    are separate requirements. This check does not open a port or create files.
    """
    return _validated25(run)[-1]


def collect25(run: Path) -> int:
    """Receive only a validated ui-25 run. Return code denotes telemetry, not Android UI success."""
    run, preflight_sha, compiled, volumes, summary = _validated25(run)
    source = run / "preflight.json"

    def stage(observe):
        r.read(source, preflight_sha, 4096)
        with r.paths():
            if sys.platform == "win32":
                sys.path.insert(0, str(ROOT / "python-deps"))
            transport.capture_staged(source, volumes, after_staged=observe)

    return _record(run / "capture", compiled, volumes, summary["build_sha256"], summary["candidate_sha256"], stage)
