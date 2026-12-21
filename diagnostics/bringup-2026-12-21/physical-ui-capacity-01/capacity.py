"""Read-only WSL evidence review. No VM, no serial, no physical device and no writes."""
from hashlib import sha256
import gzip
import json
from pathlib import Path
import re

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
OUT = Path("/opt/bloodrose/build/kernel22-display-cpu-01/out-copy")
BASE = ROOT / "bootanimation-cpu-pipeline-01/packed-launcher-01"
VM = "recovery-volume-bundle-01/handoff/ram14/framework-advance-01/candidate-38-ram-netd"
K22 = "kernel-build/kernel22-display-cpu-01"
K14 = "kernel-build/kernel14-recovery-ram-01"
MIB = 1024**2
PINS = "709346fc3d42b4d868a2db47eaa8c87ce93e093d4b9935a0d71de0ede146bcd2"


def check(ok, name):
    if not ok:
        raise ValueError(name)


def pinned(path, digest):
    data = path.read_bytes()
    check(sha256(data).hexdigest() == digest, str(path))
    return data


def verify_ikconfig(folder, image_sha, config_sha):
    image = pinned(ROOT / folder / "Image", image_sha)
    config = pinned(ROOT / folder / "candidate.config", config_sha)
    start = image.index(b"IKCFG_ST") + 8
    check(gzip.decompress(image[start:image.index(b"IKCFG_ED", start)]) == config, "Embedded config differs")
    for name in ("SHMEM", "ARM64_4K_PAGES", "TMPFS", "TMPFS_XATTR", "SECURITY_SELINUX"):
        check(("CONFIG_" + name + "=y").encode() in config.splitlines(), name)


