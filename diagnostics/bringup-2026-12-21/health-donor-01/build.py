"""Build the four-file Motorola Health AIDL v1 addition to the isolated framework guest."""

import argparse
from contextlib import ExitStack, contextmanager
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import zipfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT / "software-hwc-cuttlefish-01"))
from build_vendor_overlay import hash_file, load_tool, readonly_erofs

IMAGE = "cf14-17088453-simpledrm-vendor.erofs.img"
BASE = ROOT / "software-hwc-cuttlefish-01/simpledrm-brightness-product-services-01"
BASE_SHA = "fef52d406845d0bb68dbd65952818ea407a692bb827684ac23e7b68c7ef34102"
BASE_RECEIPT = "9a72d999a38294cf04c8e348f108ca6c6039cb948a2bcc5eb15ef7e05329c912"
VENDOR = ROOT / "donor/vendor_a.img"
VENDOR_SHA = "6e5644a6bcbfc590140a94f4349774a5bbd03f1e370e5de03decab06ca06a9a2"
EXT = ROOT / "donor/system_ext_a.img"
EXT_SHA = "95e1cf3958b65ebf0dd31289ce0387e465168431e68c20b0934247e4b04843fc"
APEX = "apex/com.android.vndk.v33.apex"
APEX_SHA = "05955f7f5f668cb67fcf5ecc73891340fd7c1fa7855dbc1560f5189c38d2e4df"
PAYLOAD_SHA = "96aa4b4cf131ab21d931b133ab2e42e04ff7b64418f7877aec01651859d38621"
SERVICE = "bin/hw/android.hardware.health-service.example"
RC = "etc/init/android.hardware.health-service.example.rc"
VINTF = "etc/vintf/manifest/android.hardware.health-service.example.xml"
AIDL = "lib64/android.hardware.health-V1-ndk.so"
FILES = {SERVICE: "d94fb2cc2498ea9ce1bacabc23500e0f0f6c1cbb31b95a020dbc9e3a60a84060",
         RC: "4c96edf042bea3592468935aff7342cec3476f483824a54c104d458e244b01a2",
         VINTF: "034b6dd38782057353b42648e1f7041150bd582344d80ea5408e5bdf85ac564f",
         AIDL: "9c36759f515506a927459d0a6063edd2c41d5803ff1199ca0259ce956cf2d16e"}


@contextmanager
def apex_mount(archive, directory, name, archive_sha=None, payload_sha=None):
    if archive_sha and hash_file(archive) != archive_sha:
        raise ValueError("Donor APEX digest changed")
    payload = directory / (name + ".img")
    with zipfile.ZipFile(archive) as z, z.open("apex_payload.img") as source, payload.open("xb") as target:
        shutil.copyfileobj(source, target)
    if payload_sha and hash_file(payload) != payload_sha:
        raise ValueError("Donor APEX payload digest changed")
    mount = directory / name
    mount.mkdir()
    subprocess.run(["mount", "-t", "ext4", "-o", "ro,noload,loop,nodev,nosuid,noexec", payload, mount], check=True)
    try:
        yield mount
    finally:
        subprocess.run(["umount", mount], check=True)


def build(destination):
    for p, expected in ((BASE / IMAGE, BASE_SHA), (BASE / "verification.json", BASE_RECEIPT),
                        (VENDOR, VENDOR_SHA), (EXT, EXT_SHA)):
        if hash_file(p) != expected:
            raise ValueError(f"Unexpected input: {p.name}")
    parent = json.loads((BASE / "verification.json").read_bytes())
    inv, tar = load_tool("inventory_erofs"), load_tool("rebuild_erofs_vndk31_tar")
    with TemporaryDirectory(prefix="br-health-donor-") as tmp, ExitStack() as stack:
        work = Path(tmp)
        base = stack.enter_context(readonly_erofs(BASE / IMAGE, work / "base"))
        donor = stack.enter_context(readonly_erofs(VENDOR, work / "vendor"))
        ext = stack.enter_context(readonly_erofs(EXT, work / "ext"))
        apex = stack.enter_context(apex_mount(ext / APEX, work, "v33", APEX_SHA, PAYLOAD_SHA))
        sources = {name: (apex if name == AIDL else donor) / name for name in FILES}
        baseline = inv.inventory(base)
        if not baseline["complete"] or set(FILES) & baseline["entries"].keys():
            raise ValueError("Incomplete inventory or pre-existing health member")
        additions = {}
        for name, path in sources.items():
            item = inv.inventory(path)["entries"]["."]
            if (item["type"] != "regular" or item["nlink"] != 1 or item["sha256"] != FILES[name] or
                    set(item["xattrs"]) != {"security.selinux"}):
                raise ValueError(f"Unexpected donor file: {name}")
            if name == AIDL:
                # The detached APEX library is mapped from /vendor/lib64. Copy
                # precisely the vendor label of the peer AIDL library there.
                peer = baseline["entries"]["lib64/android.hardware.graphics.composer3-V2-ndk.so"]
                if peer["selinux"] != "u:object_r:vendor_file:s0" or set(peer["xattrs"]) != {"security.selinux"}:
                    raise ValueError("Unexpected vendor library label")
                item = item | {"selinux": peer["selinux"], "xattrs": peer["xattrs"], "mtime_ns": peer["mtime_ns"]}
            additions[name] = item
        fixture = baseline | {"entries": baseline["entries"] | additions}
        tarball = work / "overlay.pax.tar"
        with tarball.open("xb") as out:
            tar.write_tar(out, fixture["entries"], lambda name: sources.get(name, base / name))
        image = work / IMAGE
        subprocess.run(["mkfs.erofs", "--tar=f", "--preserve-mtime", "-b4096", "-zlz4hc,9", "-C4096",
                        "-T1230768000", "-U5c3ac9f8-4f94-50e5-9274-9c4cc641c387", "-E^xattr-name-filter",
                        image, tarball], check=True, stdout=subprocess.DEVNULL)
        subprocess.run(["fsck.erofs", "--extract", image], check=True, stdout=subprocess.DEVNULL)
        output = stack.enter_context(readonly_erofs(image, work / "output"))
        comparison = inv.compare(fixture, inv.inventory(output))
        if not comparison["verified"]:
            raise ValueError(f"Unexpected changes in image: {comparison}")
        receipt = parent | {"scope": "Isolated Android framework guest with Motorola AIDL Health v1",
                            "base_image_sha256": BASE_SHA, "base_receipt_sha256": BASE_RECEIPT,
                            "image_bytes": image.stat().st_size, "image_sha256": hash_file(image),
                            "health_hal": {"vendor_sha256": VENDOR_SHA, "system_ext_sha256": EXT_SHA,
                                           "apex": APEX, "apex_sha256": APEX_SHA, "payload_sha256": PAYLOAD_SHA,
                                           "relocated_library_metadata": "Vendor peer label and normalized image mtime",
                                           "service": "vendor.health-default", "binder": "android.hardware.health.IHealth/default",
                                           "entries": additions}, "comparison": comparison}
        destination.mkdir()
        shutil.copyfile(image, destination / IMAGE)
        (destination / "verification.json").write_text(json.dumps(receipt, indent=2) + "\n")
        print(receipt["image_sha256"], hash_file(destination / "verification.json"))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("destination", type=Path)
    args = parser.parse_args()
    dest = args.destination.resolve()
    if (dest.parent != HERE or dest.exists() or os.geteuid() or
            os.readlink("/proc/self/ns/mnt") == os.readlink("/proc/1/ns/mnt")):
        parser.error("Select a new local destination and run in a private root mount namespace")
    build(dest)
