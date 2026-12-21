#!/usr/bin/env python3
import hashlib
import json
from pathlib import Path
import struct
import subprocess
import tempfile


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    here = Path(__file__).resolve().parent
    work = here.parent.parent
    def run(*cmd):
        return subprocess.check_output(cmd, text=True).strip()
    with tempfile.TemporaryDirectory(prefix="br-display-model-") as temp:
        binary = Path(temp) / "test"
        run("gcc", "-std=c11", "-O2", "-Wall", "-Wextra", "-Werror",
            "-fsanitize=undefined,address", "-o", binary, here / "test_profile.c")
        result = run(binary)
        source = Path(temp) / "simpledrm.c"
        original = work / "software-hwc-cuttlefish-01/ack.simpledrm.c"
        run("python3", here / "render.py", "--source", original, "--output", source)
        text = source.read_text()
        assert text.count("br_first_picture(sdev, &dst_clip)") == 1
        assert text.index("br_first_picture(sdev, &dst_clip)") > text.index("drm_fb_blit(&dst")
        assert text.count('writel(value, maps->bank[BR_OVL] + BR_OVL_SOURCE)') == 1
        assert "memcpy_toio" not in (here / "handoff.h").read_text()
        emitted = sha(source)

    files = sorted(work.glob("physical*/runtime.dtb"))
    # Read a sample from each distinct physical runtime configuration, including
    # the older and most recent saved DTs, without reopening any USB device.
    fixtures = [files[i] for i in range(0, len(files), max(1, len(files)//8))]
    if files[-1] not in fixtures:
        fixtures.append(files[-1])
    binding = [
        ("clock-controller@14000000", "mediatek,mt6779-mmsys"),
        ("disp_ovl0@14008000", "mediatek,mt6779-disp_ovl0"),
        ("disp_ovl0_2l@14009000", "mediatek,mt6779-disp_ovl0_2l"),
        ("disp_ovl1_2l@1400a000", "mediatek,mt6779-disp_ovl1_2l"),
    ]
    for dt in fixtures:
        def prop(*args):
            return run("fdtget", *args[:2], dt, *args[2:]).split()
        for node, compatible in binding:
            path = "/soc/" + node
            assert compatible in prop("-t", "s", path, "compatible")
            assert prop("-t", "x", path, "reg") == ["0", node.split("@")[1], "0", "1000"]
            if "status" in run("fdtget", "-p", dt, path).split():
                assert prop("-t", "s", path, "status") in (["ok"], ["okay"])
        assert "mediatek,MT6779" in prop("-t", "s", "/", "compatible")
        node = "/reserved-memory/mblock-16-framebuffer"
        assert prop("-t", "s", node, "compatible") == ["mediatek,framebuffer"]
        flags = run("fdtget", "-p", dt, node).split()
        assert "no-map" in flags and "reusable" not in flags
        base_hi, base, size_hi, size = (int(x, 16) for x in prop("-t", "x", node, "reg"))
        tag = bytes(int(x, 16) for x in prop("-t", "bx", "/chosen", "atag,videolfb"))
        address, flag, _, tag_size = struct.unpack_from("<QIII", tag)
        assert tag[20:].split(b"\0",1)[0] == b"oppo20291_samsung_ams643xy01_1080p_dsi_vdo"
        assert base_hi == size_hi == 0 and address == base == 0x76520000 and flag
        assert size >= tag_size >= (4352+4320)*2400
    data = dict(passed=True, profile_model=result, compiled_with=run("gcc", "-dumpfullversion") + " GCC ASan + UBSan",
                kernel_input=sha(original), kernel_output=emitted,
                physical_fdt_bindings_verified=[str(dt.relative_to(work)) for dt in fixtures],
                register_or_hardware_changes=False, live_panel_test=False)
    (here / "host-verification.json").write_text(json.dumps(data, indent=2) + "\n")
    print(json.dumps(data))


if __name__ == "__main__":
    main()
