"""Build an isolated physical observation launcher for the #18 measurement kernel."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
BASE = ROOT / "physical-callback-compat17-01/compile-01"
BASE_RECEIPT = "8659720d140a92960909bc7e3d0a01f2edced28293009026901093a3852da88b"
BASE_MANIFEST = "4fdc015f6ac41098ef2f67528e3c5da5d22aa2405fcc7b685dc6697358c561dc"
POLICY_SHA = "ec2dda32dc75b88ac539b8de52eef6f9d7a4b09c1154cf7c8162422dcb36d7e1"
sys.path.insert(0, str(ROOT / "kernel14-physical-launcher-01"))
from build import read_pinned, replace_once, zig_path, ZIG
from transport import load_manifest
from volumes import bundle_digest, pins_header, validate_stream


def build(args):
    if args.output.exists() or args.output.parent.resolve() != HERE:
        raise ValueError("Use a fresh output beside the script")
    base = json.loads(read_pinned(BASE / "compile.json", BASE_RECEIPT))
    volumes = load_manifest(args.manifest, args.manifest_sha256)
    old = load_manifest(BASE / "manifest.json", BASE_MANIFEST)
    for before, selected in zip(old, volumes, strict=True):
        if selected != before and selected.name != "graphics":
            raise ValueError("A/B changes only the composer image")
        with selected.path.open("rb") as stream:
            validate_stream(selected, stream)
    policy = read_pinned(HERE / "policy-01/cadence.policy30", POLICY_SHA)
    prior = base["pinned_source_sha256"]
    src = {name: read_pinned(BASE / "source" / name, pin) for name,pin in prior.items()}
    def patch(file, before, after):
        src[file] = replace_once(src[file].decode(), before, after).encode()
    rd = "handoff/ram14/"
    patch(rd + "physical_entry.h", '"#17 "', '"#18 "')
    patch(rd + "physical_handoff16.h", "BEGIN kernel=17", "BEGIN kernel=18")
    patch("handoff/transition/transition.h", "1046a2188797dacf31fa786dad2cd2f84aff9d6d5f95946729e060af713c27be", POLICY_SHA)
    patch("handoff/transition/transition.h", "1222926U", f"{len(policy)}U")
    patch("handoff/supervisor.h", "#include <unistd.h>", '#include <unistd.h>\n#include "ram14/observer.h"')
    patch("handoff/supervisor.h", "int count = poll(events, 2, -1);", "int count = brcad_wait(events);")
    main = rd + "physical_main.h"
    start = src[main].decode().index("#ifdef BR_PHYSICAL_DISPLAY_REPORT")
    end = src[main].decode().index("    runtime_poweroff(result.reason", start)
    patch(main, src[main].decode()[start:end],
          "    brcad_start(transport);\n"
          "    struct handoff_report result = supervise_android(&deadline, runtime_android_pid1, &context);\n"
          "    brcad_tick(1);\n"
          '    brcad_end(result.reason == HANDOFF_EXPIRED ? "deadline" :\n'
          '              result.reason == HANDOFF_EXITED ? "exited" : "failed");\n'
          "    close(transport);\n")
    src[rd + "observer.h"] = (HERE / "observer.h").read_bytes()
    src["volume_pins.h"] = pins_header(volumes).encode("ascii")
    with TemporaryDirectory(dir=HERE) as temp:
        stage = Path(temp) / "result"
        source = stage / "source"
        for n, data in src.items():
            f = source / n
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_bytes(data)
        elf = stage / base["binary"]
        subprocess.run([str(ZIG), *base["flags"], "-I", zig_path(source),
                        zig_path(source / rd / "physical_ram14.c"), zig_path(source / "handoff/transition/transition.c"),
                        "-o", zig_path(elf)], check=True)
        elfdata = elf.read_bytes()
        esha = sha256(elfdata).hexdigest()
        if (elfdata[:6] != b"\x7fELF\x02\x01" or int.from_bytes(elfdata[18:20], "little") != 183 or
                "INTERP" in subprocess.check_output(["readelf", "-Wl", elf], text=True) or
                any(s not in elfdata for s in [POLICY_SHA.encode(), b"BRDISPLAY/2 BEGIN kernel=18",
                                                b"BRCAD/1 BEGIN", bundle_digest(volumes).encode()])):
            raise ValueError("Invalid static observing launcher")
        (stage / "provisional-self.pin").write_text(f"{len(elfdata)} {esha}\n")
        inputs = {k:sha256(v).hexdigest() for k,v in src.items()}
        proof = {"scope": "measurement-only #18 physical launcher", "physical_baseline_compile_sha256": BASE_RECEIPT,
                 "binary": elf.name, "elf_sha256": esha, "elf_bytes": len(elfdata),
                 "pinned_source_sha256": inputs, "manifest_sha256": args.manifest_sha256,
                 "provisional_bundle_sha256": bundle_digest(volumes), "provisional_bundle_bytes": sum(v.size for v in volumes),
                 "display_report": {"kernel_build": 18, "protocol": "BRDISPLAY/2", "cadence_protocol": "BRCAD/1"},
                 "policy_sha256": POLICY_SHA, "policy_bytes": len(policy), "physical_execution": False}
        (stage / "compile.json").write_text(json.dumps(proof,indent=2)+"\n")
        stage.rename(args.output)
        print(json.dumps({"elf": esha, "compile": sha256((args.output / "compile.json").read_bytes()).hexdigest()}))


if __name__ == "__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--manifest", type=Path, default=BASE/"manifest.json")
    p.add_argument("--manifest-sha256", default=BASE_MANIFEST)
    p.add_argument("--output", required=True, type=Path)
    build(p.parse_args())
