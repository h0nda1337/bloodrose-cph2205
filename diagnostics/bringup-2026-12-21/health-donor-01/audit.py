"""Check Motorola health inputs against the exact APEX and linker files in the framework guest."""

from collections import deque
from contextlib import ExitStack
import json
import re
import subprocess
from tempfile import TemporaryDirectory
import xml.etree.ElementTree as ET

from build import AIDL, HERE, IMAGE, ROOT, SERVICE, VINTF, apex_mount, hash_file, readonly_erofs
from health_policy import permissions
from pathlib import Path

SYSTEM = ROOT / "erofs-vndk31-tar-03/system_a-vndk31-experimental.erofs.img"
SYSTEM_SHA = "728e0adc6a2b10c5ab9e3d15a7c1882da4349503cecfa13fe4b2bd5109d45113"
OVERLAY_SHA = "2598775bfa0494539d0724891bb386d9204fa05f0bc01df285ccb1d98b7e8775"


def dynamic(path):
    headers = subprocess.check_output(["readelf", "-hdW", path], text=True)
    if "ELF64" not in headers or "AArch64" not in headers:
        raise ValueError(f"Expected a 64-bit ARM ELF in {path.name}")
    return re.findall(r"Shared library: \[([^]]+)\]", headers)


def symbols(path):
    rows = subprocess.check_output(["readelf", "--dyn-syms", "-W", path], text=True).splitlines()
    imported, exported = set(), set()
    for row in rows:
        match = re.search(r"\s(WEAK|GLOBAL)\s+(?:DEFAULT|PROTECTED)\s+(\w+)\s+([^\s]+)", row)
        if not match:
            continue
        strength, section, symbol = match.groups()
        if section == "UND":
            if strength == "GLOBAL":
                imported.add(symbol)
        else:
            exported.add(symbol.replace("@@", "@"))
            if "@@" in symbol:
                exported.add(symbol.split("@@")[0])
    return imported, exported


def audit():
    image = HERE / "overlay" / IMAGE
    if hash_file(SYSTEM) != SYSTEM_SHA or hash_file(image) != OVERLAY_SHA:
        raise ValueError("Expected the pinned guest system and health overlay")
    with TemporaryDirectory(prefix="br-health-audit-") as tmp, ExitStack() as stack:
        work = Path(tmp)
        sysroot = stack.enter_context(readonly_erofs(SYSTEM, work / "system")) / "system"
        vendor = stack.enter_context(readonly_erofs(image, work / "vendor"))
        vndk = stack.enter_context(apex_mount(sysroot / "apex/com.android.vndk.current.apex", work, "vndk"))
        runtime = stack.enter_context(apex_mount(sysroot / "apex/com.android.runtime.apex", work, "runtime"))
        vndk_names = set()
        for category in ("vndkcore", "vndksp"):
            vndk_names.update((vndk / f"etc/{category}.libraries.34.txt").read_text().splitlines())
        llndk = set((vndk / "etc/llndk.libraries.34.txt").read_text().splitlines())
        paths = {"/vendor": vendor, "/system": sysroot, "/apex/com.android.vndk.v34": vndk,
                 "/apex/com.android.runtime": runtime}

        def locate(soname, namespace):
            if namespace == "vendor" and (vendor / "lib64" / soname).is_file():
                return "/vendor", "lib64/" + soname, "vendor"
            if namespace in ("vndk", "vendor") and soname in vndk_names:
                return "/apex/com.android.vndk.v34", "lib64/" + soname, "vndk"
            if namespace in ("vndk", "vendor") and soname not in llndk:
                raise ValueError(f"Missing {soname} from the declared vendor interface")
            bionic = runtime / "lib64/bionic" / soname
            if bionic.is_file():
                return "/apex/com.android.runtime", "lib64/bionic/" + soname, "platform"
            return "/system", "lib64/" + soname, "platform"

        objects, exports = {}, set()
        imports = {}
        pending = deque([("/vendor", SERVICE, "vendor")])
        while pending:
            prefix, member, namespace = pending.popleft()
            label = prefix + "/" + member
            if label in objects:
                continue
            path = paths[prefix] / member
            requires = dynamic(path)
            imports[label], defines = symbols(path)
            exports.update(defines)
            dependencies = [locate(name, namespace) for name in requires]
            objects[label] = {"sha256": hash_file(path), "library_namespace_class": namespace,
                              "DT_NEEDED": requires,
                              "provider_paths": [p + "/" + n for p, n, _ in dependencies]}
            pending.extend(dependencies)
        donor_objects = ["/vendor/" + name for name in (SERVICE, AIDL)]
        missing = {p: sorted(imports[p] - exports) for p in donor_objects}
        if any(missing.values()):
            raise ValueError(f"Unresolved strong imported symbols from Motorola: {missing}")
        fragment = ET.parse(vendor / VINTF).getroot()
        if (fragment.findtext("hal/name"), fragment.findtext("hal/version"), fragment.findtext("hal/fqname"),
                fragment.find("hal").get("format")) != ("android.hardware.health", "1", "IHealth/default", "aidl"):
            raise ValueError("Unexpected service declaration")
        context = next(line.split()[1] for line in (sysroot / "etc/selinux/plat_service_contexts").read_text().splitlines()
                       if line.split()[:1] == ["android.hardware.health.IHealth/default"])
        strings = subprocess.check_output(["strings", vendor / SERVICE], text=True).splitlines()
        child_names = sorted({line.removeprefix("%s/%s/") for line in strings if line.startswith("%s/%s/")})
        return {"scope": "Static DT_NEEDED traversal of 64-bit framework guest images and versioned symbols, before execution",
                "system_sha256": SYSTEM_SHA, "health_overlay_sha256": OVERLAY_SHA, "object_count": len(objects),
                "provider_objects": objects, "strong_import_counts": {p: len(imports[p]) for p in donor_objects},
                "unresolved_strong_imports_in_provider_set": missing,
                "service_context": context, "policy_permissions": permissions(), "sysfs_root": "/sys/class/power_supply",
                "power_supply_attribute_names_present_in_elf": child_names,
                "missing_battery_log_literal_present": "<4>healthd: No battery devices found" in strings,
                "netlink_uevent_literal_present": "SUBSYSTEM=power_supply" in strings}


if __name__ == "__main__":
    result = audit()
    with (HERE / "static-audit.json").open("x") as out:
        json.dump(result, out, indent=2)
        out.write("\n")
    print(result["object_count"], result["strong_import_counts"], result["policy_permissions"]["matrix"])
