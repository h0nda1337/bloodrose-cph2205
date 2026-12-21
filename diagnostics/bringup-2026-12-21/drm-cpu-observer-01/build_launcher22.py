"""Build the #22 ARM64 observer with the verified #21 movie-cpu user space."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

from render_cpu_observer import ABI, HERE, render

CADENCE = HERE.parent / "drm-cadence-01"
sys.path.insert(0, str(CADENCE))
from prepare_run import profile
from package_pair import BASE, load_pins, read_pinned, write
from launcher import ZIG, replace_once, validate_stream, zig_path

PARENT = "1a42f34191cf2202b518c2ff8471b7bfce6610a6c6c28eb2d8b1e29316c23d83"
ABI_SHA = "79168fdfcd62467affabf22af80ca3729f83f0f8580893856bc04cd7dd01c27d"
CPU_USB = "a2d910c981573efb1218c4eba37242ac2e9ea3c2d58e54bbdbbae3ee07d71971"


def build(destination):
    if destination.parent != HERE or destination.exists():
        raise ValueError("Use an unused output directory beside this script")
    directory, pin, manifest, manifest_sha, policy_sha = profile("movie-cpu")
    if pin != PARENT or manifest != CADENCE / "graphics-vector-01/manifest.json":
        raise ValueError("Expected the #21 movie-cpu profile")
    parent = json.loads(read_pinned(directory / "compile.json", pin))
    baseline = json.loads(read_pinned(BASE / "compile.json", parent["physical_baseline_compile_sha256"]))
    if (parent["manifest_sha256"] != manifest_sha or parent["policy_sha256"] != policy_sha or
            parent["display_report"] != dict(kernel_build=21, protocol="BRDISPLAY/2",
                cadence_protocol="BRCAD/1", phase_protocol="BRBLIT/1", phase_source="br_opaque_frame",
                movie_protocol="BRMOVIE/1")):
        raise ValueError("Inconsistent E profile")
    read_pinned(CADENCE / "policy-01/cadence.policy30", policy_sha)
    read_pinned(directory / parent["binary"], parent["elf_sha256"])
    read_pinned(ABI, ABI_SHA)
    read_pinned(HERE / "cpu_usb.h", CPU_USB)
    volumes = load_pins(manifest, manifest_sha, directory / "compile.json", pin)
    if len(volumes) != 5:
        raise ValueError("Expected five volumes")
    for volume in volumes:
        with volume.path.open("rb") as stream:
            validate_stream(volume, stream)
    sources = {name: read_pinned(directory / "source" / name, digest)
               for name, digest in parent["pinned_source_sha256"].items()}
    for name, old, new in (
        ("handoff/ram14/physical_entry.h", '"#21 "', '"#22 "'),
        ("handoff/ram14/physical_handoff16.h", "BEGIN kernel=21", "BEGIN kernel=22"),
    ):
        sources[name] = replace_once(sources[name].decode(), old, new).encode()
    sources["handoff/ram14/observer.h"] = render()
    if sha256(sources["handoff/ram14/observer.h"]).hexdigest() != "63f494a71b7b4daf890774be5659a6f60fb49f043e6287f8162a698902a1ce99":
        raise ValueError("Unexpected CPU observer implementation")
    with TemporaryDirectory(dir=HERE) as tmp:
        stage = Path(tmp) / "stage"
        source = stage / "source"
        for name, data in sources.items():
            path = source / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
        target = stage / parent["binary"]
        subprocess.run([str(ZIG), *baseline["flags"], "-I", zig_path(source),
                        zig_path(source / "handoff/ram14/physical_ram14.c"),
                        zig_path(source / "handoff/transition/transition.c"),
                        "-o", zig_path(target)], cwd=tmp, check=True)
        raw = target.read_bytes()
        headers = subprocess.check_output(["readelf", "-Whl", target], text=True)
        markers = ["BRDISPLAY/2 BEGIN kernel=22", "BRCAD/1 BEGIN", "BRCAD/1 END", "BRBLIT/1 ",
                   "BRMOVIE/1 %u ", "BRMOVIE/1 unavailable", "BRCPU/1 %u ", "BRCPU/1 unavailable",
                    "u:object_r:bloodrose_recovery_cadence:s0",
                   "/sys/kernel/bloodrose_recovery_cadence", policy_sha, parent["provisional_bundle_sha256"]]
        missing = [tag for tag in markers if tag.encode() not in raw]
        if (raw[:6] != b"\x7fELF\x02\x01" or int.from_bytes(raw[18:20], "little") != 183 or
                "AArch64" not in headers or "INTERP" in headers or "DYNAMIC" in headers or
                missing or b"BRDISPLAY/2 BEGIN kernel=21" in raw):
            raise ValueError(f"Incomplete static ARM64 CPU observer. Missing markers: {missing}")
        digest = sha256(raw).hexdigest()
        (stage / "provisional-self.pin").write_text(f"{len(raw)} {digest}\n")
        receipt = write(stage / "compile.json", parent | {
            "scope": "Sample CPU state alongside #21 movie tags. Same five volumes and CPU profiles.",
            "parent_launcher_sha256": pin,
            "pinned_source_sha256": {name: sha256(data).hexdigest() for name, data in sources.items()},
            "display_report": parent["display_report"] | {"kernel_build": 22, "cpu_protocol": "BRCPU/1"},
            "cpu_record_sha256": ABI_SHA,
            "cpu_usb_sha256": CPU_USB,
            "elf_sha256": digest, "elf_bytes": len(raw),
            "physical_execution": False,
        })
        load_pins(manifest, manifest_sha, stage / "compile.json", receipt)
        stage.rename(destination)
        print(json.dumps(dict(elf_sha256=digest, receipt_sha256=receipt, elf_bytes=len(raw),
                              manifest_sha256=manifest_sha, validated_volumes=len(volumes))))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    build(parser.parse_args().output.resolve())
