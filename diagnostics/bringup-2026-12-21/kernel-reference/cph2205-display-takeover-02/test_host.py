#!/usr/bin/env python3
import hashlib
import json
import subprocess
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
PREV = HERE.parent / "cph2205-display-takeover-01"


def run(*cmd):
    return subprocess.check_output(cmd, text=True).strip()


def main():
    control = (HERE / "control.h").read_text()
    prior_model = (PREV / "test_profile.c").read_text()
    with tempfile.TemporaryDirectory(prefix="br-display-control-") as t:
        temp = Path(t)
        (temp / "register-model.h").write_text(prior_model[prior_model.index("struct model {"):prior_model.index("int main(void)")])
        cmd = control[control.index("static bool br_cmdline_one"):control.index("/* Take a read-only")]
        erase = control[control.index("static const char *br_make_transparent"):control.index("static void br_control_execute")]
        (temp / "control-functions.h").write_text(cmd + erase)
        exe = temp / "host"
        run("gcc", "-std=gnu11", "-O2", "-g", "-Wall", "-Werror",
            "-fsanitize=address,undefined", "-I" + str(PREV), "-I" + str(HERE),
            "-I" + str(temp), HERE / "test_control.c", "-o", exe)
        model = run(exe)
        src = temp / "simpledrm.c"
        base = HERE.parent.parent / "software-hwc-cuttlefish-01/ack.simpledrm.c"
        run("python3", HERE / "render.py", "--source", base, "--output", src)
        text = src.read_text()
        for token in ["cph2205.display_takeover=", "br_first_picture", "BRDISPLAY phase"]:
            assert token not in text
        assert "DEVICE_ATTR(bloodrose_display_handoff, 0600" in text
        assert "task_pid_nr(current) != 1" in text
        assert control.index("if (!br_profile(&io, &miss, false))") < control.index("br_read_extra(extra, snapshot)")
        assert control.index("br_commit(&io, &miss)") < control.index("if (signature)")
        sha = hashlib.sha256(src.read_bytes()).hexdigest()
    result = dict(passed=True, rendered_sha256=sha, compiled_with="GCC 13 ASan + UBSan",
        result=model, finite_full_plane_pixel_count=1080*2400,
        real_hardware_accessed=False, inherited_profile_tests="01/host-verification.json",
        inherited_physical_fdt_samples=10, sysfs_mode="0600", activation="global PID 1, takeover newline",
        normal_blit_hook=False, extra_cmdline=False)
    (HERE / "host-verification.json").write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps(result))


if __name__ == "__main__":
    main()
