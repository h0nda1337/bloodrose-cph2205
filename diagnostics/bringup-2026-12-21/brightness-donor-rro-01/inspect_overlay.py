#!/usr/bin/env python3
"""Decode the pinned donor's binary resource values without changing the APK."""

import argparse
import hashlib
import json
from pathlib import Path
import struct
import zipfile


ROOT = Path(__file__).resolve().parent
APK = ROOT / "local-donor/unisoc_overlay_power_qogirl6.apk"
APK_SHA256 = "572221642d8a76105c3112b6830e72e03e805af119ab325d5cb17536604c3e2f"
FRAMEWORK = Path("/opt/bloodrose/erofs-vndk31-01/tree-vndk31/system/framework/framework-res.apk")
FRAMEWORK_SHA256 = "78ae5f79ce62efbda1b35f12a09c051ea5f37c6c9af62b479266f895c59fca39"
TARGETS = {0x010700B4: "config_screenBrightnessBacklight", 0x010700B6: "config_screenBrightnessNits"}


def u32(data, offset):
    return struct.unpack_from("<I", data, offset)[0]


def chunk(data, offset):
    kind, header, size = struct.unpack_from("<HHI", data, offset)
    if not 8 <= header <= size or offset + size > len(data):
        raise ValueError("Invalid Android resource chunk bounds")
    return kind, header, size


def children(data, start, end):
    while start < end:
        kind, header, size = chunk(data, start)
        if start + size > end:
            raise ValueError("Resource chunk exceeds its parent")
        yield start, kind, header, size
        start += size


def length8(data, at):
    first = data[at]
    return (at + 2, ((first & 127) << 8) | data[at + 1]) if first >= 128 else (at + 1, first)


def strings_at(data, at):
    kind, header, size = chunk(data, at)
    if kind != 1 or header != 28:
        raise ValueError("Expected a resource string pool")
    count, _, flags, start, _ = struct.unpack_from("<5I", data, at + 8)
    result = []
    for i in range(count):
        pos = at + start + u32(data, at + header + 4 * i)
        if flags & 0x100:
            pos, _ = length8(data, pos)
            pos, length = length8(data, pos)
            encoding = "utf-8"
        else:
            length = struct.unpack_from("<H", data, pos)[0]
            pos += 2
            if length >= 32768:
                length = ((length & 32767) << 16) | struct.unpack_from("<H", data, pos)[0]
                pos += 2
            length *= 2
            encoding = "utf-16-le"
        if pos + length >= at + size:
            raise ValueError("String exceeds its pool")
        result.append(data[pos:pos + length].decode(encoding))
    return result


def read_value(data, at, strings=None):
    size, zero, kind, value = struct.unpack_from("<HBBI", data, at)
    if (size, zero) != (8, 0):
        raise ValueError("Unexpected Android resource value encoding")
    if kind in (0x10, 0x11):
        return value - (1 << 32) if value & 0x80000000 else value
    if kind == 4:
        return struct.unpack_from("<f", data, at + 4)[0]
    if kind == 0x12:
        return bool(value)
    if kind == 3 and strings is not None:
        return strings[value]
    return {"type": f"0x{kind:02x}", "data": f"0x{value:08x}"}


def manifest_elements(data):
    kind, header, size = chunk(data, 0)
    if kind != 3:
        raise ValueError("Expected Android binary XML")
    strings = []
    result = []
    for at, kind, _, _ in children(data, header, size):
        if kind == 1:
            strings = strings_at(data, at)
        elif kind == 0x0102:
            _, name, start, stride, count = struct.unpack_from("<IIHHH", data, at + 16)
            element = {"name": strings[name], "attributes": {}}
            for i in range(count):
                pos = at + 16 + start + i * stride
                _, attr, raw = struct.unpack_from("<3I", data, pos)
                element["attributes"][strings[attr]] = (strings[raw] if raw < len(strings)
                                                          else read_value(data, pos + 12, strings))
            result.append(element)
    return result


def entry_offsets(data, table, header, flags, count):
    offsets = table + header
    if flags & 1:
        for i in range(count):
            idx, relative = struct.unpack_from("<HH", data, offsets + 4 * i)
            yield idx, 4 * relative
    elif flags & 2:
        for i in range(count):
            relative = struct.unpack_from("<H", data, offsets + 2 * i)[0]
            if relative != 0xFFFF:
                yield i, 4 * relative
    else:
        for i in range(count):
            relative = u32(data, offsets + 4 * i)
            if relative != 0xFFFFFFFF:
                yield i, relative


