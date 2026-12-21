"""Query the sealed guest's SELinux policy without loading it into the kernel."""

import ctypes as c
import sys

from build import ROOT, hash_file
sys.path.insert(0, str(ROOT / "recovery-volume-bundle-01/handoff/transition"))
from audit_transition import POLICY, POLICY_SHA, AccessDecision, bind


def permissions():
    if hash_file(POLICY) != POLICY_SHA:
        raise ValueError("Wrong guest policy")
    lib = c.CDLL("libsepol.so.2")
    libc = c.CDLL("libc.so.6")
    fopen = bind(libc, "fopen", [c.c_char_p, c.c_char_p], c.c_void_p)
    fclose = bind(libc, "fclose", [c.c_void_p], c.c_int)
    load = bind(lib, "sepol_set_policydb_from_file", [c.c_void_p], c.c_int)
    raw = fopen(bytes(POLICY), b"rb")
    if not raw:
        raise RuntimeError("Failed to open policy")
    try:
        if load(raw):
            raise RuntimeError("libsepol could not read policy")
    finally:
        fclose(raw)
    sid_for = bind(lib, "sepol_context_to_sid", [c.c_char_p, c.c_size_t, c.POINTER(c.c_uint32)], c.c_int)
    class_for = bind(lib, "sepol_string_to_security_class", [c.c_char_p, c.POINTER(c.c_uint16)], c.c_int)
    bit_for = bind(lib, "sepol_string_to_av_perm", [c.c_uint16, c.c_char_p, c.POINTER(c.c_uint32)], c.c_int)
    compute = bind(lib, "sepol_compute_av", [c.c_uint32, c.c_uint32, c.c_uint16, c.c_uint32, c.POINTER(AccessDecision)], c.c_int)

    def sid(name):
        ctx = ("u:" + name + ":s0").encode()
        result = c.c_uint32()
        if sid_for(ctx, len(ctx) + 1, c.byref(result)):
            raise ValueError(f"Missing SELinux context {name}")
        return result

    health = "r:hal_health_default"
    checks = [(health, "object_r:hal_health_default_exec", "file", "entrypoint"),
              ("r:init", health, "process", "transition"),
              (health, "object_r:hal_health_service", "service_manager", "add"),
              ("r:system_server", "object_r:hal_health_service", "service_manager", "find"),
              ("r:system_server", health, "binder", "call"), (health, "r:system_server", "binder", "call"),
              (health, "object_r:sysfs_batteryinfo", "file", "read"),
              (health, health, "netlink_kobject_uevent_socket", "read"),
              (health, "object_r:vendor_file", "file", "map")]
    matrix = {}
    for src, dst, class_name, perm in checks:
        cls, bit, result = c.c_uint16(), c.c_uint32(), AccessDecision()
        if (class_for(class_name.encode(), c.byref(cls)) or bit_for(cls, perm.encode(), c.byref(bit)) or
                compute(sid(src), sid(dst), cls, bit, c.byref(result))):
            raise ValueError(f"Failed policy evaluation: {src} {dst} {perm}")
        matrix[f"{src} {dst}:{class_name} {perm}"] = bool(result.allowed & bit.value)
    return {"sha256": POLICY_SHA, "matrix": matrix}
