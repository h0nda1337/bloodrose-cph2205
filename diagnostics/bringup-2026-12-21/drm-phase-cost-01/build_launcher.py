"""Build the #19 recovery observer from the sealed #18 pool-fixed launcher."""

import argparse
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

from render import HERE, ROOT, observer, replace_once

CADENCE = ROOT / "drm-cadence-01"
sys.path.insert(0, str(CADENCE))
from package_pair import ARMS, POLICY_SHA, load_pins, read_pinned, write
from launcher import BASE, ZIG, validate_stream, zig_path


def build(destination):
    if destination.parent != HERE or destination.exists():
        raise ValueError("Use a fresh launcher directory inside the phase experiment")
    prior = CADENCE / "launcher-pool-fixed-01"
    pin, manifest, manifest_pin = ARMS["pool-fixed"]
    previous = json.loads(read_pinned(prior / "compile.json", pin))
    flags = json.loads(read_pinned(BASE / "compile.json", previous["physical_baseline_compile_sha256"]))["flags"]
    volumes = load_pins(manifest, manifest_pin, prior / "compile.json", pin)
    for volume in volumes:
        with volume.path.open("rb") as content:
            validate_stream(volume, content)
    read_pinned(CADENCE / "policy-01/cadence.policy30", POLICY_SHA)
    if previous["manifest_sha256"] != manifest_pin or previous["policy_sha256"] != POLICY_SHA:
        raise ValueError("The previous launcher uses a different policy or volume set")
    baseline = previous["pinned_source_sha256"]
    sources = {name: read_pinned(prior / "source" / name, digest) for name, digest in baseline.items()}
    for name, before, after in (
        ("handoff/ram14/physical_entry.h", b'"#18 "', b'"#19 "'),
        ("handoff/ram14/physical_handoff16.h", b"BEGIN kernel=18", b"BEGIN kernel=19"),
    ):
        sources[name] = replace_once(sources[name], before, after)
    header = "handoff/ram14/observer.h"
    sources[header] = observer().encode()
    if sha256(sources[header]).hexdigest() != "26739f9a42d54e3b68ff46f9e94faa2297e88eb2dec462e94cc29a40558320b2":
        raise ValueError("Observer differs from the tested phase protocol")
    with TemporaryDirectory(dir=HERE) as temp:
        stage = Path(temp) / "result"
        source = stage / "source"
        for name, content in sources.items():
            path = source / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(content)
        target = stage / previous["binary"]
        subprocess.run([str(ZIG), *flags, "-I", zig_path(source),
                        zig_path(source / "handoff/ram14/physical_ram14.c"),
                        zig_path(source / "handoff/transition/transition.c"),
                        "-o", zig_path(target)], check=True)
        data = target.read_bytes()
        headers = subprocess.check_output(["readelf", "-hl", target], text=True)
        markers = [b"BRDISPLAY/2 BEGIN kernel=19", b"BRCAD/1 END", b"BRBLIT/1 ",
                   POLICY_SHA.encode(), previous["provisional_bundle_sha256"].encode()]
        if "AArch64" not in headers or "INTERP" in headers or not all(marker in data for marker in markers):
            raise ValueError("Incomplete #19 ARM64 launcher")
        digest = sha256(data).hexdigest()
        (stage / "provisional-self.pin").write_text(f"{len(data)} {digest}\n")
        proof = previous | {
            "scope": "Measurement-only #19 physical launcher with per-update blit times",
            "parent_launcher_sha256": pin,
            "elf_sha256": digest,
            "elf_bytes": len(data),
            "pinned_source_sha256": {name: sha256(raw).hexdigest() for name, raw in sources.items()},
            "display_report": previous["display_report"] | {"kernel_build": 19, "phase_protocol": "BRBLIT/1"},
            "physical_execution": False,
        }
        receipt = write(stage / "compile.json", proof)
        stage.rename(destination)
        print(json.dumps({"elf_sha256": digest, "receipt_sha256": receipt}))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True, type=Path)
    build(parser.parse_args().output.resolve())
