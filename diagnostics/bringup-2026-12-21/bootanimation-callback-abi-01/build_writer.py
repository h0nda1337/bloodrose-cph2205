"""Adapt the pinned private Cuttlefish FrameEventHistoryStats writer for Motorola."""
import hashlib
import json
import os
from pathlib import Path
import re
import struct
import subprocess
import tempfile

from inspect_local import IMAGES

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
FUNC = "android::FrameEventHistoryStats::writeToParcel(android::Parcel*) const"
CALLBACK_PATCH_VA = 0xde4ec


def digest(data):
    return hashlib.sha256(data).hexdigest()


def run(*args):
    return subprocess.check_output(args, text=True)


def load_pinned(role):
    image, member, expected = IMAGES[role]
    with tempfile.TemporaryDirectory() as folder:
        subprocess.run(["mount", "-t", "erofs", "-o", "ro,loop", ROOT/image, folder], check=True)
        try:
            raw = (Path(folder) / member).read_bytes()
            assert digest(raw) == expected
            return raw
        finally:
            subprocess.run(["umount", folder], check=True)


def executable_offset(data, va):
    phoff, = struct.unpack_from("<Q",data,32)
    phsize, phnum = struct.unpack_from("<HH",data,54)
    assert data.startswith(b"\x7fELF\x02\x01") and struct.unpack_from("<H",data,18)[0] == 183
    sections = []
    for i in range(phnum):
        typ, flags, off, addr, _, size = struct.unpack_from("<IIQQQQ",data,phoff+i*phsize)
        if typ == 1 and flags & 1 and addr <= va < addr+size:
            sections.append(off + va-addr)
    offset, = sections
    return offset


def function(binary, name):
    rows = run("llvm-nm-19","-DC","-S","--defined-only",binary).splitlines()
    start, size, _, _ = next(r.split(" ",3) for r in rows if r.endswith(" T "+name))
    begin, size = int(start,16), int(size,16)
    text = run("llvm-objdump-19","--no-show-raw-insn","-dC",
               "--start-address="+str(begin),"--stop-address="+str(begin+size),binary)
    return {int(m[1],16):m[2].split("//")[0].strip() for m in re.finditer(r"^\s*([0-9a-f]+):\s+([^\n]+)",text,re.M)}


def build():
    assert os.readlink("/proc/self/ns/mnt") != os.readlink("/proc/1/ns/mnt")
    original, motorola = load_pinned("cf"), load_pinned("moto")
    with tempfile.TemporaryDirectory() as temp:
        base = Path(temp)/"original.so"
        base.write_bytes(original)
        writer = function(base,FUNC)
        # After preserving frameNumber (+8) and its error branch, skip just
        # the previousFrameNumber (+16) write. The original fence and timing
        # paths still operate on the unchanged Cuttlefish object layout.
        assert writer[0xde4d8] == "ldr\tx8, [x0, #0x8]"
        assert "Parcel11writeUint64" in writer[0xde4e4]
        assert writer[0xde4e8].startswith("cbnz\tw0, 0xde4fc ")
        assert writer[CALLBACK_PATCH_VA] == "ldr\tx1, [x19, #0x10]"
        assert "Parcel11writeUint64" in writer[0xde4f4]
        assert writer[0xde4f8].startswith("cbz\tw0, 0xde520 ")
        assert writer[0xde520] == "ldr\tx8, [x19, #0x18]"
        off = executable_offset(original,CALLBACK_PATCH_VA)
        data = bytearray(original)
        assert struct.unpack_from("<I",data,off) == (0xf9400000 | (2<<10) | (19<<5) | 1,)
        struct.pack_into("<I",data,off,0x14000000 | ((0xde520-CALLBACK_PATCH_VA)//4))
        patched = Path(temp)/"candidate.so"
        patched.write_bytes(data)
        revised = function(patched,FUNC)
        assert revised[CALLBACK_PATCH_VA].startswith("b\t0xde520 ")
        assert [addr for addr in writer if writer[addr]!=revised[addr]] == [CALLBACK_PATCH_VA]
        assert original[:off] == data[:off] and original[off+4:] == data[off+4:]
        assert run("llvm-readelf-19","-dlW",base) == run("llvm-readelf-19","-dlW",patched)
        out = HERE / "artifacts-01"
        out.mkdir(exist_ok=True)
        target = out / "bloodrose-libgui.so"
        if target.exists():
            assert target.read_bytes() == data
        else:
            target.write_bytes(data)
        result=dict(artifact=target.name,sha256=digest(data),bytes=len(data),input_sha256=digest(original),
                    consumer_original_sha256=digest(motorola),function=FUNC,
                    preserved_field="frameNumber",omitted_field="previousFrameNumber",
                    changed_instruction_count=1,unchanged_ELF_loads_and_dependencies=True,
                    canonical_motorola_modified=False,VM_executed=False)
        (out/"build.json").write_text(json.dumps(result,indent=2)+"\n")
        print(json.dumps(result))


if __name__ == "__main__":
    build()
