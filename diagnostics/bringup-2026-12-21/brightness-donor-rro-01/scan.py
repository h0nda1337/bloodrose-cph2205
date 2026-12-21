#!/usr/bin/env python3
"""Inspect the original donor's display resources in a private mount namespace."""

import contextlib
import hashlib
import json
import os
from pathlib import Path
import subprocess
import tempfile
import zipfile


DONOR = Path(__file__).resolve().parent.parent / "donor"
PARTITIONS = ("system", "system_ext", "product", "vendor", "odm")
NAMES = ("config_screenBrightnessBacklight", "config_screenBrightnessNits")


@contextlib.contextmanager
def mounted(image, target):
    subprocess.run(["mount", "-t", "erofs", "-o", "ro,loop,nodev,nosuid,noexec", image, target], check=True)
    try:
        yield target
    finally:
        subprocess.run(["umount", target], check=True)


def apk_matches(apk):
    found = {}
    with zipfile.ZipFile(apk) as archive:
        for member in archive.infolist():
            if member.filename not in ("resources.arsc", "AndroidManifest.xml") and not member.filename.endswith(".xml"):
                continue
            if member.file_size > 32 * 1024 * 1024:
                raise ValueError(f"Unexpected size of {apk.name}:{member.filename}")
            data = archive.read(member)
            names = [name for name in NAMES if name.encode() in data or name.encode("utf-16le") in data]
            if names:
                found[member.filename] = names
    return found


def main():
    if os.readlink("/proc/self/ns/mnt") == os.readlink("/proc/1/ns/mnt"):
        raise SystemExit("Run with unshare -m --propagation private")
    scanned = {}
    matches = []
    config = []
    with tempfile.TemporaryDirectory(prefix="br-brightness-rro-") as work:
        target = Path(work) / "root"
        target.mkdir()
        for part in PARTITIONS:
            with mounted(DONOR / f"{part}_a.img", target):
                base = target / "system" if part == "system" else target
                apks = sorted((base / "overlay").rglob("*.apk"))
                scanned[part] = len(apks)
                for apk in apks:
                    found = apk_matches(apk)
                    if found:
                        matches.append({"path": f"/{part}/{apk.relative_to(base)}", "members": found,
                                        "sha256": hashlib.sha256(apk.read_bytes()).hexdigest()})
                for xml in sorted((base / "etc/displayconfig").rglob("*.xml")):
                    data = xml.read_bytes()
                    config.append({"path": f"/{part}/{xml.relative_to(base)}",
                                   "sha256": hashlib.sha256(data).hexdigest(),
                                   "has_screen_brightness_map": b"<screenBrightnessMap" in data})
    print(json.dumps({"overlay_apks_scanned": scanned, "resource_matches": matches, "display_configs": config}, indent=2))


if __name__ == "__main__":
    main()
