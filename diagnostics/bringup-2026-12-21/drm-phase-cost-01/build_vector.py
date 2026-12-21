"""Rebuild #19 changing only the embedded volume pins for composer E."""

import argparse
from hashlib import sha256
import json
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

from build_launcher import BASE, CADENCE, HERE, POLICY_SHA, ZIG, load_pins, read_pinned, validate_stream, write, zig_path
from prepare_run import profile
from transport import load_manifest
from volumes import bundle_digest, pins_header

GRAPHICS = CADENCE / "graphics-vector-01"
MANIFEST_SHA = "3961c2a8a61fbeee75827f843deea797cd2c797be5e36a22c7277d90b32bb6f2"
COMPOSER_SHA = "80dc399e427aca67c313b73d142a809938af345f0527e7a4c6653b192ab7c8cd"
VERIFY_SHA = "2d637c9367673cdc4e2aa97e4ce0e49deaee8404281d5c5e03e719cf73e977de"


def build(destination):
    if destination.parent != HERE or destination.exists():
        raise ValueError("Choose a fresh launcher directory inside the phase experiment")
    directory, pin, manifest, manifest_sha, _ = profile("phase")
    proof = json.loads(read_pinned(directory / "compile.json", pin))
    flags = json.loads(read_pinned(BASE / "compile.json", proof["physical_baseline_compile_sha256"]))["flags"]
    prior = load_pins(manifest, manifest_sha, directory / "compile.json", pin)
    volumes = load_manifest(GRAPHICS / "manifest.json", MANIFEST_SHA)
    delta = json.loads(read_pinned(GRAPHICS / "verification.json", VERIFY_SHA))
    if ([v.name for old, v in zip(prior, volumes, strict=True) if old != v] != ["graphics"] or
            delta["manifest_sha256"] != MANIFEST_SHA or delta["composer_sha256"] != COMPOSER_SHA or
            delta["baseline_graphics_sha256"] != prior[3].sha or delta["graphics_sha256"] != volumes[3].sha or
            delta["bundle_sha256"] != bundle_digest(volumes) or not delta["fsck_verified"] or
            not delta["comparison"]["verified"] or proof["policy_sha256"] != POLICY_SHA):
        raise ValueError("Mismatch in the D/E compositor comparison or policy")
    for volume in volumes:
        with volume.path.open("rb") as stream:
            validate_stream(volume, stream)
    read_pinned(CADENCE / "policy-01/cadence.policy30", POLICY_SHA)
    sources = {name: read_pinned(directory / "source" / name, digest)
               for name, digest in proof["pinned_source_sha256"].items()}
    if sources["volume_pins.h"] != pins_header(prior).encode("ascii"):
        raise ValueError("The previous launcher does not describe D")
    sources["volume_pins.h"] = pins_header(volumes).encode("ascii")

    with TemporaryDirectory(dir=HERE) as tmp:
        stage = Path(tmp) / "result"
        source = stage / "source"
        for name, data in sources.items():
            entry = source / name
            entry.parent.mkdir(parents=True, exist_ok=True)
            entry.write_bytes(data)
        target = stage / proof["binary"]
        subprocess.run([str(ZIG), *flags, "-I", zig_path(source),
                        zig_path(source / "handoff/ram14/physical_ram14.c"),
                        zig_path(source / "handoff/transition/transition.c"),
                        "-o", zig_path(target)], check=True)
        raw = target.read_bytes()
        headers = subprocess.check_output(["readelf", "-hl", target], text=True)
        markers = [b"BRDISPLAY/2 BEGIN kernel=19", b"BRCAD/1 END", b"BRBLIT/1 ",
                   POLICY_SHA.encode(), volumes[3].sha.encode(), bundle_digest(volumes).encode()]
        if ("AArch64" not in headers or "INTERP" in headers or any(tag not in raw for tag in markers) or
                prior[3].sha.encode() in raw or bundle_digest(prior).encode() in raw):
            raise ValueError("Incomplete or mixed D/E launcher")
        digest = sha256(raw).hexdigest()
        (stage / "provisional-self.pin").write_text(f"{len(raw)} {digest}\n")
        receipt = write(stage / "compile.json", proof | {
            "scope": "Measurement-only #19 observer for composer E",
            "parent_launcher_sha256": pin,
            "manifest_sha256": MANIFEST_SHA,
            "provisional_bundle_bytes": sum(v.size for v in volumes),
            "provisional_bundle_sha256": bundle_digest(volumes),
            "pinned_source_sha256": {name: sha256(data).hexdigest() for name, data in sources.items()},
            "elf_sha256": digest, "elf_bytes": len(raw),
            "physical_execution": False,
        })
        load_pins(GRAPHICS / "manifest.json", MANIFEST_SHA, stage / "compile.json", receipt)
        stage.rename(destination)
        print(json.dumps({"elf_sha256": digest, "receipt_sha256": receipt}))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    build(parser.parse_args().output.resolve())
