#!/usr/bin/env python3
"""Re-link the recorded public Mesa build for use only in the private RAM test."""
import hashlib,json,os,shlex,subprocess as sp,sys,re
from pathlib import Path as P
HERE=P(__file__).resolve().parent
MESA=P.home()/'mesa-gm9446-lab'
NDK=MESA/'android-ndk-r27d/toolchains/llvm/prebuilt/linux-x86_64'
FRESH=MESA/'fresh-two'
OBJ=FRESH/'android-legacy'
OUT=P('/opt/bloodrose/build/mt6779-pvr-31/vulkan')
STOCK='bba3dd2a769086f901e36eb88e83f8e71950a60487287ce790c6fd287236f317'
SOURCE='7374de423909888961d04752d0cb6cc3873d8166c40b428685bb6fdda017b08a'
OBJECTS='8d7327fdf22803565d12e7775d2a8047369b554646b2ae03c6c0c3156298fc95'
ENV={'PATH':'/usr/bin:/bin','LANG':'C','HOME':str(P.home())}

def check(ok,msg):
    if not ok: raise RuntimeError(msg)
def sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()
def run(*cmd):
    return sp.check_output(cmd,env=ENV,cwd=OBJ,timeout=60)
def build(name):
    check(os.geteuid()!=0 and re.fullmatch('mesa-[0-9]{2}',name),'local target')
    w=OUT/name
    check(not w.exists(),'existing folder')
    stock='src/gallium/rose-zink'
    z=NDK/'sysroot/usr/lib/aarch64-linux-android/libz.a'
    check(sha(z)=='727ef90a9a7fbade8b0725b0a8c4872b01a63ec4cd918f307cd28ca58f5b9237','static zlib')
    check(sha(OBJ/stock)==STOCK and sha(FRESH/'mesa-22.1.7/src/gallium/rose_zink.c')==SOURCE,'Mesa')
    line=run('ninja','-t','commands',stock).splitlines()[-1]+b'\n'
    check(hashlib.sha256(line).hexdigest()=='66dabd9fd9739348785dbe6e51f0e4357c5aeb90478ffb037d2279ea88b7e692','link recipe')
    args=shlex.split(line.decode())
    check(args[0]==str(NDK/'bin/aarch64-linux-android31-clang++') and
          args.count(stock)==1 and args[args.index(stock)-1]=='-o','compiler and target')
    def inputs():
        return {v:sha(OBJ/v) for v in args if v.endswith(('.o','.a'))}
    objects=inputs()
    check(len(objects)==14 and hashlib.sha256(json.dumps(objects,sort_keys=True).encode()).hexdigest()==OBJECTS,'Mesa objects')
    sources={n:sha(HERE/n) for n in ['hal.h','mesa_client.c','build_mesa.py']}
    check(sources['hal.h']=='5451dac7e048ce14ce13f717b8d4211979c12679a046da107c22c1a780bbf069','HAL layout')
    w.mkdir(mode=0o700)
    replay=[str(w/'original') if a==stock else a for a in args]
    run(*replay)
    check(sha(w/'original')==STOCK,'link control')
    (w/'br_hardware.h').write_text((HERE/'hal.h').read_text().split('#define INSTANCE_API(X)')[0])
    run(NDK/'bin/aarch64-linux-android31-clang','-std=c11','-Wall','-Wextra','-Werror',
        '-O2','-fPIE','-fstack-protector-strong','-D_FORTIFY_SOURCE=2','-I',w,'-c',
        HERE/'mesa_client.c','-o',w/'client.o')
    final=[a if a!=stock else str(w/'br_zink') for a in args if a not in ('-lvulkan','-lz')]
    final.insert(final.index('-Wl,--whole-archive'),str(w/'client.o'))
    final.insert(final.index('-Wl,--end-group'),str(z))
    run(*final,'-ldl','-Wl,-z,noexecstack,-z,relro,-z,now')
    elf=w/'br_zink'
    text=run(NDK/'bin/llvm-readelf','-hlWd',elf).decode()
    libs=sorted(re.findall(r'\(NEEDED\).*?\[([^\]]+)\]',text))
    check(libs==['libc.so','libdl.so','liblog.so','libm.so'] and
          'AArch64' in text and '/system/bin/linker64' in text and 'BIND_NOW' in text and 'GNU_RELRO' in text
          and 'TEXTREL' not in text and elf.stat().st_size<16*1024**2,'Android links: '+str(libs))
    check(inputs()==objects and all(sources[f]==sha(HERE/f) for f in sources),'changed source')
    notes=dict(sources=sources,program=sha(elf),size=elf.stat().st_size,
               demo=SOURCE,original=STOCK,objects=OBJECTS,libz=sha(z),libs=libs,hardware=False)
    (w/'verification.json').write_text(json.dumps(notes,indent=2)+'\n')
    print('control',sha(w/'original'),'candidate',sha(elf),elf.stat().st_size,'receipt',sha(w/'verification.json'))
if __name__=='__main__': build(sys.argv[1])
