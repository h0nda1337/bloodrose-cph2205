"""Link the optional platform SHA provider into a separate composer candidate."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory

from render import render

HERE = Path(__file__).resolve().parent
BASE = HERE.parent / "ranchu-bootanimation-cover-17088453-01/artifacts-01"
ANDROID = Path("/opt/bloodrose/build/ranchu-bootanimation-scanout-palette-17088453-01")
PHYSICAL_SHA = "4bd6930bf127aa1821623411d9e58782993b1db0e889595c6835fb0e415ed237"
PROVIDER = Path("/opt/bloodrose/erofs-vndk31-01/tree-vndk31/system/lib64/libcrypto.so")
PROVIDER_SHA = "52df2e2f8f6025cb4d9d102d5cde04ced7cba8167601f54b4afc2f4d49ebc56d"


def sha(path):
    return sha256(path.read_bytes()).hexdigest()


def needed(path):
    table = subprocess.check_output(["llvm-readelf-19", "-dW", path], text=True)
    return [s.split("Shared library: ")[1] for s in table.splitlines() if "(NEEDED)" in s]


def build(destination):
    receipt = BASE / "build.json"
    if sha(receipt) != "7d4758cb0dad293a9f51c462c531e5615d52cebc568991f8a1e422282dbd22f8":
        raise ValueError("Unexpected physical baseline build receipt")
    parent = json.loads(receipt.read_bytes())
    binary_name = parent["binary"]
    if sha(BASE / binary_name) != PHYSICAL_SHA or sha(PROVIDER) != PROVIDER_SHA:
        raise ValueError("Unexpected composer or Android crypto library")
    review = BASE / "review-source"
    for name, pin in parent["source_sha256"].items():
        if sha(review / name) != pin:
            raise ValueError(f"Original source differs: {name}")
    objects = json.loads((ANDROID / "link-01/build.json").read_bytes())["recompiled"]
    unchanged = [item for item in objects if item["object"] != "DrmBuffer.o"]
    if len(unchanged) != 27 or any(sha(ANDROID / "objects-01" / item["object"]) != item["sha256"] for item in unchanged):
        raise ValueError("Supporting composer objects changed")
    if destination.parent != HERE or destination.exists():
        raise ValueError("Expected a new output directory beside this file")
    with TemporaryDirectory(dir=HERE, prefix=".build-") as scratch:
        scratch = Path(scratch)
        stage = scratch / "result"
        src = stage / "review-source"
        src.mkdir(parents=True)
        palette, cover = render((review / "BootScanoutPalette.h").read_text(), (review / "BootMovieCover.h").read_text())
        (src / "BootScanoutPalette.h").write_text(palette)
        (src / "BootMovieCover.h").write_text(cover)
        shutil.copy2(HERE / "MovieSystemSha256.h", src)
        shutil.copy2(review / "DrmBuffer.cpp", src)
        compile = list(parent["compiler"])
        # The original build compiled in a private copy of this directory.
        hwc = ANDROID / "source/goldfish-opengl/system/hwc3"
        compile.insert(compile.index("-c"), f"-I{hwc}")
        compile[compile.index("-c") + 1] = str(src / "DrmBuffer.cpp")
        old_obj = compile[compile.index("-o") + 1]
        replacement = str(scratch / "DrmBuffer.o")
        compile[compile.index("-o") + 1] = replacement
        subprocess.run(compile, check=True)
        link = list(parent["linker"])
        assert "-Wl,--no-undefined" in link
        link[link.index(old_obj)] = replacement
        elf = stage / binary_name
        link[link.index("-o") + 1] = str(elf)
        subprocess.run(link, check=True)
        # The original --as-needed link omitted libdl from direct NEEDED. It
        # already serves dependencies in the same Bionic runtime.
        dependency_delta = sorted(set(needed(elf)) - set(needed(BASE / binary_name)))
        if (dependency_delta != ["[libdl.so]"] or
                [n for n in needed(elf) if n != "[libdl.so]"] != needed(BASE / binary_name)):
            raise ValueError(f"Unexpected composer dependency delta: {dependency_delta}")
        elfinfo = subprocess.check_output(["llvm-readelf-19", "-hlW", elf], text=True)
        if ("AArch64" not in elfinfo or "/system/bin/linker64" not in elfinfo or
                any("RWE" in s for s in elfinfo.splitlines() if " LOAD " in s)):
            raise ValueError("Unexpected ARM64 ELF headers")
        required = ["EVP_MD_CTX_new", "EVP_MD_CTX_free", "EVP_sha256", "EVP_DigestInit_ex",
                    "EVP_DigestUpdate", "EVP_DigestFinal_ex"]
        exported = subprocess.check_output(["llvm-readelf-19", "--dyn-syms", "--wide", PROVIDER], text=True)
        symbol_names = {line.split()[-1] for line in exported.splitlines() if "FUNC" in line and "GLOBAL" in line}
        if not set(required).issubset(symbol_names):
            raise ValueError("Android provider is missing declared EVP operations")
        compiled = {"binary": binary_name, "candidate_sha256": sha(elf), "baseline_sha256": PHYSICAL_SHA,
                    "architecture": "AArch64", "android_api": 34, "additional_direct_dependencies": ["libdl.so"],
                    "physical_execution": False, "qemu_execution": False, "reused_objects": len(unchanged),
                    "source_sha256": {f.name: sha(f) for f in src.iterdir()}, "llvm_compile": compile, "llvm_link": link,
                    "private_crypto_elf_added": False, "system_provider_elf_sha256": PROVIDER_SHA,
                    "system_provider_exported_evp": required}
        (stage / "build.json").write_text(json.dumps(compiled, indent=2) + "\n")
        stage.rename(destination)
        print(compiled["candidate_sha256"])


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--output", type=Path, required=True)
    build(p.parse_args().output.resolve())
