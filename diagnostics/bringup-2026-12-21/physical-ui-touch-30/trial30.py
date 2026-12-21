"""Single-device, single-run physical preview of the Motorola welcome activity.

No USB commands on import. The only install path accepts an observed boot of the
selected ColorOS phone in this process and never reuses an earlier package.
"""
import argparse
from datetime import datetime, timezone
import gzip
from hashlib import sha256
import json
from pathlib import Path
import re
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import monotonic, sleep
from types import SimpleNamespace

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
import profile30 as kit
from profile30 import pack, review, need
from trial25 import locked, runner, target, installer, SERIAL, recent, save
RECEIVE=HERE


def verify_image(raw, build, compiled, reference, observation):
    need(build["retained_image"] and not build["physical_execution_verified"] and not build["oem_signature"]
         and build["kernel_build"] == 30 and build["trial"] == kit.PROFILE.trial
         and build["kernel_sha256"] == kit.IMAGE_SHA == reference["kernel_sha256"]
         and build["candidate_sha256"] == pack.sha(raw) != reference["historical_fixture_sha256"]
         and len(raw) == build["candidate_size_bytes"] == pack.PARTITION_SIZE
         and build["inherited_sections"] == reference["inherited_sections"]
         and build["stock_avb_properties_verified"] and build["ramdisk_round_trip"]
         and kit.dt_receipt(build) and build["protected_header_matches_requested"], "Invalid live build")
    parent = pack.AndroidV2(kit.read(pack.PARENT, pack.PARENT_SHA, pack.PARTITION_SIZE))
    expected, delta = pack.append_cmdline_tokens(parent.header, [*kit.BASE_TOKENS, kit.BRD])
    parsed = pack.AndroidV2(raw)
    need(parsed.page == parent.page == 2048 and build["cmdline_delta"] == reference["cmdline_delta"] == delta
         and pack.protected_rebuild_header(parsed.header) == pack.protected_rebuild_header(expected)
         and not any(parsed.header[pack.EXTRA_CMDLINE])
         and parsed.header[pack.PRIMARY_CMDLINE] == expected[pack.PRIMARY_CMDLINE], "Unexpected header")
    parts = parsed.components
    need(all(parts[k] == parent.components[k] for k in ("second", "dtb")) and
         parts["recovery_dtbo"] == kit.table(parent.components["recovery_dtbo"])
         and pack.properties(raw) == pack.properties(kit.read(pack.STOCK, pack.STOCK_SHA, pack.PARTITION_SIZE))
         and gzip.decompress(parts["kernel"]) == kit.read(kit.PROFILE.image, kit.IMAGE_SHA, kit.PROFILE.size),
         "Unexpected kernel, AVB properties or inherited sections")
    with kit.paths():
        kit.verify_ram14_preflight(raw, observation)
        kit.helper_pair(30)[1](raw, build)
    entries = pack.parse_newc(pack.inflate_ramdisk(parts["ramdisk"]))
    files = {e.name: e.data for e in entries}
    expected_files = ("dev proc sys fixtures tmp dev/console dev/null dev/kmsg init fixtures/policy.bin "
                      "fixtures/self.pin host-preflight.txt").split()
    need(len(files) == len(entries) and list(files) == build["initramfs_entries"] == expected_files
         and pack.sha(files["init"]) == compiled["elf_sha256"] == build["init_sha256"] == kit.ELF30
         and pack.sha(files["fixtures/policy.bin"]) == compiled["policy_sha256"] == reference["policy_sha256"] == kit.POLICY30_SHA
         and files["fixtures/self.pin"] == f"{compiled['elf_bytes']} {kit.ELF30}\n".encode(),
         "Wrong ramdisk fixtures")


