"""Trace typed Parcel operations only at call sites in the listener and its parcelables."""

import re
import subprocess


READERS = {
    "dispatch": "BnTransactionCompletedListener::onTransact",
    "listener": "ListenerStats::readFromParcel",
    "transaction": "TransactionStats::readFromParcel",
    "surface": "SurfaceStats::readFromParcel",
    "callback_id": "ReleaseCallbackId::readFromParcel",
}
HISTORY = {"history_rd": "FrameEventHistoryStats::readFromParcel",
           "history_wr": "FrameEventHistoryStats::writeToParcel"}


def parcel_probes(role, binary, guest, loads):
    methods = dict(HISTORY)
    if role == "moto":
        methods.update(READERS)
    nm = subprocess.check_output(["nm", "-DCS", "--defined-only", binary], text=True).splitlines()
    events = []

    def add(name, va, kind, argument, **metadata):
        offsets = [pos + va - start for pos, start, size in loads if start <= va < start + size]
        if len(offsets) != 1 or offsets[0] % 4:
            raise ValueError(f"Invalid executable address {va:x}")
        name = role + "_" + name
        events.append({"name": name, "file_offset": offsets[0], **metadata,
                       "definition": f"{kind}:brbuf/{name} {guest}:0x{offsets[0]:x} {argument}".rstrip()})

    for tag, method in methods.items():
        needle = " T android::" + method + "("
        rows = [r for r in nm if needle in r]
        if len(rows) != 1:
            raise ValueError(f"Expected one {method} in {binary}, found {len(rows)}")
        start, size = (int(v, 16) for v in rows[0].split()[:2])
        if tag != "dispatch":  # Its entry and return already exist as moto_receive/_ret.
            add(tag, start, "p", "", symbol=method, probe_type="method_entry")
            add(tag + "_ret", start, "r", "result=$retval:s32", symbol=method, probe_type="method_status")
        code = subprocess.check_output(["llvm-objdump-19", "-d", "--no-show-raw-insn",
                                        f"--start-address={start}", f"--stop-address={start+size}", binary], text=True)
        instructions = {}
        for offset, opcode, operands in re.findall(r"^[ \t]*([a-f0-9]+):[ \t]+([.\w]+)[ \t]*([^\n]*)$", code, re.M):
            instructions[int(offset, 16)] = (opcode, operands)
        for address, (opcode, operands) in instructions.items():
            match = re.fullmatch(r"0x[a-f0-9]+ <(_Z[^<>]+)@plt>", operands) if opcode == "bl" else None
            if not match or "7android6Parcel" not in match[1]:
                continue
            callee = subprocess.check_output(["c++filt", match[1]], text=True).strip()
            if "::read" not in callee and "::write" not in callee and "::checkInterface" not in callee:
                continue
            # All selected read/write overloads with an argument return status_t.
            # readInt32() returns the scalar itself. checkInterface returns bool.
            is_status = "::checkInterface" not in callee and "()" not in callee
            successor = address + 4
            if successor not in instructions:
                raise ValueError(f"Call return is outside {method}")
            add(f"parcel_{successor:x}", successor, "p", "value=%x0:s32", symbol=method,
                callee=callee, call_va=address, next_instruction=" ".join(instructions[successor]),
                probe_type="call_status" if is_status else "call_scalar")
    return events
