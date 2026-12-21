"""Deterministic C-only transformation for the verified CPH2205 user0 launcher."""
from hashlib import sha256
import json
from pathlib import Path
from struct import pack

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
BASE = ROOT / "physical-ui-preview-01/launcher-user0-01"
FW = ROOT / "recovery-volume-bundle-01/handoff/ram14/framework-advance-01"
SEEDS = ROOT / "ui-misc-verity-02"
PHYSICAL = "handoff/ram14/physical_ram14.c"
ORIGINAL = "d724d566fdd1f7708f60914934c6c688bbaba7e7f6f4ead6590b6e51a326fc55"
COMPILE = "a697041b834bf8a1161afb708df9d4af23b6b95492607cbf07cd5ac1892c51b5"
AREAS = "c4168b96c6a9a4e52540d394719e4f18c1bd7fe3bb0946b4cd8b67260f121353"
SEED_PIN = "1186675bdd91f84177b19dbaeecb52c427a5fcae73c5e9ac278f6c4416ddd8a0"
SEGMENT = "8f885f4bd802a7044d9b861f2a5a7ca34d3bf9bc478b6031dec7de3d0a0574ed"
VM = (
    ("candidate-72-ram-misc-capacity", "misc-capacity-check.json",
     "6b448e0a9e55126591aed6b14242428fc3ade61d69eb6b8cb642dc80213aa584"),
    ("candidate-80-ram-window-timing-smp", "window-timing-check.json",
     "3dbeca0df00a9e04b0912f3cc1967e8d218a305d2a32a61ea716a64b1f0edd96"),
)
ROOT_FN = b"static int runtime_prepare_root(struct android_ram_context *context)"
PRE = b"        bootstrap_enforcing(0))\n"
POST = b"    if (br_ram_radio_check()) return 109;\n"
USER_TYPE = b"struct br_user_block {\n    unsigned int number;\n    unsigned char bytes[BR_USER_BLOCK_SIZE];\n}"
TEST_BYTES = b"Android virtual RAM test\0"
TEST_DIGEST = "f233fbb44e783e6ae75450e7a69fe93b0c057152aa2f049606b6aa6cfea673c3"


def require(value, reason):
    if not value:
        raise ValueError(reason)


def digest(raw):
    return sha256(raw).hexdigest()


def checked(path, pin):
    require(path.resolve() == path and path.is_file(), f"Invalid source {path.name}")
    raw = path.read_bytes()
    require(digest(raw) == pin, f"Changed source {path.name}")
    return raw


def once(raw, old, new):
    require(raw.count(old) == 1, "Unexpected insertion point")
    return raw.replace(old, new)


def common():
    proof = json.loads(checked(SEEDS / "verification.json", SEED_PIN))
    require((proof["image_bytes"], proof["block_size"], proof["inode_count"], proof["uid"], proof["gid"],
             proof["root_mode"], proof["root_xattr_selinux"], proof["children"]) ==
            (33554432, 4096, 4096, 1000, 9998, "041771", "u:object_r:system_data_file:s0", []),
            "Wrong RAM profiles")
    rows = [proof["seeds"][name] for name in ("misc", "user")]
    pins = [row["header_sha256"] for row in rows]
    paths = [row["target"] for row in rows]
    require(paths == ["/data/misc", "/data/misc_de/0"] and rows[0]["uuid"] != rows[1]["uuid"] and
            all(row["image_sha256"] == row["checks"]["c_reconstruction_sha256"] and
                row["checks"]["free_inodes"] == 4086 and "verity" in row["checks"]["features"] for row in rows),
            "Unverified filesystem")
    left, right = [checked(SEEDS / row["header"], row["header_sha256"]) for row in rows]
    # Both reference programs use the same type for the two independently hashed arrays.
    pair = left + b"\n" + once(right, USER_TYPE, b"struct br_misc_block") + b"\n"
    for folder, receipt, seal in VM:
        root = FW / folder
        vm = json.loads(checked(root / receipt, seal))
        require(vm["vm_only"] and not vm["physical"] and not vm["attached_drives"] and
                not vm["network_adapter"] and vm["mounts"] == paths and
                vm["volatile_guest_ramdisk_bytes"] == [33554432, 33554432] and
                vm["seed_check_sha256"] == SEED_PIN and vm["seed_header_sha256"] == pins,
                "Unexpected VM lineage")
        prepared = json.loads(checked(root / "prepared.json", vm["files"]["prepared.json"]))
        guest = "handoff/ram14/guest_ram14.c"
        raw = checked(root / "source" / guest, prepared["sources_sha256"][guest])
        start = raw.index(pair)
        block = raw[start:raw.index(ROOT_FN, start)]
        require(digest(block) == SEGMENT, "The two RAM references diverged")
    # Retain only the declarations, immutable tables, fixed sysfs identities and
    # full-device zero/hash checker. The physical lifecycle is local to this module.
    start = block.index(b"struct br_ram_area {")
    end = block.index(b"static int br_area_fill", start)
    checks = once(block[start:end], b'#define BR_TMP_NODE "/br-private-ram/seed"\n', b"")
    return pair + b"#include <linux/fsverity.h>\n\n" + checks


def fragment():
    template = checked(HERE / "physical_areas.h", AREAS)
    # SHA-256 of a version-1 fs-verity descriptor for exactly one 4096-byte data block.
    root_hash = sha256(TEST_BYTES.ljust(4096, b"\0")).digest()
    descriptor = pack("<BBBxIQ64s32s144x", 1, 1, 12, 0, len(TEST_BYTES), root_hash, b"")
    require(len(descriptor) == 256 and digest(descriptor) == TEST_DIGEST and
            b'"' + TEST_BYTES[:-1] + b'"' in template, "Unexpected probe descriptor")
    encoded = ",".join(f"0x{x:02x}" for x in bytes.fromhex(TEST_DIGEST)).encode()
    return common() + once(template, b"BR25_PROBE_DIGEST", encoded) + b"\n"


def transform(raw: bytes) -> bytes:
    """Accept only the unedited user0 C. Leaves all version and RC pins to the caller."""
    receipt = json.loads(checked(BASE / "compile.json", COMPILE))
    require(type(raw) is bytes and digest(raw) == ORIGINAL == receipt["pinned_source_sha256"][PHYSICAL],
            "Expected the original physical user0 C file")
    require(raw.index(ROOT_FN) < raw.index(PRE) < raw.index(b"int status = br_load_policy_and_prepare(")
            < raw.index(POST) < raw.index(b'execve(br_second_stage_argv[0]'), "Unexpected startup order")
    changed = once(raw, ROOT_FN, fragment() + ROOT_FN)
    changed = once(changed, PRE, b"        bootstrap_enforcing(0) || br25_prepare(context->batch))\n")
    return once(changed, POST, POST + b"    if (br25_labels()) return 113;\n")
