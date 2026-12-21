#!/usr/bin/env python3
"""Regenerate the patch and verify the driver against a configured, unmodified ACK output."""
import difflib
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import shutil
import struct
import subprocess
import sys
from tempfile import TemporaryDirectory

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
ACK = "ebbf6177d5ae521e9902af2816ef56ff366bccfa"
OUT = Path("/opt/bloodrose/build/kernel17-display-handoff-01/out-copy")
LLVM = Path("/opt/bloodrose/toolchains/llvm-19.1.7-noble/root/usr/lib/llvm-19")
CELL = "drivers/mfd/mt6397-core.c"
KCONFIG = "drivers/iio/adc/Kconfig"
MAKEFILE = "drivers/iio/adc/Makefile"
BASE = {
    CELL: "0c6f3b0b09b0e7d8c8960d94ee0a0548305ed343d0cc500b2e24b145702dfa51",
    KCONFIG: "84fe76a09ea867bfa8613c29bc0ca731e9f76dedc1c1c20e0ca0b230c2407ee1",
    MAKEFILE: "611f3ad1ef304652a57a8e8f8696b13271783b99f7242c4ec6814627dd3379fc",
}


def run(*args, **kwargs):
    return subprocess.check_output(args, **kwargs)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def check(ok, message):
    if not ok:
        raise RuntimeError(message)


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def check_dt():
    reference = ROOT / "kernel-reference"
    previous = load("transport", reference / "cph2205-i2c0-transport-dt-01/prepare_transport_overlay.py")
    parser = load("dt", reference / "i2c-dt-review-01/review_dt.py")
    blob = previous.runtime_fdt()
    tree = parser.fdt(blob)
    wrapper = "/soc/pwrap@1000d000"
    pmic = wrapper + "/main_pmic"
    adc = pmic + "/pmic_auxadc"
    gauge = tree[pmic + "/mtk_gauge"]
    bat = tree[adc + "/batadc"]
    names = gauge["io-channel-names"].rstrip(b"\0").split(b"\0")
    specifiers = list(struct.iter_unpack(">II", gauge["io-channels"]))
    assert len(names) == len(specifiers)
    handle, channel = specifiers[names.index(b"pmic_battery_voltage")]
    assert handle == parser.be(tree[adc]["phandle"]) and channel == 0
    assert bat["resistance-ratio"] == struct.pack(">II", 7, 2)
    assert parser.be(bat["channel"]) == 0 and parser.be(bat["avg-num"]) == 128
    assert b"mediatek,mt6359-auxadc" in tree[adc]["compatible"].split(b"\0")
    assert tree[pmic]["compatible"] == b"mediatek,mt6359\0"
    assert tree[wrapper]["reg-names"] == b"pwrap\0"
    assert tree[wrapper]["clock-names"] == b"spi\0wrap\0ulposc\0"
    assert tree[wrapper]["reg"] == struct.pack(">QQ", 0x1000d000, 0x1000)
    assert tree[wrapper]["clocks"] == struct.pack(">IIIII", 0x26, 0x27, 2, 0x28, 14)
    assert b"mediatek,mt6779-pwrap" in tree[wrapper]["compatible"].split(b"\0")
    return {"physical_fdt_sha256": sha(blob), "provider": adc, "phandle": handle,
            "consumer": pmic + "/mtk_gauge", "consumer_name": "pmic_battery_voltage",
            "channel": channel, "resistance_ratio": [7, 2], "stock_avg_num": 128}


def add_before(text, marker, addition):
    check(text.count(marker) == 1, f"Unrecognized context {marker}")
    return text.replace(marker, addition + marker)


