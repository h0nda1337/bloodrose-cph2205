"""Cross-check the AArch64 Binder transaction IDs in three pinned components."""
from pathlib import Path
import hashlib, os, re, subprocess, tempfile
from inspect_route import ELF, ROOT
import struct
def inspect_proxy(lib):
    txt=subprocess.check_output(['llvm-nm-19','-DC','-S','--defined-only',lib],text=True)
    methods=[]
    for ln in txt.splitlines():
        m=re.match(r'^(\w+)\s+(\w+)\s+T android::gui::BpSurfaceComposer::(\w+)\(',ln)
        if m and m[3]!='BpSurfaceComposer':
            if int(m[2],16)<=12:
                raise ValueError('Unexpected symbol size')
            methods.append((int(m[1],16),int(m[2],16),m[3]))
    data=lib.read_bytes()
    codes={}
    for base,size,name in sorted(methods):
        ids=[]
        for off in range(base,base+size,4):
            instr=struct.unpack_from('<I',data,off)[0]
            if (instr&0xffe0001f)==0x52800001 and 1<=(instr>>5&65535)<=100:
                if any(struct.unpack_from('<I',data,next)[0]&0xfffffc1f==0xd63f0000 for next in range(off+4,off+48,4)):
                    ids.append(((instr>>5)&65535,off))
        if len(ids)!=1 or ids[0][0] in codes:
            raise ValueError('Unresolved or duplicate transaction '+name)
        codes[ids[0][0]]=(name,hex(ids[0][1]))
    return codes
def collect():
    if os.geteuid() or os.readlink('/proc/1/ns/mnt')==os.readlink('/proc/self/ns/mnt'):
        raise RuntimeError('Private WSL mount namespace required')
    results={}
    for name,(image,member,pin) in ELF.items():
        with tempfile.TemporaryDirectory() as temp:
            subprocess.run(['mount','-t','erofs','-o','ro,loop,noexec,nosuid,nodev',ROOT/image,temp],check=True)
            try:
                lib=Path(temp)/member
                if hashlib.sha256(lib.read_bytes()).hexdigest()!=pin:
                    raise ValueError('Unexpected library')
                results[name]=inspect_proxy(lib)
                if name=='cf':
                    from client_route import SERVER
                    sf=Path(temp)/'surfaceflinger'
                    if hashlib.sha256(sf.read_bytes()).hexdigest()!=SERVER:
                        raise ValueError('Unexpected SurfaceFlinger')
                    results['sf']=inspect_proxy(sf)
            finally:subprocess.run(['umount',temp],check=True)
    return results
if __name__=='__main__':
    tables=collect()
    for k in sorted(set.union(*(set(d.keys()) for d in tables.values()))):
        m,c,s=[x.get(k,('--',None)) for x in tables.values()]
        print(k,m[0] if m[0]==c[0]==s[0] else [m,c,s])
