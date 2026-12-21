"""Build only the offline HWC diagnostic. No image, transport or phone operations."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory

from render_present import BASE, HERE, E_SHA, FILES, SOURCE, TABLE_SHA, baseline, checked, digest, imports, instrument, needed

LINK = "55186a67a05341287b8f26408fc8b009cb61da4b63f2e5bec459af1d167a42fd"


def build(destination):
    if destination.parent != HERE or destination.exists():
        raise ValueError("Choose a fresh local output path")
    recipe = checked(BASE / "link-01/build.json", LINK)
    with TemporaryDirectory(prefix="br-hwc-cost-") as tmp:
        root = Path(tmp)
        src = root / "hwc3"
        original = baseline(src)
        before = {p.name: digest(p) for p in src.iterdir() if p.is_file()}
        instrument(src)
        changes = sorted(p.name for p in src.iterdir() if p.is_file() and digest(p) != before.get(p.name))
        if changes != sorted(FILES):
            raise ValueError(changes)

        def compile_object(entry):
            cmd = [s.replace(str(SOURCE), str(src)) for s in entry["command"]]
            pos = cmd.index("-o") + 1
            old = Path(cmd[pos])
            if digest(old) != entry["sha256"] or old.name != entry["object"]:
                raise ValueError("Unexpected base object")
            obj = root / old.name
            cmd[pos] = str(obj)
            subprocess.run(cmd, check=True)
            return old, obj

        link = list(recipe["command"])
        if len(recipe["recompiled"]) != 28 or "-Wl,--no-undefined" not in link:
            raise ValueError("Unexpected linker recipe")
        early = {"GuestFrameComposer.o", "DrmDisplay.o", "DrmBuffer.o", "DrmClient.o"}
        order = sorted(recipe["recompiled"], key=lambda item: item["object"] not in early)
        with ThreadPoolExecutor(max_workers=2) as pool:
            for old, obj in pool.map(compile_object, order):
                link[link.index(str(old))] = str(obj)
                print(obj.name, flush=True)
        binary = root / original.name
        link[link.index("-o") + 1] = str(binary)
        subprocess.run(link, check=True)
        headers = subprocess.check_output(["llvm-readelf-19", "-hlW", binary], text=True)
        symbols = imports(binary)
        if (needed(binary) != needed(original) or symbols != imports(original)
                or "/system/bin/linker64" not in headers or "AArch64" not in headers
                or any("RWE" in row for row in headers.splitlines() if " LOAD " in row)
                or binary.read_bytes().count(b"BRHWCOST/1 n=") != 1
                or binary.read_bytes().count(b"BRPRESENT/1 n=") != 1):
            raise ValueError(("Unexpected dynamic dependencies or trace", symbols ^ imports(original)))
        receipt = {"scope": "Offline guest HWC present and flush diagnostics only", "architecture": "AArch64", "binary": binary.name,
                   "parent_sha256": E_SHA, "baseline_sha256": E_SHA,
                   "candidate_sha256": digest(binary), "link_recipe_sha256": LINK,
                   "translation_units": len(order), "unchanged_dynamic_imports": len(symbols),
                   "unchanged_needed": True, "fingerprint_table_sha256": TABLE_SHA,
                   "source_sha256": {name: digest(src / name) for name in FILES},
                   "trace_prefixes": ["BRHWCOST/1", "BRPRESENT/1"], "max_records_each": 128, "clock": "std::chrono::steady_clock ns",
                   "device_used": False, "vm_used": False}
        with TemporaryDirectory(dir=HERE) as work:
            stage = Path(work) / "output"
            review = stage / "review-source"
            review.mkdir(parents=True)
            for name in FILES:
                shutil.copyfile(src / name, review / name)
            shutil.copyfile(binary, stage / binary.name)
            (stage / "build.json").write_text(json.dumps(receipt, indent=2) + "\n")
            stage.rename(destination)
        print(json.dumps(receipt))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    build(parser.parse_args().output.resolve())
