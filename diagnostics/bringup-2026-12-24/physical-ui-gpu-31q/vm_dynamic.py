#!/usr/bin/env python3
"""Run the handset DLL selection and no-device fallback on ARM64 virt.
The system directory and the two read-only APEX extracts come from the
same system volume as the #31q manifest. This test does not emulate a GPU.
"""
from build_renderer import HERE as LOCAL,LAB,need,digest,pinned
import sys,json,os,re,shutil,subprocess as sp
from pathlib import Path as P
sys.path.insert(0,str(LAB/'ddk-memory31-10'))
from build_egl import NDK
from vk_files import BASE,KERNEL,configure
import build_graphics_stats as graphics
HERE=LOCAL
B=BASE/'rose-hwc'
ORIG=B/'a14'
K=BASE.parent/'kernel31-ft3518-01-link/out-copy/arch/arm64/boot/Image'
IMG='38b7577105b85c12533e79880509982bfb6c830b7d789d2d2a3705485f77beb4'
R=P('apex/com.android.runtime')
BI=R/'lib64/bionic'
SYS=P('system/lib64')
VNDK=P('apex/com.android.vndk.v34/lib64')
VEND=P('vendor/lib64')
def make(label,omit=False):
    need(not os.geteuid()==0 and re.fullmatch('dyn-[0-9]{2}',label),'offline directory')
    pinned(K,KERNEL)
    w=B/label; w.mkdir(mode=0o700)
    fs=w/'ram'; fs.mkdir()
    for n in ('dev','sys','proc','vendor/bin/hw','linkerconfig','system/bin'):
        (fs/n).mkdir(parents=True,exist_ok=True)
    sp.run(['aarch64-linux-gnu-gcc','-static','-O2','-Wall','-Werror',LOCAL/'vm_init.c','-s','-o',fs/'init'],check=True)
    sp.run([NDK/'bin/aarch64-linux-android31-clang','-Wall','-Wextra','-Werror','-O2',
            LOCAL/'vm_dynamic.c','-ldl','-o',fs/'vendor/bin/hw/rose-link'],check=True)
    receipt=json.loads(pinned(HERE/'graphics-02/verification.json',IMG).read_bytes())
    meta=json.loads(pinned(graphics.PRIVATE/'runtime-vk31-02/manifest.json',graphics.F72).read_bytes())
    config=configure(meta).replace('com.android.vndk.v31','com.android.vndk.v34').replace('dir.brvk = /system/bin','dir.brvk = /vendor/bin').replace(
        'namespace.default.permitted.paths = /system/bin','namespace.default.permitted.paths = /vendor/bin')
    assert '/apex/com.android.vndk.v34/' in config and 'vndk.v31' not in config
    (fs/'linkerconfig/ld.config.txt').write_text(config)
    runtime=graphics.runtime()
    runtime.update({'lib64/'+k:v for k,v in graphics.artifacts('renderer-01',graphics.RENDER).items()})
    need(sorted([*runtime,'etc/ueventd.rc'])==receipt['additions'],'overlay')
    pinned(HERE/'ueventd.rc',receipt['inventory']['etc/ueventd.rc']['sha256'])
    (fs/'vendor/etc').mkdir(exist_ok=True)
    sync=fs/'vendor/etc/ueventd.rc'
    shutil.copyfile(HERE/'ueventd.rc',sync)
    sync.chmod(0o444)
    need((HERE/'ueventd.rc').read_bytes()==b'/dev/pvr_sync 0660 root graphics\n','GPU sync')
    files={P('vendor')/k:pinned(p,receipt['inventory'][k]['sha256']) for k,p in runtime.items()}
    files[P('system/bin/linker64')]=ORIG/R/'bin/linker64'
    def deps(path):
        data=sp.check_output(['readelf','-dW',path]).decode()
        return re.findall(r'\(NEEDED\).*?\[([^\]]+)\]',data)
    def target(base,name):
        if base in (VEND,VEND/'hw') and VEND/name in files: return VEND/name
        if (ORIG/BI/name).is_file():return BI/name
        if base not in (BI,SYS):
            if name in meta['ll']: return SYS/name
            if name in meta['vndk'] or base==VNDK:
                if (ORIG/VNDK/name).is_file(): return VNDK/name
                raise ValueError('missing vndk '+name)
            raise ValueError('not in public dependencies '+name)
        return SYS/name
    todo=list(files)
    while todo:
        f=todo.pop()
        for soname in deps(files[f]):
            need(re.fullmatch('[a-zA-Z0-9_.+@-]+',soname),'invalid name')
            k=target(f.parent,soname)
            if k in files: continue
            x=ORIG/k
            need(x.is_file() and x.resolve().is_relative_to(ORIG),('missing',k,f))
            files[k]=x;todo.append(k)
    print(len(files),'ELFs',sum(x.stat().st_size for x in files.values()),'bytes',flush=True)
    if omit: del files[VEND/'libusc.so']
    for k,f in files.items():
        dest=fs/k
        dest.parent.mkdir(parents=True,exist_ok=True)
        shutil.copyfile(f,dest)
        dest.chmod(0o755 if dest.name=='linker64' else 0o644)
    for d in fs.rglob('*'):
        if d.is_dir():d.chmod(0o755)
    (w/'closure.json').write_text(json.dumps({str(k):digest(fs/k) for k in files},indent=2)+'\n')
    path=fs
    IMAGE=K
    with (w/'initrd').open('xb') as archive:
        parts=sorted(str(p.relative_to(path)) for p in path.rglob('*'))
        sp.run(['cpio','-H','newc','--reproducible','--owner=0:0','-o'],cwd=path,
               input=('\n'.join(parts)+'\n').encode(),stdout=archive,check=True)
    args=['qemu-system-aarch64','-nodefaults','-no-reboot','-monitor','none','-display','none',
          '-nic','none','-serial','stdio','-accel','tcg,thread=multi','-machine','virt-8.2,gic-version=3',
          '-cpu','cortex-a76','-smp','4','-m','1536M','-kernel',str(IMAGE),'-initrd','initrd',
          '-append','console=ttyAMA0 earlycon=pl011,0x09000000 rdinit=/init loglevel=7 panic=-1']
    with (w/'console.log').open('xb') as output:
        r=sp.run(args,cwd=w,timeout=80,stdin=sp.DEVNULL,stdout=output,stderr=sp.STDOUT)
    log=(w/'console.log').read_text(errors='replace')
    for row in log.splitlines():
        if any(t in row for t in ('BRVM','CANNOT LINK','execve','linker:','WARNING','Failed to execute')):print(row[:510])
    need(r.returncode==0 and 'BRVM exit=0' in log and ('BRVM absent usc detected' if omit else 'BRVM vendor elf linkage ok hardware=0') in log
         and (omit or 'BRVM AHB no device status=0' in log)
         and 'BRVM rule path=/dev/pvr_sync mode=0660 uid=0 gid=1003' in log
         and 'BRVM retained failure cleared' in log and 'BRVM fallback=3 preserved=16' in log and 'Power down' in log and 'Kernel panic' not in log,
         'VM Android linker')
    info=dict(arm64=True,hardware=False,test=label,closure=digest(w/'closure.json'),
              console=digest(w/'console.log'),sources={n:digest(LOCAL/n) for n in ['vm_dynamic.py','vm_dynamic.c','vm_init.c']},
              sync_config=digest(sync),graphics=IMG,kernel=KERNEL,loaded=not omit,fallback=True)
    (w/'verification.json').write_text(json.dumps(info,indent=2)+'\n')
    print('VM passed',digest(w/'verification.json'))
if __name__=='__main__':make(sys.argv[1],sys.argv[2:]==['--without-usc'])