def review():
    pins = json.loads(pinned(HERE/"inputs.json", PINS))
    local = {name: pinned(ROOT/name, sha) for name, sha in pins["local"].items()}
    ack = {name: pinned(OUT/"source"/name, sha).decode() for name, sha in pins["ack"].items()}
    def read(name):
        return json.loads(local[name])
    prior = read("kernel14-recovery-pack-01/qemu-rootfs-choice-20261210.json")
    check(prior["passed"] and prior["results"]["lk"]["available_bytes"] == 0 and
          prior["results"]["lk"]["superblock_magic"] == "0x858458f6" and
          prior["results"]["recovery_tmpfs"]["superblock_magic"] == "0x1021994" and
          prior["results"]["recovery_tmpfs"]["available_bytes"] > 0, "Bad previous control")
    kernel = read(K22+"/verification.json")
    image = kernel["files"]["Image"]["sha256"]
    check(kernel["kernel_build"] == 22 and kernel["config_symbol_delta"] == {}, "Wrong kernel")
    verify_ikconfig(K14, prior["kernel_sha256"], kernel["base_config_sha256"])
    verify_ikconfig(K22, image, kernel["base_config_sha256"])
    pinned(OUT/"arch/arm64/boot/Image", image)
    symbols = {line.split()[-1] for line in local[K22+"/System.map"].decode().splitlines()}
    kernel_symbols = {"__arm64_sys_fspick", "__arm64_sys_fsconfig", "rootfs_init_fs_context", "shmem_reconfigure",
              "shmem_statfs", "shmem_parse_one", "reconfigure_super"}
    check(kernel_symbols.issubset(symbols), "Missing linked symbols " + str(kernel_symbols - symbols))
    marks = {
        "init/do_mounts.c": ["return shmem_init_fs_context(fc);", 'strstr(root_fs_names, "tmpfs")'],
        "fs/namespace.c": ['vfs_kern_mount(&rootfs_fs_type, 0, "rootfs", NULL)'],
        "fs/fsopen.c": ["fs_context_for_reconfigure(target.dentry, 0, 0)", "ret = reconfigure_super(fc)"],
        "fs/fs_context.c": ["init_fs_context = fc->fs_type->init_fs_context;"],
        "fs/super.c": ["security_sb_remount(sb, fc->security)", "retval = fc->ops->reconfigure(fc);",
                       "sb->s_flags & ~fc->sb_flags_mask"],
        "mm/shmem.c": ["return totalram_pages() / 2;", "buf->f_type = TMPFS_MAGIC;", "buf->f_bavail =",
                       "case Opt_size:", "ctx->blocks = DIV_ROUND_UP(size, PAGE_SIZE);",
                       "Cannot retroactively limit size", "Cannot disable swap on remount",
                       "sbinfo->max_blocks  = ctx->blocks;", "= shmem_reconfigure,"],
    }
    refs = {}
    for name, needles in marks.items():
        refs[name] = {token:ack[name].count("\n", 0, ack[name].index(token))+1 for token in needles}
    for name, code in {"FSPICK_CLOEXEC":1,"FSPICK_SYMLINK_NOFOLLOW":2,"FSPICK_NO_AUTOMOUNT":4,
                       "FSCONFIG_SET_STRING":1,"FSCONFIG_CMD_RECONFIGURE":7}.items():
        n = re.search(r"\b" + name + r"\s*(?:=\s*)?(0x[0-9a-fA-F]+|[0-9]+)", ack["include/uapi/linux/mount.h"])
        check(n and int(n[1],0) == code, name)
    records = []
    for i in ("02","03","09","10"):
        raw = local["physical-20261204-"+i+"-inspection-01/bloodrose.txt"].decode(errors="replace")
        check("CPH2205" in raw and "Linux 6.6.89-cph2205-lab-gebbf6177d5ae-dirty #9" in raw, "Unexpected board")
        data = {}
        for key in ("MemTotal","MemAvailable","SwapTotal","CmaTotal"):
            values = set(re.findall(key + r":\s+([0-9]+) kB", raw))
            check(len(values) == 1, key)
            data[key] = int(values.pop())
        check(data["SwapTotal"] == 0, "Active swap")
        records.append({"trial":i, **data})
    check(len({d["MemTotal"] for d in records}) == 1, "Different RAM sizes")
    norm = read("target-memory-20261202-01.json")
    check(norm["model"] == "CPH2205" and norm["bootmode"] == "normal", "Wrong inventory")
    old = read("bootanimation-cpu-pipeline-01/packed-launcher-01/compile.json")
    old_manifest = json.loads(pinned(BASE/"manifest.json", old["manifest_sha256"]))
    pinned(BASE/old["binary"],old["elf_sha256"])
    sources = {name:pinned(BASE/"source"/name,digest) for name,digest in old["pinned_source_sha256"].items()}
    recv = sources["ram_volumes.h"]
    main = sources["handoff/ram14/physical_main.h"]
    ram = sources["handoff/ram14/physical_ram14.c"]
    check(b"VOLUME_BUNDLE_BYTES / 1024 + UINT64_C(1024) * 1024" in recv and
          b"VOLUME_BUNDLE_BYTES + UINT64_C(32) * 1024 * 1024" in ram and
          b"if (runtime_rootfs_capacity())" in main and b"lab_deadline += 240000;" in main and
          b"deadline.tv_sec += 390;" in main and b'u:object_r:rootfs:s0' in ram and
          b"send_staged_batch(connection, volumes, inputs, seconds=200)" in
          local["kernel14-physical-launcher-01/transport.py"], "Runtime bounds changed")
    build = json.loads(pinned(ROOT/"physical-kernel22-movie-pack-01/package/build.json",
                             read("physical-kernel22-movie-pack-01/package/pack-summary.json")["build_sha256"]))
    profile = pinned(ROOT/"physical-kernel22-movie-pack-01/package/recovery.img",build["candidate_sha256"])
    check(build["kernel_sha256"] == image and build["init_sha256"] == old["elf_sha256"] and
          len(profile) == 64*MIB and "rootfstype=tmpfs" in build["cmdline_delta"]["tokens_added"] and
          build["ramdisk_newc_bytes"] < 33*MIB and old["elf_bytes"] <= 4*MIB and
          b"ARCHIVE_LIMIT = 33 * 1024**2" in local["kernel14-recovery-pack-01/pack_recovery.py"] and
          b"elf_size <= 4 * 1024**2" in local["kernel14-physical-launcher-01/prepare_assets.py"], "Mismatch #22")
    guest = read(VM+"/prepared.json")
    bindings = read(VM+"/product-bindings.json")
    manifest = read("physical-ui-capacity-01/manifest.json")
    check(guest["full_product"] and guest["bundle_sha256"] == manifest["bundle_sha256"] and
          guest["bundle_bytes"] == sum(x["bytes"] for x in manifest["volumes"]) and
          all(guest["volumes"][x["name"]] == {"sha256": x["sha256"], "bytes": x["bytes"]}
              for x in manifest["volumes"]) and bindings["passed"], "Mismatch #38")
    old_bytes, bundle = old_manifest["bundle_bytes"], guest["bundle_bytes"]
    captures = []
    for arm in ("sched","player","pack"):
        name = "physical-kernel22-movie-"+arm+"-01/capture/"
        r = read(name+"run.json")
        t = read(name+"staged.json")
        check(r["kernel_sha256"] == image and r["staged"] and t["passed"] and t["staged"] and
              t["mounted"] == t["verified"] == 5 and t["marker"] ==
              f'BRVOL/1 STAGED {t["wire_digest"]} 5 {t["staged_bytes"]}', "Unverified STAGED")
        captures.append({"arm":arm, "actual_bytes":t["staged_bytes"], "actual_host_ms":t["host_ms"],
                         "estimated_38_ms":round(t["host_ms"]*bundle/t["staged_bytes"])})
    check(r["compile_sha256"] == pins["local"]["bootanimation-cpu-pipeline-01/packed-launcher-01/compile.json"] and
          r["recovery_sha256"] == build["candidate_sha256"] and r["manifest_sha256"] == old["manifest_sha256"] and
          t["wire_digest"] == old_manifest["bundle_sha256"] and t["staged_bytes"] == old_bytes,
          "Physical capture does not match #22 movie-pack")
    available = min(row["MemAvailable"] for row in records)
    default_max = (records[0]["MemTotal"] // 8) * 4096
    needed = bundle + 32 * MIB
    return {"method":"Pinned local observations and projection. No #22 RAM measurement or remount performed.",
            "input_pins_sha256":PINS,
            "kernel_22_sha256":image, "same_ikconfig_14_22_sha256":kernel["base_config_sha256"],
            "linked":sorted(kernel_symbols),
            "ack_source_line_numbers":refs, "prior_qemu14":prior["results"],
            "coloros_not_recovery_kib":norm["memory_kib"], "physical_recovery9_kib":records,
            "physical22_staged":captures,
            "physical22_inferred_minimums":{"rootfs_available_bytes":old_bytes+32*MIB,
                                           "mem_available_kib":old_bytes//1024 + 1048576},
            "physical22_pack":{"init_bytes":old["elf_bytes"], "init_limit":4*MIB,
                               "newc_bytes":build["ramdisk_newc_bytes"], "newc_exclusive_limit":33*MIB,
                               "unsigned_body_bytes":build["unsigned_body_size_bytes"],
                               "partition_bytes":len(profile),
                               "before_footer_bytes":build["partition_headroom_before_footer_bytes"]},
            "candidate38":{"bundle_bytes":bundle, "product_bytes":guest["volumes"]["product"]["bytes"],
                           "memory_bytes_qemu":guest["dt"]["memory_bytes"], "applications":bindings["applications"],
                           "minimum_rootfs_available_bytes":needed,"minimum_mem_available_kib":bundle//1024+1048576,
                           "graphics_growth_cap_bytes":3072*MIB-bundle},
            "model_using_recovery9":{"default_tmpfs_max_bytes":default_max,
                "gap_before_existing_root_files_bytes":needed-default_max,
                "predicted_available_minus_bundle_kib":available-bundle//1024,
                "above_memory_floor_kib":available-bundle//1024-1048576,
                "example_target_at_4MiB_used":needed+4*MIB},
            "limits_s":{"sender":200,"stage_total":240,"supervisor_after_stage":390},
            "physical_ui_proven":False}


if __name__ == "__main__":
    print(json.dumps(review(), indent=2))
