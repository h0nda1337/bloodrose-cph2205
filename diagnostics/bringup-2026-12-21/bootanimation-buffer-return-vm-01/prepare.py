"""Instrument only a private, pinned, diskless Motorola RAM guest."""

import argparse
from contextlib import contextmanager
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import shutil
import subprocess as sp
import sys
import tempfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
RAM = ROOT / "recovery-volume-bundle-01/handoff/ram14"
sys.path.insert(0, str(RAM))
from prepare_candidate import ZIG, candidate_volumes, digest, windows_path
from parcel_events import parcel_probes

BASE = RAM / "candidate-11-brightness-observed"
LIBRARIES = {
    "moto": ("erofs-vndk31-tar-03/system_a-vndk31-experimental.erofs.img", "system/lib64/libgui.so",
             "/system/lib64/libgui.so", "28a7273c56ee603c49cece46d1d6bb14b7d67eb05864e3c832b5cccd68bc34db"),
    "cf": ("software-egl-cuttlefish-01/surfaceflinger-private-libgui-ab-fixture-02/surfaceflinger-private-libgui.erofs.img",
           "hw/bloodrose-libgui.so", "/system/lib64/hw/bloodrose-libgui.so",
           "7acddb1763164ab77f6470fff3c229e390961020414230676e82e14cd8d9f986"),
}
TARGETS = {
    "dequeue": ("BufferQueueProducer::dequeueBuffer", "", True),
    "queue": ("BufferQueueProducer::queueBuffer", "slot=%x1:s32", True),
    "waitslot": ("BufferQueueProducer::waitForFreeSlotThenRelock", "caller=%x1:u32", True),
    "available": ("BLASTBufferQueue::onFrameAvailable", "", False),
    "acquire": ("BLASTBufferQueue::acquireNextBufferLocked", "", False),
    "submit": ("SurfaceComposerClient::Transaction::apply", "", True),
    "receive": ("BnTransactionCompletedListener::onTransact", "code=%x1:u32", True),
    "complete": ("TransactionCompletedListener::onTransactionCompleted", "", False),
    "direct": ("TransactionCompletedListener::onReleaseBuffer", "", False),
    "callback": ("BLASTBufferQueue::releaseBufferCallback", "buffer=+8(%x1):u64 frame=+16(%x1):u64", False),
    "release": ("BufferQueueConsumer::releaseBuffer", "slot=%x1:s32 frame=%x2:u64", True),
    "binder_sf": ("BnSurfaceComposer::onTransact", "code=%x1:u32", True),
    "aidl_sf": ("gui::BnSurfaceComposer::onTransact", "code=%x1:u32", True),
}


@contextmanager
def mounted(image):
    with tempfile.TemporaryDirectory(prefix="br-buffer-symbols-") as directory:
        sp.run(["mount", "-t", "erofs", "-o", "ro,loop,noexec,nosuid,nodev", str(image), directory], check=True)
        try:
            yield Path(directory)
        finally:
            sp.run(["umount", directory], check=True)


def symbols(role, binary, guest, parcel_reads=False):
    nm = sp.check_output(["nm", "-DC", "--defined-only", binary], text=True).splitlines()
    loads = []
    for row in sp.check_output(["readelf", "-Wl", binary], text=True).splitlines():
        fields = row.split()
        if fields and fields[0] == "LOAD" and "E" in fields[6:-1]:
            loads.append(tuple(int(fields[n], 16) for n in (1, 2, 4)))
    events = []
    for name, (symbol, arguments, returns) in TARGETS.items():
        if role == "cf" and name not in ("receive", "complete", "direct", "binder_sf", "aidl_sf", "queue", "release"):
            continue
        needle = " T android::" + symbol + "("
        results = [row for row in nm if needle in row]
        if len(results) != 1:
            raise ValueError(f"Expected one exported {symbol} in {role}, found {len(results)}")
        va = int(results[0].split()[0], 16)
        offsets = [pos + va - start for pos, start, size in loads if start <= va < start + size]
        if len(offsets) != 1 or offsets[0] % 4:
            raise ValueError("Probe address is outside the ARM64 executable load segment")
        for prefix, suffix, args in [("p", "", arguments)] + ([("r", "_ret", "result=$retval:s32")] if returns else []):
            event_name = role + "_" + name + suffix
            definition = f"{prefix}:brbuf/{event_name} {guest}:0x{offsets[0]:x} {args}".rstrip()
            events.append({"name": event_name, "definition": definition, "symbol": results[0].split(" T ")[1],
                           "file_offset": offsets[0]})
    # These two hidden methods were resolved independently from the Bp vtable
    # in each SHA-verified ELF. One-way sends use Binder transaction 1 and 2.
    hidden = ((0xe28c0, 0xe2a10) if role == "moto" else (0xe2250, 0xe23a0))
    for method, offset in zip(("complete", "release"), hidden, strict=True):
        if not any(pos <= offset < pos + size for pos, _, size in loads):
            raise ValueError("Hidden sender probe is outside the executable PT_LOAD")
        name = f"{role}_send_{method}"
        events.append({"name": name, "definition": f"p:brbuf/{name} {guest}:0x{offset:x}",
                       "symbol": f"BpTransactionCompletedListener::on{method} (vtable)", "file_offset": offset})
    if parcel_reads:
        events.extend(parcel_probes(role, binary, guest, loads))
    return events


