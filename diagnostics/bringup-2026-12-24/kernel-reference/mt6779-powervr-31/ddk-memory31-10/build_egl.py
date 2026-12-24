#!/usr/bin/env python3
"""Build the private ARM64 EGL/GLES pbuffer test for the CPH2205 kernel 31.
Use the unmodified verified EGL demo, relinking only its private Zink driver.
"""
from build_mesa import NDK,FRESH,HERE,OUT,check,sha,ENV
import hashlib,json,re,shlex,subprocess as sp,os,sys,shutil
from pathlib import Path as P
OBJ=FRESH/'android-egl'
BASE=FRESH/'rose-egl'
SOURCE=HERE.parents[4]/'outputs/BloodRose/mesa-powervr-gm9446/demo/rose_egl.c'
SOURCE_PIN='e2fdee1751b11088dfd20dcf5851c3e1971b84e092f953a8ec29826d337981f2'
LINK='b811f72315f2d51e50517c50415a2bdbb01af0080b1e0d6e31dac95b845d0c9b'
OBJECTS='675fe71aa910f19029808f06f69ba3ce368ed242aaead1f26dc4cb8e8effcbe9'
ORIGINAL={
    'rose-egl':'3153b72b43fb95f21f95fe6ae00efe1d57bab84a14aa7ff2ecb913c6ae0a2cf4',
    'zink_dri.so':'d219c73a60a7334fa85d38759365e6cc4469fa0fc6f616083c9bf7a010e5cb3e',
    'libEGL_rose.so':'7497a668e7d32557ac18d3f1c4bfcd1cfb169a5a93ddbb506bff00dff35c4abc',
    'libGLESv2_rose.so':'f61a94511bbde81814ebbb5cd4c4d16b72c9310e8267bc5d3105df64362fa7f3',
    'libglapi.so':'03c39b8091ba8db1c70a919a3ba97cd0c11168dd6bac8b7ca4f99b4572da5d31',
}
def run(*cmd):
    return sp.check_output(cmd,env=ENV,cwd=OBJ,timeout=90)
def driver_recipe():
    target='src/gallium/targets/dri/libgallium_dri.so'
    raw=run('ninja','-t','commands',target).splitlines()[-1]+b'\n'
    check(hashlib.sha256(raw).hexdigest()==LINK,'Mesa link line')
    args=shlex.split(raw.decode())
    check(args[0]==str(NDK/'bin/aarch64-linux-android31-clang++') and
          args.count(target)==1 and args[args.index(target)-1]=='-o','DRI link')
    objects={v:sha(OBJ/v) for v in args if not v.startswith('-') and
             v.endswith(('.o','.a','.so','.dyn','.sym')) and v!=target}
    check(len(objects)==24 and hashlib.sha256(json.dumps(objects,sort_keys=True).encode()).hexdigest()==OBJECTS,'24 Mesa inputs')
    return args,target

def relink(work,client,additional=()):
    args,target=driver_recipe()
    z=NDK/'sysroot/usr/lib/aarch64-linux-android/libz.a'
    check(sha(z)=='727ef90a9a7fbade8b0725b0a8c4872b01a63ec4cd918f307cd28ca58f5b9237','NDK zlib')
    stock=work/'control.so'
    run(*(stock if a==target else a for a in args))
    run(NDK/'bin/llvm-strip','--strip-unneeded',stock)
    check(sha(stock)==ORIGINAL['zink_dri.so'],'DRI control')
    final=work/'zink_dri.so'
    cmd=[final if a==target else a for a in args if a not in ('-lz','-lvulkan')]
    cmd.insert(cmd.index('-Wl,--start-group'),client)
    cmd.insert(cmd.index('-Wl,--end-group'),z)
    run(*cmd,*additional,'-ldl','-Wl,-z,noexecstack,-z,relro,-z,now')
    run(NDK/'bin/llvm-strip','--strip-unneeded',final)
    deps=run(NDK/'bin/llvm-readelf','-dWl',final).decode()
    symbols=run(NDK/'bin/llvm-readelf','--dyn-symbols','-W',final).decode()
    check(set(re.findall(r'\(NEEDED\).*?\[([^\]]+)\]',deps))==
          {'libc.so','libm.so','libdl.so','liblog.so','libglapi.so'}
          and all(x in deps for x in ['GNU_RELRO','BIND_NOW']) and 'TEXTREL' not in deps
          and '__driDriverGetExtensions_zink' in symbols and not re.search(r'\bUND vk',symbols)
          and final.stat().st_size<16*1024**2,'DRI loader and dependencies')
    check((args,target)==driver_recipe(),'inputs changed')

def build(label):
    check(os.geteuid()!=0 and re.fullmatch(r'egl-[0-9]{2}',label),'build label')
    control=OUT/'mesa-01/verification.json'
    check(sha(control)=='d978705e16cec72d3e1787a5f4b30a74a2a03b41e634e29c9516967b9bcdb6bd','probe-21')
    m=json.loads(control.read_bytes())
    check(all(sha(HERE/f)==h for f,h in m['sources'].items()),'HAL client')
    check(sha(SOURCE)==SOURCE_PIN and all(sha(BASE/f)==v for f,v in ORIGINAL.items()),'original program')
    w=OUT/label
    w.mkdir(mode=0o700)
    inputs={n:sha(HERE/n) for n in [*m['sources'],'build_egl.py']}
    for n in ORIGINAL:
        if n!='zink_dri.so':
            shutil.copyfile(BASE/n,w/n)
    (w/'br_hardware.h').write_text((HERE/'hal.h').read_text().split('#define INSTANCE_API(X)')[0])
    run(NDK/'bin/aarch64-linux-android31-clang','-std=c11','-O2','-Wall','-Wextra','-Werror',
        '-fPIC','-fstack-protector-strong','-D_FORTIFY_SOURCE=2','-I',w,
        '-c',HERE/'mesa_client.c','-o',w/'client.o')
    relink(w,w/'client.o')
    check(all(sha(HERE/n)==h for n,h in inputs.items()),'source drift')
    manifest=dict(sources=inputs,files={n:sha(w/n) for n in ORIGINAL},objects=OBJECTS,
                  original=ORIGINAL,demo=SOURCE_PIN,mesa=sha(control),physical=False)
    (w/'verification.json').write_text(json.dumps(manifest,indent=2)+'\n')
    print('egl',label,'driver',manifest['files']['zink_dri.so'],'pin',sha(w/'verification.json'))
if __name__=='__main__':build(sys.argv[1])
