"""Compile a separate #20 launcher for E graphics and the F bootmedia volume."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
MEDIA = ROOT / "bootanimation-early-media-01/media-01"
MEDIA_PIN = "1dfea4c9d462b478b1bb89f7506cdd4419303489a86a6a2bb52c7457c15adbaf"
DELTA_PIN = "087ee01190387fe205c82bba46b72e533d48fa260e01c5ab4d1d8deab30e1543"
sys.path.insert(0, str(ROOT / "drm-cadence-01"))
from prepare_run import profile
from package_pair import BASE, load_pins, read_pinned, write
from launcher import ZIG, load_manifest, pins_header, bundle_digest, validate_stream, zig_path


def build(destination):
    if destination.parent != HERE or destination.exists():
        raise ValueError("Choose a fresh local launcher directory")
    directory, pin, manifest, mhash, policy = profile("opaque-vector")
    parent = json.loads(read_pinned(directory / "compile.json", pin))
    base = json.loads(read_pinned(BASE / "compile.json", parent["physical_baseline_compile_sha256"]))
    read_pinned(ROOT / "drm-cadence-01/policy-01/cadence.policy30", policy)
    old = load_pins(manifest, mhash, directory / "compile.json", pin)
    new = load_manifest(MEDIA / "manifest.json", MEDIA_PIN)
    delta = json.loads(read_pinned(MEDIA / "verification.json", DELTA_PIN))
    if ([v.name for p, v in zip(old, new, strict=True) if p != v] != ["bootmedia"]
            or delta["control_manifest_sha256"] != mhash or delta["manifest_sha256"] != MEDIA_PIN
            or delta["original_image_sha256"] != old[2].sha or delta["image_sha256"] != new[2].sha
            or not delta["fsck_verified"] or not delta["comparison"]["verified"]
            or delta["target_zip_sha256"] != "c4d919da41b44bb98e360e21d366e9b35aa255bcc96ae60370eaeaa0b0c055b3"
            or parent["display_report"]["kernel_build"] != 20 or parent["policy_sha256"] != policy):
        raise ValueError("The F volume set differs from the checked #20 E variant")
    for volume in new:
        with volume.path.open("rb") as stream:
            validate_stream(volume, stream)
    sources = {name: read_pinned(directory / "source" / name, digest)
               for name, digest in parent["pinned_source_sha256"].items()}
    if sources["volume_pins.h"] != pins_header(old).encode("ascii"):
        raise ValueError("Original E volume pins differ")
    sources["volume_pins.h"] = pins_header(new).encode("ascii")
    with TemporaryDirectory(dir=HERE) as tmp:
        stage = Path(tmp) / "result"
        source = stage / "source"
        for name, data in sources.items():
            path = source / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
        target = stage / parent["binary"]
        subprocess.run([str(ZIG), *base["flags"], "-I", zig_path(source),
                        zig_path(source / "handoff/ram14/physical_ram14.c"),
                        zig_path(source / "handoff/transition/transition.c"),
                        "-o", zig_path(target)], check=True)
        raw = target.read_bytes()
        headers = subprocess.check_output(["readelf", "-hl", target], text=True)
        markers = [b"BRDISPLAY/2 BEGIN kernel=20", b"BRCAD/1 END", b"BRBLIT/1 ",
                   policy.encode(), new[2].sha.encode(), bundle_digest(new).encode()]
        if ("AArch64" not in headers or "INTERP" in headers or any(tag not in raw for tag in markers)
                or old[2].sha.encode() in raw or bundle_digest(old).encode() in raw):
            raise ValueError("Incomplete F launcher or mixed volume pins")
        digest = sha256(raw).hexdigest()
        (stage / "provisional-self.pin").write_text(f"{len(raw)} {digest}\n")
        receipt = write(stage / "compile.json", parent | {
            "scope": "Observe #20 with E graphics and losslessly recoded bootmedia (F)",
            "parent_launcher_sha256": pin, "manifest_sha256": MEDIA_PIN,
            "provisional_bundle_bytes": sum(v.size for v in new),
            "provisional_bundle_sha256": bundle_digest(new),
            "pinned_source_sha256": {name: sha256(data).hexdigest() for name, data in sources.items()},
            "elf_sha256": digest, "elf_bytes": len(raw), "physical_execution": False,
        })
        load_pins(MEDIA / "manifest.json", MEDIA_PIN, stage / "compile.json", receipt)
        stage.rename(destination)
        print(json.dumps({"elf_sha256": digest, "receipt_sha256": receipt}))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    build(parser.parse_args().output.resolve())
