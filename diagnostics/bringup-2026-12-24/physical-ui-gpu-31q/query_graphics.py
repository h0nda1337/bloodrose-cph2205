"""Native host libsepol queries, never kernel SELinux or policy mutations."""
from pathlib import Path
import ctypes as C, hashlib, json, re
HERE=Path(__file__).resolve().parent;ROOT=HERE.parent
POLICY=ROOT/'physical-ui-touch-30/policy-01/status.policy30'
class Avd(C.Structure):
    _fields_=[(n,C.c_uint32) for n in ('allowed','decided','auditallow','auditdeny','seqno')]
def main():
    assert hashlib.sha256(POLICY.read_bytes()).hexdigest()=='422f6d1ed289a803c608a037f36e677955133d1c8aea41143a6a69afdf6dc403'
    lib=C.CDLL('libsepol.so.2');libc=C.CDLL('libc.so.6')
    def api(obj,name,args,result=C.c_int):
        f=getattr(obj,name);f.argtypes=args;f.restype=result;return f
    fopen=api(libc,'fopen',[C.c_char_p,C.c_char_p],C.c_void_p);fclose=api(libc,'fclose',[C.c_void_p])
    load=api(lib,'sepol_set_policydb_from_file',[C.c_void_p])
    fp=fopen(str(POLICY).encode(),b'rb');assert fp and load(fp)==0 and fclose(fp)==0
    tosid=api(lib,'sepol_context_to_sid',[C.c_char_p,C.c_size_t,C.POINTER(C.c_uint32)])
    toclass=api(lib,'sepol_string_to_security_class',[C.c_char_p,C.POINTER(C.c_uint16)])
    toperm=api(lib,'sepol_string_to_av_perm',[C.c_uint16,C.c_char_p,C.POINTER(C.c_uint32)])
    av=api(lib,'sepol_compute_av_reason',[C.c_uint32,C.c_uint32,C.c_uint16,C.c_uint32,C.POINTER(Avd),C.POINTER(C.c_uint)])
    def check(s,t,kind,names):
        ss=C.c_uint32();ts=C.c_uint32();tc=C.c_uint16()
        for context,sid in ((s,ss),(t,ts)):
            b=context.encode();assert tosid(b,len(b)+1,C.byref(sid))==0
        assert toclass(kind.encode(),C.byref(tc))==0
        bits={};requested=0
        for name in names:
            n=C.c_uint32();assert toperm(tc,name.encode(),C.byref(n))==0
            bits[name]=n.value;requested|=n.value
        result=Avd();reason=C.c_uint()
        assert av(ss.value,ts.value,tc.value,requested,C.byref(result),C.byref(reason))==0
        return {'source':s,'target':t,'class':kind,'permissions':{name:bool(result.allowed&n) for name,n in bits.items()},'allowed_mask':hex(result.allowed),'reason_bits':reason.value}
    d=lambda name:'u:r:'+name+':s0';o=lambda name:'u:object_r:'+name+':s0'
    hw='hal_graphics_composer_default'
    tasks=[('ueventd',typ,'chr_file','create getattr setattr') for typ in ('gpu_device','dri_device')]
    tasks+=[('ueventd','vendor_configs_file','file','getattr open read')]
    tasks+=[('ueventd','vendor_configs_file','dir','getattr search')]
    tasks+=[(hw,typ,'chr_file','getattr open read write ioctl map') for typ in ('gpu_device','dri_device')]
    tasks+=[(hw,typ,'file','open execute read map') for typ in ('vendor_file','same_process_hal_file')]
    tasks+=[(hw,'boot_status_prop','file','getattr open read map')]
    tasks+=[(hw,typ,'file','getattr open read map') for typ in ('bootanim_system_prop','init_service_status_prop','exported_default_prop')]
    tasks+=[('kernel',typ,'file','open read getattr') for typ in ('sysfs','bloodrose_recovery_cadence')]
    for source,target,cls,ops in tasks:
        record=check(d(source),o(target),cls,ops.split())
        if target in ('gpu_device','vendor_configs_file'):
            assert all(record['permissions'].values()), (source,target,cls,record['permissions'])
        print(source,target,'missing:',[k for k,v in record['permissions'].items() if not v])
if __name__=='__main__':
    main()