def prepare(destination, base, parcel_reads, cf_elf_sha):
    if destination.parent != RAM or destination.exists():
        raise ValueError("Use a fresh candidate in the verified RAM observer workspace")
    if base.parent != RAM:
        raise ValueError("Use a local RAM14 candidate as observer base")
    source_receipt = base / "prepared.json"
    prepared = json.loads(source_receipt.read_text())
    if prepared.get("profile") != "oppo-guest-palette" or prepared.get("buffer_return_observer"):
        raise ValueError("Expected a clean candidate for the 1080x2400 display")
    directories = {"moto": "system", "cf": "private-graphics"}
    volumes = {v.name: v for v in candidate_volumes(prepared)}
    events = []
    library_pins = {}
    for role, (_, member, guest, expected) in LIBRARIES.items():
        if role == "cf" and cf_elf_sha:
            expected = cf_elf_sha
        image = volumes[directories[role]].path
        with mounted(image) as directory:
            binary = directory / member
            if digest(binary) != expected:
                raise ValueError(f"Unexpected {role} libgui ELF")
            events.extend(symbols(role, binary, guest, parcel_reads))
        if digest(image) != prepared["volumes"][directories[role]]["sha256"]:
            raise ValueError(f"The {role} image has changed")
        library_pins[role] = [str(image.relative_to(ROOT)), member, guest, expected]
    destination.mkdir()
    source = destination / "source"
    shutil.copytree(base / "source", source)
    shutil.copyfile(base / "runtime-panel.dtb", destination / "runtime-panel.dtb")
    guest = source / "handoff/ram14/guest_ram14.c"
    if digest(guest) != prepared["sources_sha256"]["handoff/ram14/guest_ram14.c"]:
        raise ValueError("Original guest differs from its prepared candidate")
    header = source / "handoff/ram14/buffer_observer.h"
    defs = "\n".join("    {" + json.dumps(e["name"]) + ", " + json.dumps(e["definition"] + "\n") + "},"
                     for e in events)
    template = (HERE / "observer.h").read_text()
    header.write_text(template.replace("/* EVENTS */", defs))
    original = guest.read_text()
    start = "static int runtime_android_pid1(void *argument)"
    call = "    struct br_transition_result result;"
    if original.count(start) != 1 or original.count(call) != 1:
        raise ValueError("Unexpected guest source layout")
    guest.write_text(original.replace(start, '#include "buffer_observer.h"\n\n' + start)
                     .replace(call, "    br_setup_buffer_trace();\n" + call))
    exe = destination / "runtime-init"
    flags = ["cc", "-target", "aarch64-linux-musl", "-mcpu=generic", "-std=c11", "-O2", "-static",
             "-Wall", "-Wextra", "-Werror", "-Wno-unused-function", "-DBR_RAM14_EXPECTED_MEMORY_MIB=9216",
             "-DBR_RAM14_ROOTFS_BACKING", "-DBR_RAM14_PROFILE_GUEST_PALETTE"]
    if prepared.get("framework_probe"):
        flags.append("-DBR_RAM14_FRAMEWORK_PROBE")
    if prepared.get("product_services"):
        flags.append("-DBR_RAM14_PRODUCT_SERVICES")
    sp.run([str(ZIG), *flags, "-I", windows_path(source), windows_path(guest),
            windows_path(source / "handoff/transition/transition.c"), "-o", windows_path(exe)], check=True)
    prepared["sources_sha256"]["handoff/ram14/guest_ram14.c"] = digest(guest)
    prepared["sources_sha256"]["handoff/ram14/buffer_observer.h"] = digest(header)
    prepared.update(elf_sha256=digest(exe), elf_bytes=exe.stat().st_size, buffer_return_observer=True)
    (destination / "prepared.json").write_text(json.dumps(prepared, indent=2) + "\n")
    (destination / "probe-inventory.json").write_text(json.dumps({"base_prepared_sha256": digest(source_receipt),
            "libraries": library_pins, "parcel_reads": parcel_reads, "events": events}, indent=2) + "\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("candidate", type=Path)
    parser.add_argument("--base", type=Path, default=BASE)
    parser.add_argument("--parcel-reads", action="store_true")
    parser.add_argument("--cf-elf-sha", help="Explicit SHA-256 of a verified replacement private libgui ELF")
    args = parser.parse_args()
    if os.readlink("/proc/self/ns/mnt") == os.readlink("/proc/1/ns/mnt"):
        parser.error("Run with unshare --mount --propagation private")
    prepare(args.candidate.resolve(), args.base.resolve(), args.parcel_reads, args.cf_elf_sha)
