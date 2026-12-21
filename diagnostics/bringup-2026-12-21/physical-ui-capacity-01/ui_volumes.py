"""Local full-product UI preview pins. No device, subprocess, network, or package actions.

Load this module on Windows or WSL with Python >= 3.10. It never changes the
stock transport's VOLUMES. Use that transport's capture_staged only after the
physical boot checks. This profile intentionally excludes bootmedia.
"""
from hashlib import sha256
import json
from pathlib import Path, PurePosixPath
import re
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
VM = ROOT / "recovery-volume-bundle-01/handoff/ram14/framework-advance-01/candidate-38-ram-netd"
GUEST = "fc9c4ac957acfa3fbff399b21289f9bcbdda8be9d284d0d73e88c8c6e05a8686"
PINS = "7d16d67f60a65419c6481a23e63bbcca70f88168c3ce6a37d8f32cac2f3cdc14"
CALLBACK = ROOT / "software-egl-cuttlefish-01/surfaceflinger-private-callback-compat-01"
CALLBACK_SHA = "b9ff7fbf8c4ebf579320b63f8cdcbefbe6a7755b0d52c7fe285d7770751b040d"
GRAPHICS38 = ROOT / "vm-storage-config-01/overlay/cf14-17088453-simpledrm-vendor.erofs.img"
GRAPHICS38_SHA = "06fe8319dcc8a1dee2fc2dd520818d41503dc9a1b45b1d6bef25b9e89dd75b03"
ROLES = ("system", "system-ext", "product", "graphics", "private-graphics")
WITNESSES = ("system/build.prop", "etc/build.prop", "etc/build.prop", "etc/vintf/manifest.xml", "surfaceflinger")
LIMIT = 3072 * 1024**2
FULL = re.compile("[a-f0-9]{64}")
BUNDLE = ROOT / "recovery-volume-bundle-01"


def _check(ok, text):
    if not ok:
        raise ValueError(text)


def _sha(expected):
    _check(type(expected) is str and FULL.fullmatch(expected), "Need a lowercase SHA-256")
    return expected


def _pinned(path, digest):
    data = Path(path).read_bytes()
    _check(len(data) <= 1024**2 and sha256(data).hexdigest() == _sha(digest), f"Unexpected pin: {Path(path).name}")
    return data


# Reuse the exact original wire digest, Volume and stream verification.
_pinned(BUNDLE / "volumes.py", "119d502ed33b49655ba43b9f42e3ed4095b30d90470166f7c2bde35220081f8d")
_bytecode = sys.dont_write_bytecode
sys.dont_write_bytecode = True
sys.path.insert(0, str(BUNDLE))
try:
    import volumes as _wire
    _check(Path(_wire.__file__).resolve() == BUNDLE / "volumes.py", "Unexpected volumes module")
    Volume, bundle_digest = _wire.Volume, _wire.bundle_digest
    pins_header, validate_stream = _wire.pins_header, _wire.validate_stream
finally:
    sys.path.pop(0)
    sys.dont_write_bytecode = _bytecode


def _unique(items):
    mapping = dict(items)
    _check(len(items) == len(mapping), "Duplicate JSON field")
    return mapping


def read_verified_json(path, expected):
    result = json.loads(_pinned(path, expected), object_pairs_hook=_unique)
    _check(type(result) is dict, "Expected a JSON object")
    return result


def _member(path):
    path = Path(path)
    if not path.is_absolute():
        path = ROOT / path
    _check(path.is_relative_to(ROOT), "Image outside BloodRose")
    relative = path.relative_to(ROOT).as_posix()
    _check(relative and all(re.fullmatch(r"[A-Za-z0-9_.+-]+", p) and p not in (".","..")
                            for p in relative.split("/")), "Nonportable image path")
    # Reject links or junctions before descending into them.
    current = ROOT
    for part in path.relative_to(ROOT).parts:
        current = current / part
        _check(not current.is_symlink() and not getattr(current, "is_junction", lambda: False)(),
               "Linked image path")
    _check(path.resolve(strict=True) == path and path.is_file(), "Unexpected physical volume path")
    return path


