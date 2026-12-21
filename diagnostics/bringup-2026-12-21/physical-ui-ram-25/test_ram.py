"""Offline validation. Compile only one ARM64 object from a scratch copy. Never execute it."""
import json
import os
from pathlib import Path
import struct
import subprocess
import tempfile
from unittest.mock import patch
import physical_ram as p

COMPILER = "8d6f248cdb0fc2ecd5e17c5282ef3f8a4b614beac12e6d27d12462cde59fe56b"
BASELINE = "8659720d140a92960909bc7e3d0a01f2edced28293009026901093a3852da88b"


def rejects(run):
    try:
        run()
    except ValueError:
        return
    raise AssertionError("Unexpected successful transform")


def isolated_object(src, receipt):
    compiler = p.ROOT / "tools/zig/zig-x86_64-windows-0.17.1/zig.exe"
    p.checked(compiler, COMPILER)
    old = json.loads(p.checked(p.ROOT / "physical-callback-compat17-01/compile-01/compile.json", BASELINE))
    # Zig otherwise records the random scratch directory in DWARF in this unlinked object.
    flags = [*old["flags"], *receipt["ui_flags"], "-g0"]
    p.require("aarch64-linux-musl" in flags and "-Werror" in flags, "Wrong compiler profile")
    with tempfile.TemporaryDirectory(dir=p.HERE) as folder:
        work = Path(folder)
        env = os.environ | {"TMP": folder, "TEMP": folder, "TMPDIR": folder,
                            "ZIG_GLOBAL_CACHE_DIR": str(work / "global"), "ZIG_LOCAL_CACHE_DIR": str(work / "local")}
        for name, raw in src.items():
            target = work / name
            p.require(target.resolve().is_relative_to(work), "Outside test source")
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(raw)
        subprocess.run([str(compiler), *flags, "-I", ".", "-c", p.PHYSICAL, "-o", "test.o"],
                       cwd=work, env=env, check=True)
        obj = (work / "test.o").read_bytes()
    p.require(obj[:6] == b"\x7fELF\x02\x01" and struct.unpack_from("<HH", obj, 16) == (1, 183),
              "Expected an unlinked AArch64 object")
    return obj, flags


def verify():
    receipt = json.loads(p.checked(p.BASE / "compile.json", p.COMPILE))
    src = {k: p.checked(p.BASE / "source" / k, pin) for k, pin in receipt["pinned_source_sha256"].items()}
    raw = src[p.PHYSICAL]
    changed = p.transform(raw)
    frag = p.fragment()
    p.require(changed == p.transform(raw), "Nondeterministic source")
    restored = p.once(changed, frag, b"")
    restored = p.once(restored, b"        bootstrap_enforcing(0) || br25_prepare(context->batch))\n", p.PRE)
    restored = p.once(restored, b"    if (br25_labels()) return 113;\n", b"")
    p.require(restored == raw, "Other C changed")
    rejects(lambda: p.transform(raw + b"\n"))
    rejects(lambda: p.transform(changed))
    for key in ("SEED_PIN", "SEGMENT", "COMPILE", "AREAS", "TEST_DIGEST"):
        with patch.object(p, key, "0" * 64):
            rejects(lambda: p.transform(raw))
    for token in (b"runtime_guest_identity", b"brd.rd_size=", b"bloodrose_virt", b'"/dev/block',
                  b"/dev/ram", b"MS_REMOUNT", b"LOOP_CONFIGURE", b"BLKDISCARD", b"/data/"):
        p.require(token not in frag, "Out-of-scope token " + repr(token))
    for token in (b"runtime_platform_identity()", b"bootstrap_verify_disk_inventory()", b"br25_memory()",
                  b"BR_MISC_SHA256", b"BR_USER_SHA256", b"bootstrap_enforcing(0)", b"bootstrap_enforcing(1)",
                  b"O_RDWR | O_EXCL | O_CLOEXEC | O_NOFOLLOW", b"BLKGETSIZE64", b"br_area_check(fds[i], NULL)",
                  b"FS_IOC_ENABLE_VERITY", b"FS_IOC_MEASURE_VERITY", b"br_area_check(fds[i], a->expected)"):
        p.require(token in frag, "Missing RAM control " + repr(token))
    p.require(frag.count(b"pwrite(") == 1 and frag.count(b"mknod(") == 1 and
              frag.index(b"br_area_check(fds[i], NULL)") < frag.index(b"pwrite(") <
              frag.index(b"br_area_check(fds[i], a->expected)") < frag.index(b"mount(br25_nodes[i]"),
              "Invalid raw device order")
    src[p.PHYSICAL] = changed
    obj, flags = isolated_object(src, receipt)
    seed = json.loads(p.checked(p.SEEDS / "verification.json", p.SEED_PIN))
    markers = [b"/br-volatile/misc", b"/br-volatile/user", b"/sys/dev/block/1:0", b"/sys/dev/block/1:1",
               b"physical-target-rejected", b"physical-ext4-ram-labeled", b"physical-ext4-ram-measured",
               b"physical-ext4-ram-rejected", b"BRDISPLAY/2 BEGIN kernel=22", b"bloodrose_recovery_cadence",
               *(r["image_sha256"].encode() for r in seed["seeds"].values())]
    p.require(all(x in obj for x in markers), "Lost physical or volume marker")
    return dict(scope="C-only RAM adaptation, original user0 launcher headers including #22 guard",
                original_sha256=p.ORIGINAL, compile_parent_sha256=p.COMPILE, areas_sha256=p.AREAS,
                generator_sha256=p.digest((p.HERE / "physical_ram.py").read_bytes()),
                test_sha256=p.digest(Path(__file__).read_bytes()), seed_receipt_sha256=p.SEED_PIN,
                vm_receipts_sha256=[pin for _, _, pin in p.VM], common_vm_segment_sha256=p.SEGMENT,
                probe_digest=p.TEST_DIGEST, ramdisk_bytes=[33554432, 33554432], minimum_memavailable_kib=1179648,
                mounts=["/br-volatile/misc", "/br-volatile/user"], transformed_sha256=p.digest(changed),
                transformed_bytes=len(changed), fragment_sha256=p.digest(frag), rejected_mutations=7,
                compiler_sha256=COMPILER, flags=flags, arm64_object_sha256=p.digest(obj),
                arm64_object_bytes=len(obj), changes_rc=False, changes_kernel_selector=False,
                linked=False, executed=False, device_access=False, recovery_packaged=False)


if __name__ == "__main__":
    proof = verify()
    path = p.HERE / "verification.json"
    if path.exists():
        p.require(json.loads(path.read_bytes()) == proof, "Verification receipt changed")
    else:
        with path.open("xb") as fp:
            fp.write((json.dumps(proof, indent=2) + "\n").encode())
    print("C", proof["transformed_sha256"], "object", proof["arm64_object_sha256"],
          "receipt", p.digest(path.read_bytes()))
