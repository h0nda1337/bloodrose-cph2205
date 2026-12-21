"""Compile one isolated ARM64 driver object using #17's stored kernel flags."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import shlex
import subprocess
from tempfile import TemporaryDirectory

from render import HERE, render

CACHE = Path("/opt/bloodrose/build/kernel17-display-handoff-01/out-copy")
CMD = CACHE / "drivers/gpu/drm/tiny/.simpledrm.o.cmd"
BASE = HERE.parent / "kernel-build/kernel17-display-handoff-01/simpledrm.c"


def build(out):
    if out.exists() or out.parent != HERE:
        raise ValueError("Choose a fresh output folder next to the script")
    with TemporaryDirectory(dir=HERE) as temp:
        stage = Path(temp) / "result"
        stage.mkdir()
        source = stage / "simpledrm.c"
        source.write_text(render(BASE.read_bytes()))
        target = stage / "simpledrm.o"
        cmd = shlex.split(CMD.read_text().splitlines()[0].split(" := ", 1)[1])
        old = cmd.index("-o") + 1
        if (cmd[old] != "drivers/gpu/drm/tiny/simpledrm.o" or not cmd[old + 1].endswith("/tiny/simpledrm.c")
                or "-Werror" not in cmd or "--target=aarch64-linux-gnu" not in cmd):
            raise ValueError("Cross compiler flags differ from #17")
        cmd[old:old + 2] = [str(target), str(source)]
        dep = next(i for i,item in enumerate(cmd) if item.startswith("-Wp,-MMD,"))
        del cmd[dep]
        subprocess.run(cmd, cwd=CACHE, check=True)
        headers = subprocess.check_output(["llvm-readelf-19", "--file-header", target], text=True)
        symbols = subprocess.check_output(["llvm-nm-19", target], text=True)
        if "AArch64" not in headers or any(name not in symbols for name in
                ("br_cadence_show", "br_cadence_ns", "simpledrm_primary_plane_helper_atomic_update")):
            raise ValueError("Missing ARM64 cadence implementation")
        proof = {"source_sha256": sha256(source.read_bytes()).hexdigest(),
                 "object_sha256": sha256(target.read_bytes()).hexdigest(),
                 "baseline_build_command_sha256": sha256(CMD.read_bytes()).hexdigest(),
                 "kernel_linked": False, "physical_execution": False}
        (stage / "compile.json").write_text(json.dumps(proof, indent=2) + "\n")
        stage.rename(out)
        print(json.dumps(proof, indent=2))


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--output", required=True, type=Path)
    build(p.parse_args().output.resolve())