def _roles(graphics_path, graphics_sha):
    vm = read_verified_json(VM / "prepared.json", GUEST)
    cb = read_verified_json(CALLBACK / "verification.json", CALLBACK_SHA)
    _check(vm["full_product"] and tuple(vm["volumes"]) == ROLES and cb["verified"] and
           cb["comparison"]["verified"] and cb["replacement"]["sha256"] == vm["callback_writer"] and
           cb["image_sha256"] == vm["volumes"]["private-graphics"]["sha256"] and
           cb["image"] == "surfaceflinger-private-libgui.erofs.img", "Unexpected candidate #38")
    paths = (_wire.VOLUMES[0].path, _wire.VOLUMES[1].path, ROOT / "donor/product_a.img",
             GRAPHICS38, CALLBACK / cb["image"])
    reference = tuple(Volume(name, p, vm["volumes"][name]["bytes"], vm["volumes"][name]["sha256"], witness)
                      for name, p, witness in zip(ROLES, paths, WITNESSES, strict=True))
    _check(pins_header(reference).encode("ascii") == _pinned(VM / "source/volume_pins.h", PINS) and
           vm["bundle_sha256"] == bundle_digest(reference) and
           vm["bundle_bytes"] == sum(v.size for v in reference), "Candidate #38 pin mismatch")
    image = _member(graphics_path)
    graphics = Volume("graphics", image, image.stat().st_size, _sha(graphics_sha), WITNESSES[3])
    result = (*reference[:3], graphics, reference[4])
    _check(len({v.path for v in result}) == 5 and len({v.sha for v in result}) == 5 and
           sum(v.size for v in result) <= LIMIT, "Repeated or oversized UI volumes")
    for v in result:
        _check(_member(v.path).stat().st_size == v.size and v.size >= 4096 and v.size % 4096 == 0,
               f"Invalid file size: {v.name}")
    return result


def prepare_volumes(graphics_path, graphics_sha):
    """Return five Volume objects after fully hashing all files, including the caller's graphics pin."""
    selected = _roles(graphics_path, graphics_sha)
    for v in selected:
        with v.path.open("rb") as stream:
            validate_stream(v, stream)
    return selected


def manifest_for(volumes):
    items = tuple(volumes)
    _check(len(items) == 5 and items == _roles(items[3].path, items[3].sha), "Wrong full-product pins")
    return {"bundle_sha256": bundle_digest(items), "bundle_bytes": sum(v.size for v in items),
            "volumes": [{"name":v.name, "path":v.path.relative_to(ROOT).as_posix(), "bytes":v.size,
                         "sha256":v.sha, "witness":v.witness} for v in items]}


def write_manifest(path, volumes):
    """Create a new file only. Its pin includes the final LF on both operating systems."""
    path = Path(path).absolute()
    _check(path.parent.resolve(strict=True).is_relative_to(ROOT) and not path.is_symlink(),
           "Use a new manifest in BloodRose")
    body = (json.dumps(manifest_for(volumes), indent=2) + "\n").encode("ascii")
    with path.open("xb") as out:
        out.write(body)
    return sha256(body).hexdigest()


def load_manifest(manifest, manifest_sha):
    """Validate sealed metadata. The transport must still open_checked() before any USB use."""
    contents = read_verified_json(manifest, manifest_sha)
    items = contents.get("volumes")
    _check(type(items) is list and len(items) == 5 and type(contents.get("bundle_bytes")) is int and
           all(type(row) is dict and type(row.get("bytes")) is int for row in items), "Malformed volume list")
    g = items[3]
    relative = g.get("path")
    _check(type(relative) is str and not PurePosixPath(relative).is_absolute() and
           re.fullmatch(r"[A-Za-z0-9_+./-]+", relative) and ".." not in relative.split("/"),
           "Unexpected graphics path")
    result = _roles(ROOT / relative, g.get("sha256"))
    _check(contents == manifest_for(result), "Wrong volume order, metadata, digest, size or witness")
    return result


def load_pins(manifest, manifest_sha, receipt, receipt_sha):
    """Keep the #22 load_pins signature. Bind both the C header and the manifest to the receipt."""
    selected = load_manifest(manifest, manifest_sha)
    compiled = read_verified_json(receipt, receipt_sha)
    _check(compiled.get("manifest_sha256") == manifest_sha and
           compiled.get("provisional_bundle_sha256") == bundle_digest(selected) and
           type(compiled.get("provisional_bundle_bytes")) is int and
           compiled["provisional_bundle_bytes"] == sum(v.size for v in selected) and
           compiled.get("pinned_source_sha256", {}).get("volume_pins.h") ==
           sha256(pins_header(selected).encode("ascii")).hexdigest(), "Mismatch with launcher receipt")
    return selected