def package(run, reviewed):
    folder, compiled, reference = reviewed
    observed = run / "preflight.json"
    initial = recent(observed)
    dest = run / "package"
    need(not dest.exists() and observed.resolve(strict=True) == observed, "Not a clean run")
    with TemporaryDirectory(prefix=".pack-", dir=run) as scratch:
        work = Path(scratch)
        stage = work / "package"
        stage.mkdir()
        meta, options = kit.assets.assemble(SimpleNamespace(compile=folder, compile_sha256=kit.COMPILE30,
            policy=kit.POLICY, host_preflight=observed, tmpfs_rootfs=True), work / "inputs")
        need(options.kernel_build == 30 and options.verify_only and options.tmpfs_rootfs
             and options.android_init_rc and meta["policy_sha256"] == compiled["policy_sha256"],
             "Unexpected physical profile")
        options.verify_only = False
        build = kit.helper_pair(30)[0](options, stage)
        raw = kit.read(stage / "recovery.img", build["candidate_sha256"], pack.PARTITION_SIZE)
        verify_image(raw, build, compiled, reference, initial)
        summary = dict(arm="ui-30", candidate_sha256=pack.sha(raw), kernel_sha256=kit.IMAGE_SHA,
                       policy_sha256=compiled["policy_sha256"], build_sha256=save(stage / "build.json", build),
                       compile_receipt_sha256=kit.COMPILE30, volume_manifest_sha256=kit.MANIFEST30,
                       manifest=(folder / "manifest.json").relative_to(ROOT).as_posix())
        save(stage / "pack-summary.json", summary)
        need(recent(observed) == initial, "Preflight changed")
        stage.rename(dest)
    return summary

def rows(response, adb=False):
    result = [s.split() for s in response.splitlines() if s.strip()]
    if adb:
        need(result[:1] == [["List", "of", "devices", "attached"]], "Invalid ADB list")
        result = result[1:]
    need(len(result) <= 1 and all(len(row) >= 2 and row[0] == SERIAL for row in result),
         "Unrecognized or ambiguous USB device")
    return result[0][1] if result else None


def adb_state():
    reply = subprocess.check_output([str(target.ADB), "devices", "-l"], text=True, timeout=12)
    return rows(reply, adb=True)


def only_coloros():
    need(adb_state() == "device" and rows(installer.query("devices", "-l")) is None,
         "Expected only the authorized CPH2205 in ColorOS")


def only_bootloader():
    reply = installer.query("devices", "-l")
    need(rows(reply) == "fastboot" and adb_state() is None, "Expected only the selected fastboot device")
    return reply


def bootloader_identity():
    only_bootloader()
    need([installer.getvar(k) for k in ("product","unlocked","is-userspace")] == ["k79v1_64","yes","no"],
         "Unexpected bootloader identity")


def wait_bootloader():
    start = monotonic()
    warned = False
    while monotonic()-start < 85:
        status = rows(installer.query("devices", "-l"))
        if status is not None:
            bootloader_identity()
            return
        if monotonic()-start > 26 and not warned:
            print("WAITING_FASTBOOT no write", flush=True)
            warned = True
        sleep(1)
    raise TimeoutError("No fastboot device, no image written")


def apply_once(run, summary):
    pkg = run / "package"
    baseline = run / "preflight.json"
    recent(baseline)
    parsed = json.loads(kit.read(pkg / "build.json", summary["build_sha256"]))
    need(summary["arm"] == "ui-30" and parsed["candidate_sha256"] == summary["candidate_sha256"]
         and parsed["kernel_sha256"] == kit.IMAGE_SHA and parsed["kernel_build"] == 30,
         "Package identity changed")
    def guarded_query(*args):
        need(args == ("devices", "-l"), "Unexpected bootloader command")
        return only_bootloader()
    # Limit the final write at the process boundary as well, after all getvars.
    def guarded_flash(args, **kw):
        need(args == [installer.FASTBOOT, "-s", SERIAL, "flash", "recovery", str(pkg / "recovery.img")],
             "Unexpected flash command")
        only_bootloader()
        recent(baseline)
        kit.read(pkg / "recovery.img", summary["candidate_sha256"], pack.PARTITION_SIZE)
        return subprocess.run(args, **kw)
    fast = SimpleNamespace(run=guarded_flash, PIPE=subprocess.PIPE, STDOUT=subprocess.STDOUT)
    install = kit.isolated(installer.main, RAM_KERNELS={**installer.RAM_KERNELS,30:kit.PROFILE},
                           verify_takeover_image=kit.helper_pair(30)[1], query=guarded_query, subprocess=fast)
    previous = sys.argv
    with kit.paths():
        try:
            sys.argv = ["install_recovery_trial.py", "--package", str(pkg.relative_to(ROOT)),
                        "--preflight", str(baseline.relative_to(ROOT)), "--expected-sha256", summary["candidate_sha256"]]
            install()
        finally:
            sys.argv = previous
    pre = json.loads((pkg / "fastboot-preinstall.json").read_bytes())
    need(pre["write_target"] == "recovery" and pre["image_sha256"] == summary["candidate_sha256"]
         and re.search(r"Writing 'recovery'\s+OKAY", (pkg / "flash.log").read_text()), "Flash not confirmed")


