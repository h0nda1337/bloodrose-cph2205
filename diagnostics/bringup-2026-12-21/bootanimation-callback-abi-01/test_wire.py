"""Exercise the success, nullable-fence and error paths of the three pinned writers."""
import json
import os
from pathlib import Path
import re
import struct
import tempfile
from build_writer import HERE, FUNC, digest, function, load_pinned

FRAME = 0x0102030405060708
PREVIOUS = 0x1234567876543210
TIMES = (-93, 16_666_666, 2_300_017, 211, 70407)
# Fixed stand-in for Parcel's flattenable operation. It ensures byte alignment
# and operation forwarding, without claiming Binder has transported a real FD.
FENCE_FIXTURE = struct.pack("<IIII", 4, 1, 0x46544345, 9)
OUTER_SENTINEL = struct.pack("<III", 0, 0x77665544, 0x44332211)


def pack(value, encoding):
    return struct.pack("<"+encoding,value)


def write_path(ins, two_fields, fence, fail=None):
    # A narrow model of the instructions of this writer: the original member
    # loads, scalar arguments, conditional jumps and actual calls decide the
    # observed wire. No external process or untrusted input is executed.
    obj, parcel = 0x20000000, 0x30000000
    regs = {0:obj,1:parcel}
    def reg(name):
        if name in ("wzr","xzr"): return 0
        return regs.get(int(name[1:]),0)
    fence_offset = 24 if two_fields else 16
    members = {8:FRAME, fence_offset: 0x10000 if fence else 0}
    if two_fields: members[16] = PREVIOUS
    members.update({fence_offset+8*(i+1):v for i,v in enumerate(TIMES)})
    pc, calls, data = min(ins), [], bytearray()
    for _ in range(100):
        op, *rest = ins[pc].split(None,1)
        args = rest[0] if rest else ""
        nxt = pc+4
        if op == "ret":
            return regs[0], bytes(data), calls
        if op == "mov":
            d,s = args.split(", ")
            regs[int(d[1:])] = int(s[1:],0) if s.startswith("#") else reg(s)
        elif op == "ldr":
            m = re.fullmatch(r"([wx]\d+), \[(x\d+), #(0x[0-9a-f]+)\]",args)
            if m:
                regs[int(m[1][1:])] = members[int(m[3],0)] if reg(m[2])==obj else 0
        elif op == "bl":
            assert reg("x0")==parcel
            arg = reg("x1")
            if "writeUint64" in args:
                typ,raw = "uint64",pack(arg,"Q")
            elif "writeInt64" in args:
                typ,raw = "int64",pack(arg,"q")
            elif "writeBool" in args:
                typ,raw = "bool",pack(arg,"i")
            else:
                assert "FlattenableHelperInterface" in args and fence
                typ,raw = "fence",FENCE_FIXTURE
            calls.append(typ)
            regs[0] = -22 if len(calls)==fail else 0
            if regs[0]==0: data += raw
        elif op in ("cbz","cbnz"):
            r,target = args.split(", ",1)
            if (reg(r)==0) == (op=="cbz"): nxt=int(target.split()[0],16)
        elif op == "b":
            nxt = int(args.split()[0],16)
        elif op not in ("sub","stp","str","stur","add","mrs","adrp","adr","ldur","cmp","b.ne","ldp","nop"):
            raise ValueError(ins[pc])
        pc=nxt
    raise ValueError("writer did not return")


def reference(two_fields, fence):
    return b"".join([pack(FRAME,"Q"), pack(PREVIOUS,"Q") if two_fields else b"",
                     pack(int(fence),"i"),FENCE_FIXTURE if fence else b"",
                     struct.pack("<5q",*TIMES)])


def reader(binary, expected_fields):
    name = "android::FrameEventHistoryStats::readFromParcel(android::Parcel const*)"
    code = function(binary,name)
    calls = [s for s in code.values() if s.startswith("bl\t") and "Parcel" in s and "@plt>" in s]
    types = [next(t for t in ("readUint64","readBool","FlattenableHelperInterface","readInt64") if t in s) for s in calls]
    assert types == ["readUint64"]*expected_fields + ["readBool","FlattenableHelperInterface"]+["readInt64"]*5
    return expected_fields


def decode_fields(count, data):
    pos = 0
    def take(fmt):
        nonlocal pos
        values = struct.unpack_from("<"+fmt,data,pos)
        pos += struct.calcsize("<"+fmt)
        return values
    frames = take("Q"*count)
    has_fence, = take("i")
    assert has_fence in (0,1)
    if has_fence:
        assert data[pos:pos+len(FENCE_FIXTURE)] == FENCE_FIXTURE
        pos += len(FENCE_FIXTURE)
    timings = take("5q")
    assert data[pos:] == OUTER_SENTINEL
    return frames,has_fence,timings


def main():
    assert os.readlink("/proc/self/ns/mnt") != os.readlink("/proc/1/ns/mnt")
    revised = HERE / "artifacts-01/bloodrose-libgui.so"
    with tempfile.TemporaryDirectory() as t:
        temp=Path(t)
        cf,moto=temp/"cf.so",temp/"moto.so"
        cf.write_bytes(load_pinned("cf"))
        moto.write_bytes(load_pinned("moto"))
        all_readers = {name:reader(binary,n) for name,binary,n in
                       [("moto",moto,1),("cf",cf,2),("adapter",revised,2)]}
        samples,errors={},0
        for name,binary in [("moto",moto),("cf",cf),("adapter",revised)]:
            ins=function(binary,FUNC)
            for fence in (False,True):
                rc,wire,calls=write_path(ins,name!="moto",fence)
                assert rc==0 and wire==reference(name=="cf",fence)
                compatible=all_readers["cf" if name=="cf" else "moto"]
                assert decode_fields(compatible,wire+OUTER_SENTINEL)==(
                    (FRAME,PREVIOUS) if name=="cf" else (FRAME,),int(fence),TIMES)
                for at in range(1,len(calls)+1):
                    rc,partial,attempts=write_path(ins,name!="moto",fence,at)
                    assert rc==-22 and attempts==calls[:at] and wire.startswith(partial)
                    errors+=1
                samples[name+("_fence" if fence else "_no_fence")]=dict(bytes=len(wire),digest=digest(wire),operations=calls)
        for fence in (False,True):
            try:
                decode_fields(all_readers["moto"],reference(True,fence)+OUTER_SENTINEL)
            except (AssertionError,struct.error):
                pass
            else:
                raise ValueError("negative control accepted the unadapted two-field record")
    receipt = dict(passed=True,writer_sha256=digest(revised.read_bytes()),samples=samples,
                   error_paths_checked=errors,common_data_and_outer_sentinel_preserved=True,
                   input_frames_distinct=True,model_fence_only=True,
                   wire_reader_uint64_counts=all_readers,platform_binder_runtime_test=False)
    (HERE/"artifacts-01/wire-verification.json").write_text(json.dumps(receipt,indent=2)+"\n")
    print("Passed",len(samples),"success paths and",errors,"error paths")


if __name__ == "__main__":
    main()
