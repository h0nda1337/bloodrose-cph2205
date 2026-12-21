"""Compile only the new recovery statistic into an offline copy of the tested policy."""
import argparse
from collections import Counter
import json
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "software-hwc-cuttlefish-01"))
import build_simpledrm_graphics_policy as graphics
from build_simpledrm_graphics_policy import jit

OLD_SHA = "ec2dda32dc75b88ac539b8de52eef6f9d7a4b09c1154cf7c8162422dcb36d7e1"
OLD = HERE.parent / "drm-cadence-01/policy-01/cadence.policy30"
TYPE = "bloodrose_input_status"


def build(out):
    if out.exists() or out.parent != HERE or jit.sha256(OLD) != OLD_SHA:
        raise ValueError("Expected the #29 policy and a fresh output beside this script")
    with TemporaryDirectory(prefix="br-cadence-policy-") as temp:
        work = Path(temp)
        sandbox = work / "root"
        manifest = json.loads((jit.AUDIT / "compiler-provenance.json").read_bytes())["files"]
        inventory = json.loads((jit.AUDIT / "inventory.json").read_bytes())
        inputs = {f"inputs/{n}": inventory["inputs"][n] for n in
                  inventory["compile_order"]["moto_framework_oppo_vendor31_known_inputs"]}
        for name, info in (manifest | inputs).items():
            src = jit.AUDIT / "rootfs" / name
            if jit.sha256(src) != info["sha256"]:
                raise ValueError(f"Input differs: {name}")
            dst = sandbox / name
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(src, dst)
            if name in manifest:
                dst.chmod(0o755)
        for name in ("dev", "linkerconfig", "out"):
            (sandbox / name).mkdir()
        fragment = (HERE.parent / "drm-cadence-01/cadence.cil").read_text() + "\n" + (HERE / "status.cil").read_text()
        (sandbox / "inputs/cuttlefish-graphics-jit.cil").write_text(jit.FRAGMENT + graphics.fragment() + fragment)
        subprocess.run(["unshare", "--user", "--map-root-user", "--mount", "--net", "--pid", "--fork",
                        "--kill-child=SIGKILL", sys.executable, str(Path(jit.__file__).resolve()),
                        "--worker", sandbox], check=True, capture_output=True)
        new = sandbox / "out" / jit.OUTPUT_NAME
        base = Counter(jit.to_conf(OLD, work / "before.conf"))
        candidate = Counter(jit.to_conf(new, work / "after.conf"))
        added = sorted((candidate-base).elements())
        removed = sorted((base-candidate).elements())
        expected = {"type " + TYPE + ";",
                    "allow init " + TYPE + ":file { write getattr open };",
                    'genfscon sysfs "/kernel/' + TYPE + '" u:object_r:' + TYPE + ":s0 - s0"}
        if removed or set(added) != expected or len(added) != len(expected):
            raise ValueError(f"Policy diff differs from the dedicated write-only interface: {added} / {removed}")
        with TemporaryDirectory(dir=HERE) as tmp:
            stage = Path(tmp) / "out"
            stage.mkdir()
            shutil.copyfile(new, stage / "status.policy30")
            proof = {"baseline_sha256": OLD_SHA, "candidate_sha256": jit.sha256(new), "bytes": new.stat().st_size,
                     "added": added, "removed": removed, "policy_loaded": False,
                     "existing_object_permission_changes": 0, "new_type_has_no_attributes": True}
            (stage / "verification.json").write_text(json.dumps(proof, indent=2) + "\n")
            stage.rename(out)
        print(json.dumps(proof, indent=2))


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--output", required=True, type=Path)
    build(p.parse_args().output.resolve())
