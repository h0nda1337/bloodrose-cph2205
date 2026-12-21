"""Offline C unit tests (mocked syscalls) and an unexecuted throwaway ARM64 link test."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
BASE = ROOT / "bootanimation-cpu-pipeline-01/packed-launcher-01"
VM = ROOT / "recovery-volume-bundle-01/handoff/ram14/framework-advance-01/candidate-38-ram-netd"
PROFILE = "e79f1183ce51778903ed94fc67c4cd6c765014a57502f2841148d935f65d26ed"
GUEST = "fc9c4ac957acfa3fbff399b21289f9bcbdda8be9d284d0d73e88c8c6e05a8686"
MAIN = "handoff/ram14/physical_main.h"


def require(cond, reason):
    if not cond:
        raise ValueError(reason)


def pinned(path, sha):
    data = path.read_bytes()
    require(hashlib.sha256(data).hexdigest() == sha, f"Unexpected digest {path.name}")
    return data


def integrate_main(data):
    """Operate only on the caller's byte string. Require upstream checks to be retained."""
    old = b"    if (runtime_rootfs_capacity())\n"
    new = b"    if (br_rootfs_budget() || runtime_rootfs_capacity())\n"
    guards = (b"runtime_platform_identity()", b"physical_boot_init_alias()", b"load_host_preflight()",
              b"bootstrap_verify_disk_inventory()", b"dup2(kmsg, STDERR_FILENO)", old,
              b"stage_runtime_batch(&batch)")
    positions = [data.index(token) for token in guards]
    require(positions == sorted(positions) and data.count(old) == 1 and b"rootfs_budget.h" not in data,
            "Unexpected launcher ordering")
    return b'#include "rootfs_budget.h"\n' + data.replace(old, new)


def run():
    base = json.loads(pinned(BASE/"compile.json", PROFILE))
    vm = json.loads(pinned(VM/"prepared.json", GUEST))
    require(vm["full_product"] and vm["bundle_bytes"] == 3192381440, "Unexpected full-product candidate")
    files = {k: pinned(BASE/"source"/k, sha) for k,sha in base["pinned_source_sha256"].items()}
    require(vm["receiver_sha256"] == base["pinned_source_sha256"]["ram_volumes.h"], "Receiver mismatch")
    pins = pinned(VM/"source/volume_pins.h", "7d16d67f60a65419c6481a23e63bbcca70f88168c3ce6a37d8f32cac2f3cdc14")
    source = files["ram_volumes.h"].decode("ascii")
    phys = files["handoff/ram14/physical_ram14.c"].decode()
    def function(text, name):
        start = text.index("static int " + name + "(")
        return text[start:text.index("\n}", start) + 2] + "\n"
    types = source[source.index("struct volume_pin {"):source.index("#define VOLUME_PATH_MAX")]
    checks = (function(source, "volume_failure") + function(source, "volume_memory_ok") +
              function(phys, "runtime_rootfs_capacity"))
    flags = ["-std=c11", "-O2", "-Wall", "-Wextra", "-Werror", "-DBR_RAM14_ROOTFS_BACKING"]
    with TemporaryDirectory(dir=HERE) as temp:
        stage = Path(temp)
        env = dict(os.environ, TMPDIR=str(stage))
        def cmd(*args):
            return subprocess.check_output(args, cwd=stage, env=env, text=True).strip()
        files["volume_pins.h"] = pins
        files[MAIN] = integrate_main(files[MAIN])
        files["handoff/ram14/rootfs_budget.h"] = (HERE/"rootfs_budget.h").read_bytes()
        for name, data in files.items():
            path = stage / name
            require(path.resolve().is_relative_to(stage), "Source escapes staging area")
            path.parent.mkdir(exist_ok=True, parents=True)
            path.write_bytes(data)
        (stage/"fixture_types.h").write_text(types)
        (stage/"fixture_checks.h").write_text(checks)
        cmd("gcc", *flags, "-fsanitize=undefined", "-fno-sanitize-recover=all", "-I.", HERE/"test_budget.c",
            "-o", "host-test")
        names = cmd("nm", "-u", "host-test")
        require(not any(" " + symbol + "@" in names for symbol in
                        ("syscall", "mount", "fopen", "open", "statfs", "statvfs", "stat", "close", "write")),
                "Real syscall accidentally linked by test")
        count = int(cmd("./host-test"))
        require(count >= 32, "Too few tests")
        # Regression only: packing this mixed VM / physical fixture would be wrong.
        # The original #22 layout rejects product and remains unchanged on purpose.
        zig = ROOT / "tools/zig/zig-x86_64-windows-0.17.1/zig.exe"
        def winpath(path):
            return cmd("wslpath", "-w", str(path))
        for name, path in {"TEMP": stage, "TMP": stage, "TMPDIR": stage,
                           "ZIG_GLOBAL_CACHE_DIR": stage/"zig-global",
                           "ZIG_LOCAL_CACHE_DIR": stage/"zig-local"}.items():
            env[name] = winpath(path)
            env["WSLENV"] = (env.get("WSLENV","") + ":" + name + "/w").strip(":")
        cmd(zig, "cc", "-target", "aarch64-linux-musl", "-mcpu=generic",
            *flags, "-static", "-Wno-unused-function", "-DBR_PHYSICAL_DISPLAY_REPORT",
            "-I.", "handoff/ram14/physical_ram14.c", "handoff/transition/transition.c", "-o", "probe")
        desc = cmd("readelf", "-Whl", "probe")
        binary = (stage/"probe").read_bytes()
        require("AArch64" in desc and "INTERP" not in desc and "DYNAMIC" not in desc
                and len(binary) <= 4 * 1024**2 and b"rootfs_requested=" in binary
                and b"rootfs_backing_required=" in binary and b"/proc/self/mounts" in binary,
                "ARM64 test failed")
        return {"tested_header_sha256":hashlib.sha256((HERE/"rootfs_budget.h").read_bytes()).hexdigest(),
                "physical_base":PROFILE, "vm_reference":GUEST, "host_ubsan_mocked_cases":count,
                "arm64_compile_only":"Zig " + cmd(zig,"version") + " aarch64-linux-musl",
                "arm64_static_test_bytes":len(binary), "arm64_executed":False,
                "actual_reconfigure_attempted":False, "recovery_image_built":False,
                "test_only": "The original physical layout still rejects product. The throwaway link fixture is deleted."}


if __name__ == "__main__":
    print(json.dumps(run(), indent=2))
