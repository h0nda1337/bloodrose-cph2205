"""Physical #31. Retain the base DTB and replace only entry 9 in recovery_dtbo."""
import struct
from profile31 import PROFILE, base, table, DT_SHA, DT_RECEIPT
from pack_recovery import (pinned, STOCK, STOCK_SHA, PARTITION_SIZE, PARENT, PARENT_SHA,
    require, properties, AndroidV2, ANDROID_RC_TOKEN, TMPFS_ROOT_TOKEN, ARCHIVE_LIMIT,
    inspect_elf, load_assets, archive_entries, pack_newc, parse_newc, replace_kernel_ramdisk,
    AVB_MARGIN, add_footer, AVBTOOL, protected_rebuild_header, inflate_ramdisk, sha)
import gzip


def build(args, destination):
    stock = pinned(STOCK, STOCK_SHA, PARTITION_SIZE)
    parent_raw = pinned(PARENT, PARENT_SHA, PARTITION_SIZE)
    require(len(stock) == len(parent_raw) == PARTITION_SIZE and
            properties(stock) == properties(parent_raw), "Unexpected stock or #11 AVB geometry")
    parent = AndroidV2(parent_raw)
    require(parent.page == 2048, "Unexpected recovery page size")
    original_header = parent.header
    number = args.kernel_build
    require(number==31 and args.android_init_rc and args.tmpfs_rootfs, "Only #31 in RAM")
    selected = PROFILE
    cmdline_tokens = [ANDROID_RC_TOKEN, TMPFS_ROOT_TOKEN]
    parent.header, cmdline_delta = base.tokens25(original_header, cmdline_tokens)
    kernel = pinned(selected.image, selected.sha256, PARTITION_SIZE)
    require(kernel[56:60] == b"ARM\x64" and len(kernel) == selected.size,
            "Unexpected ARM64 Image geometry")
    kernel_address = struct.unpack_from("<I", parent.header, 12)[0]
    ramdisk_address = struct.unpack_from("<I", parent.header, 20)[0]
    kernel_size = struct.unpack_from("<Q", kernel, 16)[0]
    require(kernel_address + max(kernel_size, len(kernel)) < ramdisk_address,
            "Expanded kernel overlaps the inherited ramdisk load address")

    init = pinned(args.init, args.init_sha256, ARCHIVE_LIMIT)
    elf = inspect_elf(init, "init", executable=True)
    require(not elf["needed"], "Stage-one init must not require shared libraries")
    directories, assets = load_assets(args.assets, args.asset_manifest, args.asset_manifest_sha256,
                                      ARCHIVE_LIMIT - len(init))
    entries = archive_entries(init, directories, assets)
    archive = pack_newc(entries)
    require(len(archive) < ARCHIVE_LIMIT and parse_newc(archive) == entries,
            "Initramfs exceeds the verified archive limit or fails newc round-trip")
    compressed_kernel = gzip.compress(kernel, compresslevel=6, mtime=0)
    ramdisk = gzip.compress(archive, compresslevel=6, mtime=0)
    inherited = {name: parent.components[name] for name in ("second", "recovery_dtbo", "dtb")}
    inherited["recovery_dtbo"] = table(inherited["recovery_dtbo"])
    body = replace_kernel_ramdisk(parent, compressed_kernel, ramdisk,
                                  {name: inherited[name] for name in ("recovery_dtbo", "dtb")})
    require(len(body) < PARTITION_SIZE - AVB_MARGIN, "Insufficient recovery footer margin")

    file = destination / "recovery.img"
    file.write_bytes(body)
    retained = add_footer(file, stock, AVBTOOL, PARTITION_SIZE)
    raw = file.read_bytes()
    parsed = AndroidV2(raw)
    footer_original_size = struct.unpack_from(">Q", raw, len(raw) - 52)[0]
    require(len(raw) == PARTITION_SIZE and parsed.content_size == footer_original_size == len(body) and
            raw[-64:-60] == b"AVBf" and raw[:len(body)] == body and properties(raw) == retained,
            "AVB footer, stock properties or payload does not round-trip")
    require(protected_rebuild_header(parsed.header) == protected_rebuild_header(parent.header) and
            all(parsed.components[name] == data for name, data in inherited.items()),
            "Protected recovery header or inherited section differs")
    require(gzip.decompress(parsed.components["kernel"]) == kernel and
            parse_newc(inflate_ramdisk(parsed.components["ramdisk"])) == entries,
            "Kernel or initramfs does not round-trip")
    return {
        "trial": selected.trial,
        "kernel_build": number,
        "kernel_sha256": selected.sha256,
        "parent_sha256": PARENT_SHA,
        "stock_recovery_sha256": STOCK_SHA,
        "candidate_sha256": sha(raw),
        "candidate_size_bytes": len(raw),
        "unsigned_body_size_bytes": len(body),
        "kernel_compressed_bytes": len(compressed_kernel),
        "ramdisk_compressed_bytes": len(ramdisk),
        "ramdisk_newc_bytes": len(archive),
        "partition_headroom_before_footer_bytes": PARTITION_SIZE - len(body),
        "init_sha256": args.init_sha256,
        "init_elf": elf,
        "asset_manifest_sha256": args.asset_manifest_sha256,
        "asset_files": {name: {"sha256": sha(data), "bytes": len(data), "mode": f"{mode:04o}"}
                        for name, (mode, data) in assets.items()},
        "initramfs_entries": [entry.name for entry in entries],
        "inherited_sections": {name: sha(data) for name, data in inherited.items() if name!="recovery_dtbo"},
        "dt_preserved": False, "dtb_preserved": True, "changed_dtbo_entries": [9],
        "recovery_dtbo_sha256": DT_SHA, "dtbo_review_sha256": DT_RECEIPT,
        "protected_header_identical": (
            protected_rebuild_header(parsed.header) == protected_rebuild_header(original_header)),
        "protected_header_matches_requested": True,
        "cmdline_delta": cmdline_delta,
        "stock_avb_properties_verified": True,
        "ramdisk_round_trip": True,
        "oem_signature": False,
        "physical_execution_verified": False,
        "retained_image": not args.verify_only,
    }


