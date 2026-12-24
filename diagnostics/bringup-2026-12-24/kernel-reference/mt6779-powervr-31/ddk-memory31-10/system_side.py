"""Select the exact system ELF closure behind LL-NDK libraries on ColorOS F.72.
The runtime in 01 stays immutable. Only the new system dependencies and their
manifest are stored in 02. No writes on the phone.
"""
import sys,json,re,shutil
from pathlib import Path as P
import runtime as rt
from vk_files import RUNTIME,read,android
from runtime import F,HERE,G,VENDOR,VNDK,BIONIC,SYSDIR,LINKER,HAL,sha,check,allowed
OUT=G/'private'/'runtime-vk31-02'
def dl_config():
    text=gr.shell('cat /linkerconfig/ld.config.txt').replace('\r','')
    group=text.split('[vendor]',1)[1].split('\n[',1)[0]
    def get(key):
        return {name for line in group.splitlines() if line.startswith(key+' ') for name in line.split('=')[-1].strip().split(':')}
    ll=get('namespace.default.link.system.shared_libs') & get('namespace.vndk.link.system.shared_libs')
    vk=get('namespace.default.link.vndk.shared_libs')
    check({'libEGL.so','liblog.so','libbinder_ndk.so','libdl.so','libm.so','libc.so'}<=ll,'LL-NDK')
    check({'libbase.so','libbinder.so','libui.so'}<=vk,'VNDK')
    return ll,vk
def collect():
    gr.verify()
    first=read(G/'private/runtime-vk31-01/manifest.json',RUNTIME)
    android()
    check(not (OUT/'manifest.json').exists(),'already collected')
    ll,allowed_vndk=dl_config()
    primary=first['files']
    byname={P(p).name:p for p in primary}
    selected={}
    used_ll=set()
    used_vndk=set()
    system=set()
    pending=[HAL,LINKER]
    while pending:
        p=pending.pop()
        if p in selected:continue
        if p.startswith((BIONIC,SYSDIR,'/system_ext/')) or p==LINKER:
            system.add(p)
        if p not in primary:
            check(p.startswith(SYSDIR+'/') and allowed(p),'non-system: '+p)
            meta=rt.local(p,{})
        else:
            meta=primary[p]
        selected[p]=meta
        for name in meta['needed']:
            if name in ('libc.so','libdl.so','libm.so','libdl_android.so'):
                dep=BIONIC+'/'+name
            elif p in system or name in ll:
                dep=SYSDIR+'/'+name
            else:
                dep=byname[name]
            if p not in system:
                if name in ll:
                    used_ll.add(name)
                elif dep.startswith(VNDK+'/'):
                    if p.startswith(VENDOR+'/'):
                        check(name in allowed_vndk,'not exported by vndk: '+name)
                        used_vndk.add(name)
                else:
                    check(dep.startswith(VENDOR+'/'),'unexpected vendor need: '+name)
            if dep not in selected:pending.append(dep)
        check(len(selected)<160 and sum(i['size'] for i in selected.values())<120*1024**2,'too large')
    gr.verify()
    paths=sorted(selected)
    for start in range(0,len(paths),18):
        group=paths[start:start+18]
        check(all(allowed(p) for p in group),'file')
        check(gr.shell('sha256sum '+' '.join(group)).split()==
              [s for p in group for s in (selected[p]['sha256'],p)],'hash')
    gr.verify()
    total=sum(i['size'] for i in selected.values())
    doc=dict(format=2,model='CPH2205',parent=RUNTIME,files=selected,bytes=total,
        ll=sorted(used_ll),vndk=sorted(used_vndk),reader=sha(HERE/'system_side.py'))
    with (OUT/'manifest.json').open('x') as fp: json.dump(doc,fp,indent=2);fp.write('\n')
    print('matched dependencies',len(selected),'of which system',len(system),'bytes',total)
    print('verified',sha(OUT/'manifest.json'))
if __name__=='__main__':
    check(sys.argv[1:]==['--read-runtime-f72'] and not sys.flags.optimize,'read only')
    check(sha(F/'read_graphics.py')=='f522fb3705684fc9db35d5a3bba476073229e158701af0ace31cc8c20819d15e','reader')
    sys.path.insert(0,str(F))
    import read_graphics as gr
    check(P(gr.__file__).resolve()==F/'read_graphics.py','reader import')
    rt.OUT=OUT
    rt.gr=gr
    collect()
