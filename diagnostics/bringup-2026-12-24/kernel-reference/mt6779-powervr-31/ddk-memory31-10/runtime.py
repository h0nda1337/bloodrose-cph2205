#!/usr/bin/env python3
"""Private read-only collection of the ARM64 runtime needed by the F.72 Vulkan HAL.
Only normal, shell-readable system ELF files. No device writes or user paths.
"""
import os, hashlib, sys, re, json, subprocess as sp, shutil
from pathlib import Path as P
sys.dont_write_bytecode=True
HERE=P(__file__).resolve().parent
G=HERE.parent
F=G.parents[1]/'target-powervr-f72-01'
OUT=G/'private'/'runtime-vk31-01'
VENDOR='/vendor/lib64'
VNDK='/apex/com.android.vndk.v31/lib64'
BIONIC='/apex/com.android.runtime/lib64/bionic'
SYSDIR='/system/lib64'
LINKER='/apex/com.android.runtime/bin/linker64'
HAL=VENDOR+'/hw/vulkan.mt6779.so'
ROOTS=[HAL,LINKER]
READ={'/vendor/lib64','/vendor/lib64/hw','/system/lib64','/system_ext/lib64',VNDK,BIONIC}
def check(ok,why):
    if not ok: raise RuntimeError(why)
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def nameok(name):
    return re.fullmatch(r'[a-zA-Z0-9_+.@-]{1,117}\.so',name) and '..' not in name
def allowed(p):
    folder,_,name=p.rpartition('/')
    return p==LINKER or (folder in READ and nameok(name))
def deps(p):
    hdr=p.read_bytes()[:20]
    check(hdr[:6]==b'\x7fELF\x02\x01' and hdr[18:]==b'\xb7\x00','need ARM64 ELF: '+p.name)
    txt=sp.check_output(['llvm-readelf','-d',str(p)],text=True,timeout=12)
    libs=re.findall(r'\(NEEDED\)[^\n]*?\[([^\]]+)\]',txt)
    check(len(libs)==txt.count('(NEEDED)') and all(nameok(s) for s in libs),'dependency list')
    return libs

def choices(name):
    check(nameok(name),'soname')
    if name in ('libc.so','libdl.so','libm.so','libdl_android.so'):
        return [BIONIC+'/'+name]
    return [d+'/'+name for d in (VENDOR,VNDK,SYSDIR,'/system_ext/lib64')]

def resolve(names):
    paths=[p for n in sorted(names) for p in choices(n)]
    available=set()
    for i in range(0,len(paths),50):
        group=paths[i:i+50]
        check(all(allowed(p) for p in group),'unexpected directory')
        out=gr.shell('for f in '+' '.join(group)+'; do if [ -r "$f" ] && [ -f "$f" ]; then echo "$f"; fi; done')
        found=set(out.split())
        check(found<=set(group),'unexpected name')
        available.update(found)
    result={n:next((p for p in choices(n) if p in available),None) for n in names}
    check(all(result.values()),'not available: '+str(sorted(n for n,p in result.items() if not p)))
    return result

def local(p,known):
    check(allowed(p),'path')
    dest=OUT/'files'/p[1:]
    check(dest.resolve().is_relative_to(OUT/'files'),'destination')
    dest.parent.mkdir(exist_ok=True,parents=True)
    if not dest.exists():
        prior=F/'private'/p[1:]
        if isinstance(known.get(p),dict) and prior.is_file():
            check(sha(prior)==known[p]['sha256'],'cached version: '+p)
            shutil.copyfile(prior,dest)
        else:
            part=dest.with_suffix('.part')
            check(not part.exists(),'unfinished copy')
            r=gr.adb(['pull',p,str(part)])
            check(not r.returncode,'cannot read '+p)
            check(1000<part.stat().st_size<40*1024*1024,'library size')
            part.rename(dest)
    return dict(sha256=sha(dest),size=dest.stat().st_size,needed=deps(dest))

def collect():
    gr.verify()
    check(gr.shell('getprop ro.vndk.version')=='31' and
          gr.shell('getprop ro.vendor.build.version.sdk')=='31','wrong VNDK')
    check(not (OUT/'manifest.json').exists(),'already collected')
    known={}
    for index in ('lib64','aux'):
        known.update(json.loads((F/(index+'.json')).read_bytes()))
    files={}
    queue=ROOTS.copy()
    seen={p.split('/')[-1]:p for p in queue}
    while queue:
        missing=set()
        for p in sorted(queue):
            files[p]=local(p,known)
            missing.update(n for n in files[p]['needed'] if n not in seen)
        total=sum(a['size'] for a in files.values())
        print(len(files),'files',total,'bytes, missing',len(missing),flush=True)
        check(len(files)<150 and total<=128*1024*1024,'dependency budget')
        additions=resolve(missing)
        seen.update(additions)
        queue=list(additions.values())
    gr.verify()
    paths=sorted(files)
    for i in range(0,len(paths),18):
        group=paths[i:i+18]
        rows=gr.shell('sha256sum '+' '.join(group)).split()
        check(rows==[x for p in group for x in (files[p]['sha256'],p)],'F.72 digest mismatch')
    gr.verify()
    doc=dict(format=1,model='CPH2205',ota=gr.tr.target.OTA,vndk=31,root=ROOTS,
             files=files,bytes=total,reader=sha(HERE/'runtime.py'))
    with (OUT/'manifest.json').open('x') as fp: json.dump(doc,fp,indent=2);fp.write('\n')
    print('verified',sha(OUT/'manifest.json'))

if __name__=='__main__':
    check(sys.argv[1:]==['--read-runtime-f72'] and not sys.flags.optimize,'read-only mode')
    check(sha(F/'read_graphics.py')=='f522fb3705684fc9db35d5a3bba476073229e158701af0ace31cc8c20819d15e','reader version')
    sys.path.insert(0,str(F))
    import read_graphics as gr
    check(P(gr.__file__).resolve()==F/'read_graphics.py','reader import')
    collect()
