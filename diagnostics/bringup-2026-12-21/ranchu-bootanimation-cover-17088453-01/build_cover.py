#!/usr/bin/env python3
"""Rebuild the only changed composer translation unit against the validated #33 objects."""
import hashlib
import json
import shutil
import subprocess
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
BASE = Path("/opt/bloodrose/build/ranchu-bootanimation-scanout-palette-17088453-01")
ELF = "android.hardware.graphics.composer3-service.ranchu"
BASE_HASH = "e0ffc24f39b5c8c840432bbc1fb65b2f0ee18794e51bcc86fd6616a71b96e9a6"


def sha(path):
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def run(*command):
    return subprocess.check_output(command, text=True)


def replace(text, old, new):
    assert text.count(old) == 1, old
    return text.replace(old, new)


def main():
    src = BASE / "source/goldfish-opengl/system/hwc3"
    parent = json.loads((BASE / "link-01/build.json").read_text())
    assert sha(BASE / "link-01" / ELF) == parent["candidate"]["sha256"] == BASE_HASH
    assert sha(src / "BootScanoutPalette.h") == "3d9076f98690e2bed7dc3be9dd0d8603265ab67ea8049ece939560c877a74c57"
    assert sha(src / "DrmBuffer.cpp") == "f2337dd7a57f23262dcc4cf940190172f236b43dae234a1c9f0e3b7a69d7e3eb"
    assert [p.name for p in src.glob("*.cpp") if '"BootScanoutPalette.h"' in p.read_text()] == ["DrmBuffer.cpp"]
    out = HERE / "artifacts-01"
    out.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="br-logo-cover-") as scratch:
        local = Path(scratch)
        hwc = local / "hwc3"
        shutil.copytree(src, hwc)
        shutil.copy2(HERE / "BootMovieCover.h", hwc)
        palette = hwc / "BootScanoutPalette.h"
        source = replace(palette.read_text(), '#include "bootanimation-rgb-fingerprints.h"',
                         '#include "BootMovieCover.h"\n#include "bootanimation-rgb-fingerprints.h"')
        source = replace(source, "Exterior, Content, Applied }", "Exterior, Content, Applied, Covered }")
        anchor = "  for (uint32_t y = 0; y < movieHeight; ++y) {\n    uint8_t* row"
        source = replace(source, anchor, """  if (width == 1080 && height == 2400) {
    CoverKnownMotorolaMovie(ownedDestination, pitch);
    return ContentTint::Covered;
  }
""" + anchor)
        palette.write_text(source)
        buffer = hwc / "DrmBuffer.cpp"
        source = replace(buffer.read_text(), "unsigned> counts[5]", "unsigned> counts[6]")
        source = replace(source, '"swap_rb_exact_movie"}', '"swap_rb_exact_movie", "swap_rb_exact_movie_cover"}')
        buffer.write_text(source)
        reports = parent["recompiled"]
        assert len(reports) == 28
        for report in reports:
            obj = BASE / "objects-01" / report["object"]
            assert sha(obj) == report["sha256"]
        report, = (r for r in reports if r["object"] == "DrmBuffer.o")
        obj = local / "DrmBuffer.o"
        compile_command = list(report["command"])
        compile_command[compile_command.index("-c") + 1] = str(buffer)
        compile_command[compile_command.index("-o") + 1] = str(obj)
        run(*compile_command)
        link = list(parent["command"])
        link[link.index(str(BASE / "objects-01" / report["object"]))] = str(obj)
        binary = local / ELF
        link[link.index("-o") + 1] = str(binary)
        run(*link)
        def needed(binary):
            return [line.split("Shared library:", 1)[1] for line in run("llvm-readelf-19", "-dW", binary).splitlines() if "(NEEDED)" in line]
        assert needed(binary) == needed(BASE / "link-01" / ELF)
        headers = run("llvm-readelf-19", "-hlW", binary)
        assert "AArch64" in headers and "/system/bin/linker64" in headers
        assert not any("RWE" in line for line in headers.splitlines() if " LOAD " in line)
        assert "-Wl,--no-undefined" in link
        review = out / "review-source"
        review.mkdir(exist_ok=True)
        for filename in ["BootMovieCover.h", "BootScanoutPalette.h", "DrmBuffer.cpp"]:
            shutil.copy2(hwc / filename, review)
        result = dict(parent=BASE_HASH, candidate_sha256=sha(binary), binary=ELF,
                      bytes=binary.stat().st_size, compiler=compile_command, linker=link,
                      changed_unit="DrmBuffer.cpp", reused_verified_objects=27,
                      android_api=34, architecture="AArch64", same_dependencies=True,
                      source_sha256={p.name: sha(p) for p in review.iterdir()})
        shutil.copy2(binary, out / ELF)
        (out / "build.json").write_text(json.dumps(result, indent=2) + "\n")
        print(result["candidate_sha256"], out / ELF)


if __name__ == "__main__":
    main()
