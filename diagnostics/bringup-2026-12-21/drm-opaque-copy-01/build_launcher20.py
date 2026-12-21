"""Compile an isolated #20 launcher from the sealed #19 E volume set."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

HERE = Path(__file__).resolve().parent
CADENCE = HERE.parent / "drm-cadence-01"
sys.path.insert(0, str(CADENCE))
from prepare_run import profile
from package_pair import BASE, load_pins, read_pinned, write
from launcher import ZIG, replace_once, validate_stream, zig_path


def build(destination):
    if destination.parent != HERE or destination.exists():
        raise ValueError("Choose a fresh #20 launcher directory beside the script")
    directory, pin, manifest, manifest_sha, policy_sha = profile("phase-vector")
    parent = json.loads(read_pinned(directory / "compile.json", pin))
    base = json.loads(read_pinned(BASE / "compile.json", parent["physical_baseline_compile_sha256"]))
    if (parent["policy_sha256"] != policy_sha or parent["manifest_sha256"] != manifest_sha or
            parent["display_report"]["kernel_build"] != 19 or parent["display_report"]["phase_protocol"] != "BRBLIT/1"):
        raise ValueError("Expected the sealed #19 E phase launcher")
    read_pinned(CADENCE / "policy-01/cadence.policy30", policy_sha)
    for volume in load_pins(manifest, manifest_sha, directory / "compile.json", pin):
        with volume.path.open("rb") as stream:
            validate_stream(volume, stream)
    sources = {name: read_pinned(directory / "source" / name, digest)
               for name, digest in parent["pinned_source_sha256"].items()}
    for name, old, new in (
        ("handoff/ram14/physical_entry.h", '"#19 "', '"#20 "'),
        ("handoff/ram14/physical_handoff16.h", "BEGIN kernel=19", "BEGIN kernel=20"),
    ):
        sources[name] = replace_once(sources[name].decode(), old, new).encode()

    with TemporaryDirectory(dir=HERE) as tmp:
        stage = Path(tmp) / "stage"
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
                   policy_sha.encode(), parent["provisional_bundle_sha256"].encode()]
        if ("AArch64" not in headers or "INTERP" in headers or any(tag not in raw for tag in markers) or
                b"BRDISPLAY/2 BEGIN kernel=19" in raw):
            raise ValueError("Incomplete #20 phase launcher")
        digest = sha256(raw).hexdigest()
        (stage / "provisional-self.pin").write_text(f"{len(raw)} {digest}\n")
        receipt = write(stage / "compile.json", parent | {
            "scope": "Observe the #20 opaque copy path with the unchanged E volume set",
            "parent_launcher_sha256": pin,
            "pinned_source_sha256": {name: sha256(data).hexdigest() for name, data in sources.items()},
            "display_report": parent["display_report"] | {"kernel_build": 20, "phase_source": "br_opaque_frame"},
            "elf_sha256": digest, "elf_bytes": len(raw),
            "physical_execution": False,
        })
        load_pins(manifest, manifest_sha, stage / "compile.json", receipt)
        stage.rename(destination)
        print(json.dumps({"elf_sha256": digest, "receipt_sha256": receipt}))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    build(parser.parse_args().output.resolve())
