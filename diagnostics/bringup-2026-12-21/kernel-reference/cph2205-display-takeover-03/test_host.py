#!/usr/bin/env python3
import hashlib
import json
from pathlib import Path
import subprocess
import tempfile

HERE = Path(__file__).resolve().parent
FIRST = HERE.parent / "cph2205-display-takeover-01"
PREVIOUS = HERE.parent / "cph2205-display-takeover-02"


def run(*args):
    return subprocess.check_output(args, text=True).strip()


def main():
    work = HERE.parent.parent
    path = work / "physical-kernel16-display-handoff-01/display-handoff.jsonl"
    records = [json.loads(line) for line in path.read_text().splitlines()]
    actual, = [record["fields"] for record in records if record["event"] == "driver_state"]
    assert [actual[k] for k in ("outcome","bank","offset","expected","observed")] == [
        "profile-mismatch","2","030","000031ff","000021ff"]
    model = (FIRST / "test_profile.c").read_text()
    with tempfile.TemporaryDirectory(prefix="br17-host-") as t:
        folder = Path(t)
        (folder / "register-model.h").write_text(model[model.index("struct model {"):model.index("int main(void)")])
        flags = ["gcc","-std=gnu11","-O2","-Wall","-Werror","-fsanitize=undefined,address",
                 "-I"+str(HERE),"-I"+str(PREVIOUS),"-I"+str(folder)]
        run(*flags, HERE / "test_extended.c", "-o", folder / "tests")
        result = run(folder / "tests")
        # Reuse the exact production glyph/alpha helpers and the #16 control
        # regression suite, against this version's updated profile.
        source = (HERE / "control.h").read_text()
        prev = (PREVIOUS / "control.h").read_text()
        s = source[:source.index("static void br_control_execute(")]
        assert s == prev[:prev.index("static void br_control_execute(")]
        cmd = source[source.index("static bool br_cmdline_one"):source.index("/* Take a read-only")]
        alpha = source[source.index("static const char *br_make_transparent"):source.index("static void br_control_execute(")]
        (folder / "control-functions.h").write_text(cmd + alpha)
        run(*flags, PREVIOUS / "test_control.c", "-o", folder / "glyphs")
        glyphs = run(folder / "glyphs")
        drv = folder / "simpledrm.c"
        run("python3", HERE / "render.py", "--source",work / "software-hwc-cuttlefish-01/ack.simpledrm.c",
            "--output", drv)
        sha = hashlib.sha256(drv.read_bytes()).hexdigest()
    receipt = dict(passed=True, source_sha256=sha, registers_histogram=result,
        inherited_transparency_tests=glyphs, physical_16_receipt_sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
        register_snapshot_max_capacity=1250, response_capacity=2048,
        sanitizer="GCC ASan + UBSan", hardware_accessed=False)
    (HERE / "host-verification.json").write_text(json.dumps(receipt, indent=2)+"\n")
    print(json.dumps(receipt))


if __name__ == "__main__":
    main()
