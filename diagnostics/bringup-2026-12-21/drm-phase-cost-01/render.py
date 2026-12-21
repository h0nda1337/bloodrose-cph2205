"""Generate an opt-in phase observer from immutable #18 sources."""
from hashlib import sha256
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
KERNEL = ROOT / "kernel-build/kernel18-display-cadence-01/simpledrm.c"
OBSERVER = ROOT / "drm-cadence-01/observer.h"
KERNEL_SHA = "935ba40dcd6cf93d67e2ca33186a39867cc2414e43e18d67d5215b908e418e0c"
OBSERVER_SHA = "195e40cfcb4555567a920c67fff592547027b4e40df73d14348c79b2c2bdac88"


def pinned(path, expected):
    raw = path.read_bytes()
    if sha256(raw).hexdigest() != expected:
        raise ValueError(f"Unexpected #18 input: {path.name}")
    return raw.decode("utf-8")


def replace_once(text, before, after):
    if text.count(before) != 1:
        raise ValueError(f"Missing or non-unique source hook: {before!r}")
    return text.replace(before, after)


def fragment(name):
    text = (HERE / name).read_text()
    return text.replace('#include "phase_record.h"', (HERE / "phase_record.h").read_text())


def kernel():
    original = pinned(KERNEL, KERNEL_SHA)
    old_attr = '''static struct kobj_attribute br_cadence_attr =
	__ATTR(bloodrose_recovery_cadence, 0400, br_cadence_show, NULL);'''
    edits = [
        ("static void br_cadence_copied(struct simpledrm_device *sdev)",
         fragment("phase_kernel.h") + "\nstatic void br_cadence_copied(struct simpledrm_device *sdev,\n"
         "\t\t\t      const struct br_phase_update *phase)"),
        ("\t\tbr_cadence_ns[br_cadence_count] = ktime_get_ns();",
         "\t\tbr_cadence_ns[br_cadence_count] = ktime_get_ns();\n"
         "\t\tbr_phase_publish(phase, br_cadence_count, br_cadence_ns[br_cadence_count]);"),
        (old_attr, fragment("phase_read.h")),
        ("sysfs_remove_file(kernel_kobj, &br_cadence_attr.attr)",
         "sysfs_remove_bin_file(kernel_kobj, &br_cadence_attr)"),
        ("sysfs_create_file(kernel_kobj, &br_cadence_attr.attr)",
         "sysfs_create_bin_file(kernel_kobj, &br_cadence_attr)"),
        ("\tbr_cadence_owner = sdev;", "\tbr_cadence_owner = sdev;\n"
         "\tmemset(&br_phases, 0, sizeof(br_phases));"),
        ("\tbool copied = false;", "\tbool copied = false;\n\tstruct br_phase_update phase = {};\n"
         "\tbool timing = READ_ONCE(sdev->br_cadence_enabled) &&\n"
         "\t\t      READ_ONCE(br_cadence_count) < BR_CADENCE_CAP;"),
        ("\t\tstruct iosys_map dst = sdev->screen_base;",
         "\t\tstruct iosys_map dst = sdev->screen_base;\n\t\tu64 start_ns = 0;"),
        ("\t\tdrm_fb_blit(&dst,", "\t\tif (timing)\n\t\t\tstart_ns = ktime_get_ns();\n"
         "\t\tret = drm_fb_blit(&dst,"),
        ("\t\tcopied = true;", "\t\tif (timing)\n"
         "\t\t\tbr_phase_clip(&phase, start_ns, ktime_get_ns(), ret);\n\t\tcopied = true;"),
        ("br_cadence_copied(sdev);", "br_cadence_copied(sdev, &phase);"),
    ]
    for before, after in edits:
        original = replace_once(original, before, after)
    return original


def observer():
    original = pinned(OBSERVER, OBSERVER_SHA)
    before = "static void brcad_end(const char *reason)"
    original = replace_once(original, before, fragment("phase_usb.h") + "\n" + before)
    return replace_once(original, "    (void)brcad_send(end);",
                        """    if (!brcad_send(end) && brcad.authorized && brcad.emitted >= 2 &&
        (!strcmp(reason, "full") || !strcmp(reason, "deadline") || !strcmp(reason, "exited")))
        br_phase_send();""")
