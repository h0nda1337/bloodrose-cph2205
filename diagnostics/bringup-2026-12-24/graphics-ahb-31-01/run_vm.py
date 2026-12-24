#!/usr/bin/env python3
"""Build the ABI test in its own fresh RAM disk. No USB, adb, flashing or networking."""
import sys, os, json, re, shutil, subprocess as sp
from pathlib import Path as P
from hashlib import sha256

LOCAL=P(__file__).resolve().parent
REF=LOCAL.parent/'physical-ui-gpu-31o'
D=P('/opt/bloodrose/build/mt6779-pvr-31')
ORIG=D/'rose-hwc/dyn-10'
NDK=P('/home/bloodrose/mesa-gm9446-lab/android-ndk-r27d/toolchains/llvm/prebuilt/linux-x86_64')
K=D.parent/'kernel31-ft3518-01-link/out-copy/arch/arm64/boot/Image'
def need(yes,what):
    if not yes: raise ValueError(what)
def digest(p):
    return sha256(p.read_bytes()).hexdigest()
def pinned(p,pin):
    need(p.is_file() and digest(p)==pin,str(p))
    return p
def run(label):
    need(os.geteuid()!=0 and re.fullmatch('ahb-[0-9]{2}',label),'Unprivileged test directory required')
    proof=json.loads(pinned(ORIG/'verification.json','67116d6dc542334badfe286fed81a4ee82f66eb62532f60824cef2c72ba02f02').read_bytes())
    pinned(K,proof['kernel'])
    gfx=json.loads(pinned(REF/'graphics-02/verification.json',proof['graphics']).read_bytes())
    image=gfx['inventory']
    need(all(name in image for name in ('lib64/libminigbm_gralloc.so','lib64/egl/libEGL_angle.so',
        'lib64/hw/vulkan.mt6779.so','lib64/hw/vulkan.pastel.so')),'Expected app stack')
    need('lib64/hw/gralloc.rogue.so' not in image,'Unexpected mapper')
    files=json.loads(pinned(ORIG/'closure.json',proof['closure']).read_bytes())
    need(len(files)==93 and files['vendor/lib64/hw/vulkan.mt6779.so']==
        image['lib64/hw/vulkan.mt6779.so']['sha256'],'GPU HAL')
    files.update({'init':'fb8c8a6560a134ce4e3705c98f0638af8c2ece61c0aa992f954da7fa9a1de863',
        'linkerconfig/ld.config.txt':'dc2a9f8bda0db5868beccf25760b52dd2525c8ee14109ef9206775553c3a85a3',
        'vendor/etc/ueventd.rc':proof['sync_config']})
    w=D/'rose-hwc'/label
    w.mkdir(mode=0o700)
    fs=w/'ram'
    fs.mkdir(mode=0o755)
    for name in ['dev','sys','proc','vendor/bin/hw','system/bin']:
        (fs/name).mkdir(exist_ok=True,parents=True)
    for name,h in files.items():
        path=P(name)
        need(not path.is_absolute() and '..' not in path.parts,'Input path')
        src=pinned(ORIG/'ram'/name,h)
        dest=fs/name
        dest.parent.mkdir(parents=True,exist_ok=True)
        shutil.copyfile(src,dest)
        dest.chmod(0o755 if name in ('init','system/bin/linker64') else 0o644)
    for d in fs.rglob('*'):
        if d.is_dir():d.chmod(0o755)
    client=fs/'vendor/bin/hw/rose-link'
    sp.run([NDK/'bin/aarch64-linux-android31-clang','-std=c11','-O2','-fstack-protector-strong',
            '-D_FORTIFY_SOURCE=2','-Wall','-Wextra','-Werror','-Wl,-z,relro,-z,now,-z,noexecstack',
            LOCAL/'br_ahb.c',LOCAL/'test_ahb.c','-lnativewindow','-o',client],check=True)
    symbols=sp.check_output([NDK/'bin/llvm-readelf','-dW','--dyn-syms',client],text=True)
    need('AHardwareBuffer_isSupported' in symbols and 'libnativewindow.so' in symbols and
         'AHardwareBuffer_allocate' not in symbols and 'AHardwareBuffer_lock' not in symbols,
         'Expected query ABI')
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
        if any(t in row for t in ('BRVM','BRTEST','CANNOT LINK','execve','linker:','WARNING','Failed to execute')):print(row[:510])
    need(r.returncode==0 and 'BRVM exit=0' in log and 'BRTEST simulated=32 physical=0 allocation=0 import=0' in log
         and 'Power down' in log and 'Kernel panic' not in log,'VM result')
    result=dict(arm64=True,physical=False,simulated_cases=32,hardware_buffer_import_verified=False,
        control=proof['graphics'],binary=digest(client),console=digest(w/'console.log'),kernel=digest(K),
        sources={k:digest(LOCAL/k) for k in ('test_ahb.c','br_ahb.h','br_ahb.c','run_vm.py')})
    (w/'result.json').write_text(json.dumps(result,indent=2)+'\n')
    print('Offline ABI controls passed',digest(w/'result.json'))
if __name__=='__main__': run(sys.argv[1])
