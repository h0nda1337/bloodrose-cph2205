"""Inspect a saved OPPO-DIAG/1 reply without opening a USB port or device.

Only fully framed, correctly named files with their exact delimiter are salvaged.
Literal-header scans are diagnostic hints, never accepted as payload boundaries.
"""
import argparse
import hashlib
import json
from pathlib import Path
import re

BEGIN = b"OPPO-DIAG/1 BEGIN\n"
END = b"OPPO-DIAG/1 END\n"
NAMES = ("runtime.dtb", "iomem.txt", "framebuffer.json", "battery.txt", "bloodrose.txt")
MAX_RAW = 10 * 1024 * 1024
MAX_FILE = 2 * 1024 * 1024
MAX_REPORT = 128 * 1024
MAX_LINE = 128
MAX_SCAN_MATCHES = 64


def hexdump(raw, position, radius=64):
    start = max(0, position - radius)
    end = min(len(raw), position + radius)
    rows = []
    for offset in range(start, end, 16):
        part = raw[offset:min(offset + 16, end)]
        rows.append({"offset": offset, "hex": part.hex(" "),
                     "ascii": "".join(chr(value) if 32 <= value < 127 else "." for value in part)})
    return {"start_offset": start, "end_offset_exclusive": end, "rows": rows}


def diagnostic_scans(raw):
    # These strings can legally occur inside arbitrary binary payloads.
    headers = list(re.finditer(rb"(?m)^FILE [^\r\n]{0,110}\r?\n", raw))
    ends = list(re.finditer(re.escape(END), raw))
    begins = list(re.finditer(re.escape(BEGIN), raw))
    return {
        "trusted_payload_boundaries": False,
        "warning": "Literal matches may be inside payload bytes; no resynchronization was performed.",
        "literal_file_headers_count": len(headers),
        "literal_file_headers": [{"offset": match.start(), "header_hex": match.group().hex(),
                                  "header_ascii": match.group().decode("ascii", "backslashreplace")}
                                 for match in headers[:MAX_SCAN_MATCHES]],
        "literal_end_marker_count": len(ends),
        "literal_end_marker_offsets": [match.start() for match in ends[:MAX_SCAN_MATCHES]],
        "literal_begin_marker_offsets": [match.start() for match in begins[:MAX_SCAN_MATCHES]],
        "scan_limit": MAX_SCAN_MATCHES,
    }


def inspect(raw):
    if len(raw) > MAX_RAW:
        raise ValueError("Raw reply exceeds the 10-MiB analysis bound")
    report = {"schema_version": 1, "raw_bytes": len(raw),
              "raw_sha256": hashlib.sha256(raw).hexdigest(),
              "status": "incomplete", "protocol_identity_verified": False,
              "files": [], "salvaged_files": [], "phone_operations_performed": False}
    salvage = {}

    def fail(reason, offset, **details):
        report.update(status="failed", failure={"reason": reason, "offset": offset, **details},
                      adjacent_bytes=hexdump(raw, offset), diagnostic_scans=diagnostic_scans(raw))
        return report, salvage

    if not raw.startswith(BEGIN):
        return fail("Missing or incorrect protocol identity at byte zero", 0,
                    expected_identity_hex=BEGIN.hex(), actual_prefix_hex=raw[:len(BEGIN)].hex())
    report["protocol_identity_verified"] = True
    offset = len(BEGIN)
    for expected_name in NAMES:
        record = {"expected_name": expected_name, "header_start_offset": offset}
        report["files"].append(record)
        newline = raw.find(b"\n", offset, min(len(raw), offset + MAX_LINE))
        if newline < 0:
            return fail("Truncated or excessive FILE header", offset)
        line = raw[offset:newline + 1]
        record["header_hex"] = line.hex()
        record["header_ascii"] = line.decode("ascii", "backslashreplace")
        try:
            fields = line.decode("ascii").strip().split()
        except UnicodeDecodeError:
            return fail("Non-ASCII FILE header", offset)
        if len(fields) != 3 or fields[:2] != ["FILE", expected_name]:
            return fail("Unexpected FILE identity or order", offset, expected_name=expected_name)
        if not re.fullmatch(r"[0-9]{1,10}", fields[2]):
            return fail("Invalid advertised FILE size", offset)
        size = int(fields[2])
        limit = MAX_REPORT if expected_name == "bloodrose.txt" else MAX_FILE
        record.update(name=expected_name, advertised_bytes=size, allowed_max_bytes=limit)
        if size > limit:
            return fail("Advertised FILE size exceeds its bound", offset,
                        advertised_bytes=size, allowed_max_bytes=limit)
        start = newline + 1
        end = start + size
        record.update(data_start_offset=start, data_end_offset_exclusive=end,
                      delimiter_offset=end,
                      expected_delimiter_hex="0a",
                      actual_delimiter_hex=raw[end:end + 1].hex())
        if end > len(raw):
            record["available_payload_bytes"] = max(0, len(raw) - start)
            return fail("Truncated FILE payload", len(raw), name=expected_name,
                        expected_data_end_offset=end)
        if raw[end:end + 1] != b"\n":
            record["status"] = "delimiter_mismatch"
            return fail("FILE delimiter mismatch", end, name=expected_name,
                        expected_delimiter_hex="0a", actual_delimiter_hex=raw[end:end + 1].hex())
        data = raw[start:end]
        record.update(status="strictly_framed", sha256=hashlib.sha256(data).hexdigest())
        salvage[expected_name] = data
        report["salvaged_files"].append(expected_name)
        offset = end + 1

    report["end_marker_offset"] = offset
    if raw[offset:offset + len(END)] != END:
        return fail("Missing or incorrect END marker at the strict boundary", offset,
                    expected_end_marker_hex=END.hex(), actual_bytes_hex=raw[offset:offset + len(END)].hex())
    consumed = offset + len(END)
    report.update(status="strict_frame_complete", consumed_bytes=consumed,
                  trailing_bytes=len(raw) - consumed,
                  trailing_prefix_hex=raw[consumed:consumed + 64].hex())
    try:
        level = int(salvage["battery.txt"].strip())
        if not 20 <= level <= 100:
            raise ValueError("outside 20..100")
        report["battery_percent"] = level
    except ValueError:
        report.update(status="strict_frame_complete_invalid_battery",
                      battery_hex=salvage["battery.txt"].hex())
    return report, salvage


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("raw_reply", type=Path)
    parser.add_argument("--private-dir", type=Path, required=True)
    args = parser.parse_args()
    source_dir = Path(__file__).resolve().parent
    destination = args.private_dir.resolve()
    if destination.exists() or destination.is_relative_to(source_dir):
        parser.error("Choose a fresh private directory outside probe-source")
    if args.raw_reply.stat().st_size > MAX_RAW:
        parser.error("Raw reply exceeds the 10-MiB analysis bound")
    raw = args.raw_reply.read_bytes()
    report, salvage = inspect(raw)
    report["raw_source"] = str(args.raw_reply.resolve())
    destination.mkdir(parents=True)
    for name, data in salvage.items():
        (destination / name).write_bytes(data)
    (destination / "inspection.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
