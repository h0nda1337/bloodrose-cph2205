"""Create separate filesystem seeds for Android misc and user 0 DE data. Regular files only."""
from dataclasses import dataclass
from hashlib import sha256
import json
import os
from pathlib import Path
from struct import pack
import subprocess
import tempfile
from uuid import UUID

HERE = Path(__file__).resolve().parent
BS, COUNT, INODES = 4096, 8192, 4096
SIZE = BS * COUNT
EPOCH = 1700000000
LABEL = "u:object_r:system_data_file:s0"
FEATURES = "64bit,ext_attr,filetype,extent,verity,sparse_super,large_file,dir_index,metadata_csum"


@dataclass(frozen=True)
class Seed:
    name: str
    target: str
    uuid: str
    hash_seed: str
    image_pin: str

    @property
    def header(self):
        return f"{self.name}_seed.h"


PROFILES = (
    Seed("misc", "/data/misc", "61bd22b4-a031-5f5d-85b0-1e2b209a7a2c",
         "02e39afb-2679-5029-90d0-06a87d4b9890", "064c01e0121e0027944e988c95c4cdb4182ce19d2d49bf077c2d429953965aec"),
    Seed("user", "/data/misc_de/0", "56cc4a46-e99c-5993-9d0a-8dfb4d9a09e6",
         "39f1f459-aea0-5976-acf0-aeb4619febf7", "e4a8839c46c493263649f84025388edf661cabdb971d42bb8a9cfa989c3d8cd7"),
)
ROOT_BLOCK = 4 + INODES * 256 // BS
NONEMPTY = (0, 1, 2, 3, 4, ROOT_BLOCK)
DONOR_RC = "donor-metadata/system_a/system_a/system/etc/init/hw/init.rc"
CONTEXTS = "donor-metadata/system_a/system_a/system/etc/selinux/plat_file_contexts"
RECIPE = "ui-user0-profile-01/user_zero.py"
PINS = {
    DONOR_RC: "5da006c70c6f2aa6d55e2d42fa0e7c0c8e6191554f68e4bfe6554bab28c85ba5",
    CONTEXTS: "3d8ca084f1af4b7a7c0a28a06b57c91b4ad90d36040a55b93df1f581147c1d01",
    RECIPE: "fae5a0834dd3fa453e3034a7022b1edabfa86d9a76534a22354ba2b0d087f694",
}


def digest(raw):
    return sha256(raw).hexdigest()


def require(condition, problem):
    if not condition:
        raise ValueError(problem)


def checked_inputs():
    data = {name: (HERE.parent / name).read_bytes() for name in PINS}
    require(all(digest(v) == PINS[k] for k, v in data.items()), "Changed Android metadata")
    rule = [b"/data/(.*)?", LABEL.encode()]
    require(rule in [r.split() for r in data[CONTEXTS].splitlines()], "Missing default data context")
    require(b"mkdir /data/misc 01771 system misc " in data[DONOR_RC] and
            b"('','01771 system misc')" in data[RECIPE], "Unexpected misc root ownership")
    for attr in ("name", "uuid", "hash_seed", "target", "image_pin"):
        require(len({getattr(s, attr) for s in PROFILES}) == 2, f"Duplicate {attr}")


def run(work, *cmd):
    env = dict(os.environ, E2FSPROGS_FAKE_TIME=str(EPOCH), TZ="UTC", LC_ALL="C", TMPDIR=str(work))
    result = subprocess.run(cmd, cwd=work, input=b"", capture_output=True, env=env)
    if result.returncode:
        raise RuntimeError(f"{cmd} exited {result.returncode}: {result.stderr!r} {result.stdout[:640]!r}")
    return result.stdout


def dir_checksum(seed, block):
    # Single root directory block. ext4 hashes the UUID, ino, generation,
    # then the directory up to (but excluding) struct ext4_dir_entry_tail.
    crc = 0xffffffff
    for byte in UUID(seed.uuid).bytes + pack("<II", 2, 0) + block[:-12]:
        crc ^= byte
        for _ in range(8):
            crc = (crc >> 1) ^ ((crc & 1) * 0x82f63b78)
    return pack("<I", crc)