def confirm_return(run, seconds=740):
    deadline = monotonic()+seconds
    while monotonic() < deadline:
        try:
            if adb_state() == "device" and target.read("shell","getprop","sys.boot_completed") == "1":
                only_coloros()
                with TemporaryDirectory(dir=run) as folder:
                    check = runner.preflight(Path(folder))
                check.update(properties={"ro.product.model": "CPH2205","ro.bootmode":"normal",
                                         "sys.boot_completed":"1","ro.build.version.ota":target.OTA},
                             kernel="4.19.191+")
                log = run / "package/flash.log"
                if log.is_file():
                    check.update(recovery_install_log_sha256=pack.sha(log.read_bytes()))
                save(run / "post-coloros.json", check)
                print("COLOROS_CONFIRMED", check["model"], "F.72", check["battery_percent"], flush=True)
                return
        except (subprocess.TimeoutExpired, subprocess.CalledProcessError):
            pass
        sleep(5)
    raise TimeoutError("Normal ColorOS boot not yet verified")


def dependencies():
    locked(HERE / "touch_report.py","82d45f81449f6185ac3c213c8d4a3d6a137a2654ccc1032f8bb388fdbcd5e8f9")
    locked(HERE / "package30.py", "cc2e888fd6be94af109c573009db1faa06b0ab119416aa8eb29595507b43a0e8")
    locked(RECEIVE / "receive30.py", "563d1dde623219537c9763a80af2cd0bc3391d96131a33ad0bb0a8997142ddc4")
    locked(HERE / "input_flags.py","642f53df9de7320b072cf24843d0352839cb87da8d901e07f523b4f327e5cb43")
    locked(HERE / "dispatch_report.py","e124a07789956220b9b989711c62b05ac7dfbe62da8c3cb5165a09d48d54c59c")
    locked(target.ADB, "bae5ce98846b19caa74a34900850caa8b21d01976932b2ad83baeb5de5651aee")
    locked(Path(installer.FASTBOOT), "f8335c9f07a945aa5226418906f0be42c6349def16643343549174e55ac7c789")
    with kit.paths():
        sys.path[:0] = [str(RECEIVE), str(ROOT / "python-deps")]
        import receive30
        import serial
        from serial.tools import list_ports
        need(Path(serial.__file__).resolve().is_relative_to(ROOT / "python-deps") and callable(list_ports.comports),
             "Expected the local USB reader")
        receive30.profile30()
    return receive30


def run_trial():
    receiver = dependencies()
    reviewed = review()
    only_coloros()
    run = ROOT / ("physical-kernel30-ui-" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ"))
    run.mkdir()
    print("RUN", run.name, flush=True)
    print("PRECHECK", runner.preflight(run), flush=True)
    summary = package(run, reviewed)
    need(receiver.validate30(run) == summary, "Receiver failed independent package verification")
    print("REVIEWED", summary["candidate_sha256"], flush=True)
    only_coloros()
    recent(run / "preflight.json")
    print("Rebooting selected CPH2205 to bootloader", flush=True)
    target.read("reboot", "bootloader")
    wait_bootloader()
    print("BOOTLOADER_CONFIRMED", flush=True)
    try:
        apply_once(run, summary)
    except (ValueError, SystemExit, OSError, subprocess.SubprocessError):
        # If validation failed before any possible write, allow a normal return
        # only for the exact bootloader we entered. Never retry the installation.
        if not (run / "package/fastboot-preinstall.json").exists():
            bootloader_identity()
            installer.query("-s", SERIAL, "reboot")
            confirm_return(run, 165)
        raise
    bootloader_identity()
    reboot = installer.query("-s", SERIAL, "reboot", "recovery")
    (run / "reboot-recovery.log").write_text(reboot)
    need(re.search(r"Rebooting into recovery\s+OKAY", reboot), "Recovery reboot not confirmed")
    print("RECOVERY_CONFIRMED waiting for five-volume stage", flush=True)
    try:
        result = receiver.collect30(run)
        print("TELEMETRY_EXIT", result, flush=True)
    finally:
        confirm_return(run)
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-confirmed-touch-preview", action="store_true")
    args = parser.parse_args()
    if args.run_confirmed_touch_preview:
        raise SystemExit(run_trial())
    dependencies()
    review()
    print("Offline verification complete, no USB commands.")


