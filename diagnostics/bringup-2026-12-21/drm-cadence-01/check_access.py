"""Query effective permissions in the two offline policies without loading either into Linux."""
import argparse
import ctypes as c
import json
from pathlib import Path
import sys

from policy import HERE, OLD, OLD_SHA, TYPE, jit

sys.path.insert(0, str(HERE.parent / "recovery-volume-bundle-01/handoff"))
from audit_policy import AccessDecision, bind


def query(policy, rules):
    libc, lib = c.CDLL("libc.so.6"), c.CDLL("libsepol.so.2")
    u16,u32=c.c_uint16,c.c_uint32
    fp=bind(libc,"fopen",[c.c_char_p,c.c_char_p],c.c_void_p)(bytes(policy),b"rb")
    if not fp: raise OSError("Cannot open compiled policy")
    try:
        if bind(lib,"sepol_set_policydb_from_file",[c.c_void_p],c.c_int)(fp):
            raise ValueError("Cannot parse compiled policy")
    finally:
        bind(libc,"fclose",[c.c_void_p],c.c_int)(fp)
    to_sid=bind(lib,"sepol_context_to_sid",[c.c_char_p,c.c_size_t,c.POINTER(u32)],c.c_int)
    cls=bind(lib,"sepol_string_to_security_class",[c.c_char_p,c.POINTER(u16)],c.c_int)
    bit=bind(lib,"sepol_string_to_av_perm",[u16,c.c_char_p,c.POINTER(u32)],c.c_int)
    access=bind(lib,"sepol_compute_av",[u32,u32,u16,u32,c.POINTER(AccessDecision)],c.c_int)
    def sid(label):
        context=("u:"+label+":s0").encode()
        value=u32()
        if to_sid(context,len(context)+1,c.byref(value)): raise ValueError(label)
        return value
    answers={}
    for source, target, kind, perms in rules:
        obj=u16()
        if cls(kind.encode(),c.byref(obj)): raise ValueError(kind)
        for name in perms.split():
            flag=u32()
            decision=AccessDecision()
            if bit(obj,name.encode(),c.byref(flag)) or access(sid("r:"+source),sid(target),obj,flag,c.byref(decision)):
                raise ValueError(name)
            answers[f"{source} {target}:{kind} {name}"]=bool(decision.allowed & flag.value)
    return answers


def verify(output):
    new=HERE/"policy-01/cadence.policy30"
    if jit.sha256(OLD)!=OLD_SHA or jit.sha256(new)!="ec2dda32dc75b88ac539b8de52eef6f9d7a4b09c1154cf7c8162422dcb36d7e1":
        raise ValueError("Unexpected policy files")
    existing=[("kernel","object_r:sysfs","file","open read write"),
              ("kernel","object_r:debugfs_tracing","file","open read write"),
              ("kernel","r:kernel","perf_event","open kernel cpu read write tracepoint"),
              ("kernel","object_r:kmsg_device","chr_file","read"),
              ("kernel","object_r:tmpfs","chr_file","write"),
              ("kernel","object_r:selinuxfs","file","read")]
    extra=[(s,"object_r:"+TYPE,"file","open read getattr write setattr relabelto") for s in
           ("kernel","init","shell","hal_graphics_composer_default")]
    old=query(OLD,existing)
    current=query(new,existing+extra)
    if any(current[k]!=v for k,v in old.items()): raise ValueError("An existing permission changed")
    allowed={k for k,v in current.items() if k not in old and v}
    if allowed!={f"kernel object_r:{TYPE}:file {p}" for p in ("open","read","getattr")}:
        raise ValueError(f"Unexpected access to cadence attribute: {allowed}")
    with output.open("x") as out:
        json.dump({"unchanged":old,"dedicated_type":{k:v for k,v in current.items() if k not in old},
                   "both_policies_loaded_into_kernel":False},out,indent=2)
        out.write("\n")
    print(f"{len(old)} prior permission checks and {len(current)-len(old)} new-type checks verified")


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--output",required=True,type=Path)
    verify(p.parse_args().output)