def generate(work, seed):
    image = work / "blank.ext4"
    with image.open("xb") as f:
        f.truncate(SIZE)
    run(work, "mke2fs", "-t", "ext4", "-b", str(BS), "-I", "256", "-N", str(INODES), "-m", "0",
        "-L", "BR" + seed.name.upper(), "-O", "none," + FEATURES, "-U", seed.uuid, "-E",
        "nodiscard,lazy_itable_init=0,lazy_journal_init=0,root_owner=1000:9998,hash_seed=" + seed.hash_seed,
        image.name, str(COUNT))
    require(run(work, "debugfs", "-R", "blocks /", image.name).split() == [str(ROOT_BLOCK).encode()], "Root block")
    require(run(work, "debugfs", "-R", "blocks /lost+found", image.name).split() ==
            [str(ROOT_BLOCK + i).encode() for i in range(1, 5)], "Unexpected reserved directory")
    (work / "label").write_bytes(LABEL.encode() + b"\0")
    (work / "commands").write_bytes(b"rmdir /lost+found\nclri <11>\nset_inode_field / mode 041771\n"
                                     b"ea_set -f label / security.selinux\n")
    run(work, "debugfs", "-w", "-f", "commands", image.name)

    # debugfs removes the entry but preserves the deleted name in directory slack.
    # Scrub that slack and the four released directory blocks in the in-memory copy.
    buf = bytearray(image.read_bytes())
    off = ROOT_BLOCK * BS
    root = buf[off:off + BS]
    entries = pack("<IHBB4sIHBB4s", 2, 12, 1, 2, b".", 2, BS - 24, 2, 2, b"..")
    require(root[:24] == entries and root[32:42] == b"lost+found" and
            root[-4:] == dir_checksum(seed, root), "Unexpected directory layout or checksum")
    root[24:-12] = bytes(BS - 36)
    root[-4:] = dir_checksum(seed, root)
    buf[off:off + BS] = root
    buf[off + BS:off + 5 * BS] = bytes(4 * BS)
    require(len(buf) == SIZE and b"lost+found" not in buf and not any(buf[off + BS:]), "Unexpected data")
    require(digest(buf) == seed.image_pin, "Unrecognized seed " + digest(buf))
    return bytes(buf)


def render(seed, data):
    upper = seed.name.upper()
    blocks = {i: data[i * BS:(i + 1) * BS] for i in range(COUNT) if any(data[i * BS:(i + 1) * BS])}
    require(tuple(blocks) == NONEMPTY, "Unexpected block inventory")
    hashes = {str(i): digest(block) for i, block in blocks.items()}
    lines = [
        "/* Generated by ui-misc-verity-02/build.py for an initially zeroed RAM disk. */",
        f"#ifndef BR_{upper}_SEED_H", f"#define BR_{upper}_SEED_H",
        f"#define BR_{upper}_BYTES {SIZE}U", f"#define BR_{upper}_BLOCK_SIZE {BS}U",
        f"#define BR_{upper}_BLOCK_COUNT {COUNT}U", f"#define BR_{upper}_DATA_COUNT {len(blocks)}U",
        f'#define BR_{upper}_SHA256 "{digest(data)}"', f'#define BR_{upper}_LABEL "{LABEL}"',
        f'#define BR_{upper}_UUID "{seed.uuid}"',
    ]
    lines.extend(f'#define BR_{upper}_BLOCK_{i}_SHA256 "{h}"' for i, h in hashes.items())
    lines.extend([f"static const struct br_{seed.name}_block {{", "    unsigned int number;",
                  f"    unsigned char bytes[BR_{upper}_BLOCK_SIZE];", f"}} br_{seed.name}_blocks[BR_{upper}_DATA_COUNT] = {{"])
    for number, block in blocks.items():
        lines.append("    {%dU, {" % number)
        for off in range(0, BS, 16):
            lines.append("        " + ",".join(f"0x{v:02x}" for v in block[off:off+16]) + ",")
        lines.append("    }},")
    lines.extend(["};", "#endif", ""])
    return "\n".join(lines).encode("ascii"), hashes


