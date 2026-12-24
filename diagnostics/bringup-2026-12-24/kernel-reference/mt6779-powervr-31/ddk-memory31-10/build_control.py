"""Compile the ColorOS control independently. It cannot report kernel success."""
import build_vk as b
from build_vk import HERE,ROOT,run,need,sha,TRIPLE,NDK,LIB
from pathlib import Path
import re,json,sys,os,shutil
def build(label):
    need(not os.geteuid()==0 and re.fullmatch(r'stock-[0-9]{2}',label),'label')
    w=ROOT/label
    out=HERE.parent/'private'/label
    need(not w.exists() and not out.exists(),'choose unused label')
    parent=ROOT/'hal-02'
    need(sha(parent/'verification.json')=='f9e0c61c40efe6c25d3844a1d3f47e00a1a9f631716293787a576fdd5ccaea29','Vulkan source')
    ref=json.loads((parent/'verification.json').read_bytes())
    for name in ['quad.vert','rose.frag']:
        need(sha(HERE/name)==ref['sources'][name],'shader')
    need(sha(HERE/'control.c')=='2ccc6ccbbdbe6d5281aeaf881c4e3acc813767e42990875cae1ccfa08e119505' and
         ref['sources']['verify.c']=='3e085082d780b3ae2c5ec22540501457034bf5ff5b341a20de1fad9d339c83da','matched control and probe')
    w.mkdir()
    target=w/'br_stock'
    run('clang','--target='+TRIPLE+'31','--sysroot='+str(NDK),'-nostdlib','-fuse-ld=lld',
        '-Wl,--dynamic-linker=/system/bin/linker64',LIB/'crtbegin_dynamic.o','-O2','-std=c11',
        '-Wall','-Wextra','-Werror','-fPIE','-fstack-protector-strong','-D_FORTIFY_SOURCE=2',
        '-I',parent,'-DBR_STOCK',HERE/'control.c','-pie','-Wl,-z,relro,-z,now,-z,noexecstack',
        '-Wl,--no-undefined','-L',LIB,'-lvulkan','-lc','-lm','-ldl',LIB/'crtend_android.o','-o',target)
    data=target.read_bytes()
    need(b'stock-gm9446 verified=0' in data and b'verified=1' not in data and
         b'/vendor/lib64/' not in data and b'4.19.191+' in data,'control separation')
    deps=sorted(re.findall(r'Shared library: \[([^\]]+)\]',run('llvm-readelf','-d',target)))
    need(set(deps)=={'libc.so','libdl.so','libm.so','libvulkan.so'},'stock ABI')
    receipt=dict(name=label,binary=sha(target),sources={n:sha(HERE/n) for n in
        ('build_control.py','control.c')},shaders=ref['shaders'],generated=sha(parent/'shaders.h'),
        dependencies=deps,kernel_acceleration=False)
    out.mkdir()
    shutil.copyfile(target,out/'br_stock')
    need(sha(out/'br_stock')==sha(target),'staging')
    (out/'build.json').write_text(json.dumps(receipt,indent=2)+'\n')
    print('control',sha(out/'build.json'),sha(target))
if __name__=='__main__':build(sys.argv[1])