def resource_evidence(data):
    kind, header, size = chunk(data, 0)
    if kind != 2:
        raise ValueError("Expected an Android resource table")
    arrays = []
    groups = {}
    for pkg, kind, pkg_header, pkg_size in children(data, header, size):
        if kind != 0x0200:
            continue
        pid = u32(data, pkg + 8)
        name = data[pkg + 12:pkg + 268].decode("utf-16-le").split("\0", 1)[0]
        types = strings_at(data, pkg + u32(data, pkg + 268))
        keys = strings_at(data, pkg + u32(data, pkg + 276))
        type_offset = u32(data, pkg + 284) if pkg_header >= 288 else 0
        overlay_group = None
        for table, kind, table_header, table_size in children(data, pkg + pkg_header, pkg + pkg_size):
            if kind == 0x0204:
                overlay_group = data[table + 8:table + 520].decode("utf-16-le").split("\0", 1)[0]
                groups[overlay_group] = []
            elif kind == 0x0205:
                if overlay_group is None:
                    raise ValueError("Overlayable policy has no preceding group")
                flags, count = struct.unpack_from("<II", data, table + 8)
                ids = {u32(data, table + table_header + 4 * i) for i in range(count)}
                groups[overlay_group].append({"flags": f"0x{flags:08x}", "resource_count": count,
                                             "matching_targets": [name for number, name in TARGETS.items() if number in ids]})
            elif kind == 0x0201:
                tid, flags, _, count, start = struct.unpack_from("<BBHII", data, table + 8)
                if types[tid - 1] != "array":
                    continue
                for idx, relative in entry_offsets(data, table, table_header, flags, count):
                    at = table + start + relative
                    if at + 8 > table + table_size:
                        raise ValueError("Array entry exceeds its type chunk")
                    entry_header, entry_flags, key = struct.unpack_from("<HHI", data, at)
                    if entry_flags & 8 or keys[key] not in TARGETS.values():
                        continue
                    if not entry_flags & 1 or entry_header != 16:
                        raise ValueError("Expected a resource bag for target array")
                    parent, count = struct.unpack_from("<II", data, at + 8)
                    values = [read_value(data, at + entry_header + 12 * i + 4) for i in range(count)]
                    configuration = data[table + 24:table + table_header]
                    identifier = pid << 24 | (tid + type_offset) << 16 | idx
                    arrays.append({"package": name, "name": keys[key], "id": f"0x{identifier:08x}",
                                   "parent": f"0x{parent:08x}", "default": not any(configuration),
                                   "count": count, "values": values})
    return {"arrays": arrays, "overlayable_groups": groups}


def checked_zip(path, sha):
    if hashlib.sha256(path.read_bytes()).hexdigest() != sha:
        raise ValueError(f"Unexpected digest for {path.name}")
    return zipfile.ZipFile(path)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--framework", type=Path, default=FRAMEWORK)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    with checked_zip(APK, APK_SHA256) as overlay, checked_zip(args.framework, FRAMEWORK_SHA256) as target:
        report = {"donor_overlay_sha256": APK_SHA256, "target_framework_sha256": FRAMEWORK_SHA256,
                  "manifest": manifest_elements(overlay.read("AndroidManifest.xml")),
                  "overlay": resource_evidence(overlay.read("resources.arsc")),
                  "target": resource_evidence(target.read("resources.arsc")),
                  "v1_signature_members": {key: {name: hashlib.sha256(archive.read(name)).hexdigest()
                                                  for name in archive.namelist() if name.endswith(".RSA")}
                                           for key, archive in (("overlay", overlay), ("target", target))}}
    overlay_arrays = {array["name"]: array for array in report["overlay"]["arrays"] if array["default"]}
    target_arrays = {array["name"]: array for array in report["target"]["arrays"] if array["default"]}
    if set(overlay_arrays) != set(TARGETS.values()) or set(target_arrays) != set(TARGETS.values()):
        raise ValueError("Missing pinned brightness arrays")
    for array in overlay_arrays.values():
        values = array["values"]
        if len(values) != 24 or not all(a < b for a, b in zip(values, values[1:])):
            raise ValueError(f"Unexpected donor curve: {array['name']}")
    if any(array["count"] != 0 for array in target_arrays.values()):
        raise ValueError("The framework resource arrays differ from the previous empty baseline")
    encoded = json.dumps(report, indent=2) + "\n"
    if args.output:
        with args.output.open("x", encoding="utf-8") as stream:
            stream.write(encoded)
    else:
        print(encoded, end="")


if __name__ == "__main__":
    main()