def verify(work, seed, data, actual):
    require(actual == data and digest(actual) == seed.image_pin, "C reconstruction mismatch")
    img = "reconstructed.ext4"
    (work / img).write_bytes(actual)
    summary = run(work, "dumpe2fs", "-h", img).decode("ascii")
    info = dict((k.strip(), v.strip()) for k, v in (s.split(":", 1) for s in summary.splitlines() if ":" in s))
    expected = {"Filesystem volume name": "BR" + seed.name.upper(), "Filesystem state": "clean", "Filesystem UUID": seed.uuid, "Directory Hash Seed": seed.hash_seed,
                "Block count": str(COUNT), "Block size": str(BS), "Free blocks": str(COUNT - ROOT_BLOCK - 1),
                "Mount count": "0", "Checksum type": "crc32c", "Inode count": str(INODES),
                "Inode size": "256", "Free inodes": str(INODES - 10)}
    require(all(info[k] == v for k, v in expected.items()), "Unexpected ext4 metadata")
    require(set(info["Filesystem features"].split()) == set(FEATURES.split(",")), "Unexpected features")
    entries = run(work, "debugfs", "-R", "ls -p /", img).strip().splitlines()
    require(entries == [b"/2/041771/1000/9998/.//", b"/2/041771/1000/9998/..//"], "Unexpected ownership or entries")
    run(work, "debugfs", "-R", "ea_get -f returned / security.selinux", img)
    require((work / "returned").read_bytes() == LABEL.encode() + b"\0", "Wrong root xattr")
    fsck = run(work, "e2fsck", "-fn", img).decode("ascii")
    require("Pass 5:" in fsck and f"10/{INODES} files" in fsck and (work / img).read_bytes() == data, "fsck result")
    return {"e2fsck_fn": fsck.splitlines(), "features": info["Filesystem features"].split(),
            "free_blocks": int(info["Free blocks"]), "free_inodes": int(info["Free inodes"]), "c_reconstruction_sha256": digest(actual)}


def save(name, payload):
    path = HERE / name
    require(not path.is_symlink() and (not path.exists() or (path.is_file() and path.read_bytes() == payload)),
            f"Refusing to replace an existing different {name}")
    if not path.exists():
        with path.open("xb") as f:
            f.write(payload)
    require(path.read_bytes() == payload, "Saved file differs")
    print(name, digest(payload))


def main():
    checked_inputs()
    results = {}
    payloads = []
    with tempfile.TemporaryDirectory(dir=HERE) as scratch:
        work = Path(scratch)
        for seed in PROFILES:
            first, second = work / seed.name, work / (seed.name + "-check")
            first.mkdir()
            second.mkdir()
            data = generate(first, seed)
            require(data == generate(second, seed), "The two builds differ")
            header, hashes = render(seed, data)
            (work / seed.header).write_bytes(header)
            results[seed.name] = dict(target=seed.target, image_sha256=digest(data), uuid=seed.uuid,
                                      hash_seed=seed.hash_seed, header=seed.header, header_sha256=digest(header),
                                      block_sha256=hashes, identical_builds=2)
            payloads.append((seed, data, header))
        run(work, "gcc", "-std=c11", "-pedantic-errors", "-Wall", "-Wextra", "-Werror", "-I", str(work),
            str(HERE / "reconstruct.c"), "-o", "reconstruct")
        for seed, data, header in payloads:
            actual = run(work, "./reconstruct", seed.name)
            results[seed.name]["checks"] = verify(work / seed.name, seed, data, actual)
    receipt = dict(inputs=PINS, image_bytes=SIZE, block_size=BS, inode_count=INODES, epoch=EPOCH, root_mode="041771",
                   uid=1000, gid=9998, root_xattr_selinux=LABEL, xattr_has_final_nul=True,
                   children=[], seeds=results, build_sha256=digest(Path(__file__).read_bytes()),
                   reconstruct_sha256=digest((HERE / "reconstruct.c").read_bytes()),
                   mounted=False, tested_runtime_ioctl=False)
    for seed, data, header in payloads:
        save(seed.header, header)
    save("verification.json", (json.dumps(receipt, indent=2) + "\n").encode())


if __name__ == "__main__":
    main()