def make_patch(staging):
    repo = ROOT / "kernel-source/common.git"
    original = {name: run("git", "--git-dir", repo, "show", f"{ACK}:{name}") for name in BASE}
    check({name: sha(raw) for name, raw in original.items()} == BASE, "Unrecognized ACK sources")
    changed = {name: raw.decode() for name, raw in original.items()}
    marker = "static const struct mfd_cell mt6359_devs[] = {\n"
    changed[CELL] = changed[CELL].replace(marker, marker + (
        "#if IS_ENABLED(CONFIG_MEDIATEK_MT6359_BATADC)\n"
        '\t{ .name = "mt6359-batadc", .of_compatible = "mediatek,mt6359-auxadc" },\n'
        "#endif\n"))
    changed[KCONFIG] = add_before(changed[KCONFIG], "config MEDIATEK_MT6360_ADC\n", (
        'config MEDIATEK_MT6359_BATADC\n\ttristate "MediaTek MT6359 direct battery voltage ADC"\n'
        "\tdepends on MFD_MT6397 && OF\n\thelp\n"
        "\t  Provide battery channel 0 on stock MT6359 boards with the documented\n"
        "\t  7:2 divider and 128-sample conversion. The IIO channel reports\n"
        "\t  raw counts and millivolts.\n\n"))
    changed[MAKEFILE] = add_before(changed[MAKEFILE], "obj-$(CONFIG_MEDIATEK_MT6360_ADC)",
                                    "obj-$(CONFIG_MEDIATEK_MT6359_BATADC) += mt6359-batadc.o\n")
    for name in ("mt6359-batadc.c", "mt6359-batadc-sample.h"):
        changed["drivers/iio/adc/" + name] = (HERE / name).read_text()
    patch = []
    for name, new in changed.items():
        raw = original.get(name, b"")
        file = staging / name
        file.parent.mkdir(parents=True, exist_ok=True)
        if name in original:
            file.write_bytes(raw)
        patch.append(f"diff --git a/{name} b/{name}\n")
        if name not in original:
            patch.append("new file mode 100644\n")
        patch.extend(difflib.unified_diff(raw.decode().splitlines(True), new.splitlines(True),
                                          "a/" + name if name in original else "/dev/null", "b/" + name))
    patch_file = HERE / "0001-iio-mt6359-batadc.patch"
    patch_file.write_bytes("".join(patch).encode())
    run("git", "apply", "--check", patch_file, cwd=staging)
    run("git", "apply", patch_file, cwd=staging)
    for name, new in changed.items():
        check((staging / name).read_bytes() == new.encode(), f"Patch reproduction failed: {name}")
    return sha(patch_file.read_bytes())


def build(temp, staging, env):
    config = (OUT / ".config").read_bytes()
    for symbol in ("CONFIG_IIO", "CONFIG_MTK_PMIC_WRAP", "CONFIG_MFD_MT6397", "CONFIG_PINCTRL_MT6779"):
        check((symbol + "=y").encode() in config.splitlines(), symbol)
    objects = {}
    for source, symbol in (("drivers/iio/adc/mt6359-batadc.c", "regmap_write"),
                           (CELL, "devm_mfd_add_devices")):
        name = Path(source).stem
        working = temp / name
        working.mkdir()
        shutil.copy2(staging / source, working)
        if name == "mt6359-batadc":
            shutil.copy2(staging / "drivers/iio/adc/mt6359-batadc-sample.h", working)
        (working / "Makefile").write_text("obj-m += " + name + ".o\n"
                                         "ccflags-y += -DCONFIG_MEDIATEK_MT6359_BATADC=1\n")
        args = ["make", "-s", "-C", OUT, "ARCH=arm64", "LLVM=" + str(LLVM / "bin") + "/",
                "M=" + str(working), "KCFLAGS=-ffile-prefix-map=" + str(temp) + "=/bloodrose-batadc-test",
                name + ".o"]
        run(*args, env=env)
        obj = working / (name + ".o")
        header = run("readelf", "-h", obj).decode()
        symbols = run("readelf", "-Ws", obj).decode()
        check("AArch64" in header and symbol in symbols, f"Bad object {name}")
        if name == "mt6397-core":
            check(b"mt6359-batadc\0" in obj.read_bytes(), "MFD child missing")
        shutil.copy2(obj, HERE / obj.name)
        objects[obj.name] = sha(obj.read_bytes())
    return {"release": (OUT / "include/config/kernel.release").read_text().strip(),
            "cached_config_sha256": sha(config), "objects_aarch64": objects}


def main():
    assert __debug__, "Do not disable validation"
    prior_log = ROOT / "physical-20261202-02-inspection-03/bloodrose.txt"
    prior = prior_log.read_bytes()
    check(sha(prior) == "e12a60a95339bcc6dcdc993f7804839a44e263b677215d725231287a186a676a" and
          b"mt6359-rtc: Failed to locate of_node" in prior and b" #7 SMP PREEMPT" in prior,
          "Unexpected reference for early physical PMIC enumeration")
    env = os.environ.copy()
    lib = LLVM.parents[0] / "x86_64-linux-gnu"
    env["LD_LIBRARY_PATH"] = str(lib) + ":" + str(LLVM / "lib") + ":" + env.get("LD_LIBRARY_PATH", "")
    with TemporaryDirectory(prefix="br-batadc-") as name:
        temp = Path(name)
        staging = temp / "staging"
        staging.mkdir()
        patch_sha = make_patch(staging)
        run("cc", "-std=gnu11", "-Wall", "-Wextra", "-Werror", "-fsanitize=undefined",
            "-o", temp / "test", HERE / "test_sample.c")
        host = run(temp / "test").decode().strip()
        result = {"verified": True, "ack_commit": ACK, "patch_sha256": patch_sha,
                  "runtime_dt": check_dt(), "host_test": host, "physical_driver_sample": False,
                  "prior_mfd_cell_enumeration": {"build": 7, "log": str(prior_log.relative_to(ROOT)),
                                                 "sha256": sha(prior), "cell": "mt6359-rtc"},
                  "build": build(temp, staging, env)}
        (HERE / "verification.json").write_text(json.dumps(result, indent=2) + "\n")
        print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
