#!/usr/bin/env python3
"""Build a HAL client, a VM linker test and host-only reference controls."""
from pathlib import Path as P
import argparse, hashlib, json, os, subprocess as sp, sys, re, struct
HERE=P(__file__).resolve().parent
BR=P('/opt/bloodrose')
ROOT=BR/'build/mt6779-pvr-31/vulkan'
TOOLS=ROOT/'tools/local/usr'
NDK=BR/'tools/android-ndk-r27-min-01/sysroot'
TC=BR/'toolchains/llvm-19.1.7-noble/root/usr'
TRIPLE='aarch64-linux-android'
LIB=NDK/('usr/lib/'+TRIPLE+'/31')
BIN=TC/'lib/llvm-19/bin'
ENV={'PATH':f'{BIN}:/usr/bin:/bin','LANG':'C','LD_LIBRARY_PATH':f'{TC}/lib/x86_64-linux-gnu:{TC}/lib/llvm-19/lib'}
def run(*cmd, env=ENV):
    return sp.check_output(cmd, env=env, text=True,timeout=40)
def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()
def need(test, name):
    if not test: raise RuntimeError(name)
def build(work):
    work.mkdir()
    ddk_errors=ROOT.parent/'ddk-06/src/include/pvrsrv_errors.h'
    need(sha(ddk_errors)=='29a423ef395f211295ba4f04211d20b6a92a2ba83fc9c7329af8d9ef3c0c617f','DDK error names')
    (work/'pvrsrv_errors.h').write_bytes(ddk_errors.read_bytes())
    shaders={}
    with (work/'shaders.h').open('x') as f:
        for stage, glsl in [('vert','quad.vert'),('frag','rose.frag')]:
            binary = work/(stage+'.spv')
            run(TOOLS/'bin/glslangValidator','-V','--target-env','vulkan1.0','-o',binary,HERE/glsl)
            run(TOOLS/'bin/spirv-val','--target-env','vulkan1.0',binary)
            code=binary.read_bytes()
            words=struct.unpack('<%dI'%(len(code)//4),code)
            need(words[0]==0x07230203 and words[1]==0x10000,'SPIR-V')
            f.write('static const uint32_t br_'+stage+'[] = {'+','.join(hex(v) for v in words)+'};\n')
            shaders[stage]=sha(binary)
    for name in ['vulkan','vk_video']:
        (work/name).symlink_to(NDK/'usr/include'/name,target_is_directory=True)
    args=['-O2','-std=c11','-Wall','-Wextra','-Werror','-fPIE','-fstack-protector-strong',
          '-D_FORTIFY_SOURCE=2','-I',work,HERE/'verify.c']
    link=['-pie','-Wl,-z,relro,-z,now,-z,noexecstack','-Wl,--no-undefined']
    target=work/'br_vk'
    run('clang','--target='+TRIPLE+'31','--sysroot='+str(NDK),'-nostdlib','-fuse-ld=lld',
        '-Wl,--dynamic-linker=/system/bin/linker64',LIB/'crtbegin_dynamic.o',*args,
        '-DBR_HAL','-DVK_NO_PROTOTYPES',*link,'-L',LIB,'-lc','-lm','-ldl','-llog',LIB/'crtend_android.o','-o',target)
    run('clang','--target='+TRIPLE+'31','--sysroot='+str(NDK),'-nostdlib','-fuse-ld=lld',
        '-Wl,--dynamic-linker=/system/bin/linker64',LIB/'crtbegin_dynamic.o',*args[:-1],HERE/'link_check.c',
        '-DVK_NO_PROTOTYPES',*link,'-L',LIB,'-lc','-lm','-ldl','-llog',LIB/'crtend_android.o','-o',work/'vm_link')
    meta=run('llvm-readelf','-hlWd',target)
    need('AArch64' in meta and 'DYN' in meta and '/system/bin/linker64' in meta,'ARM64 ELF')
    libs=sorted(re.findall(r'Shared library: \[([^\]]+)\]',meta))
    need(set(libs)=={'libc.so','libdl.so','libm.so','liblog.so'},'ELF deps')
    need('RPATH' not in meta and 'RUNPATH' not in meta and 'TEXTREL' not in meta,'ELF paths')
    vulkan=run('llvm-nm','-D','-u',target)
    need('dlopen' in vulkan and 'dlsym' in vulkan,'HAL linkage')
    for f in ['vkCreateGraphicsPipelines','vkCmdDraw','vkCmdCopyImageToBuffer','vkWaitForFences',
              '/vendor/lib64/hw/vulkan.mt6779.so','BR_STAGE','kernel-or-render-node','PowerVR Rogue GM9446']:
        need(f.encode() in target.read_bytes(),f)
    reference,negative=work/'reference',work/'reject_host'
    for binfile,defs in [(reference,['-DHOST_REFERENCE']),(negative,[])]:
        run('gcc','-D_POSIX_C_SOURCE=200809L',*defs,*args,*link,'-l:libvulkan.so.1','-o',binfile)
    env={'PATH':'/usr/bin:/bin','LANG':'C','HOME':str(work),'XDG_RUNTIME_DIR':str(work),
         'MESA_SHADER_CACHE_DISABLE':'true','LP_NUM_THREADS':'2','VK_ICD_FILENAMES':'/usr/share/vulkan/icd.d/lvp_icd.json',
         'VK_LAYER_PATH':str(TOOLS/'share/vulkan/explicit_layer.d'),
         'VK_INSTANCE_LAYERS':'VK_LAYER_KHRONOS_validation',
         'LD_LIBRARY_PATH':str(TOOLS/'lib/x86_64-linux-gnu')}
    outputs={}
    for label,binfile in [('reject',negative),('model',reference)]:
        p=sp.run([binfile],capture_output=True,text=True,env=env,timeout=15)
        msg=(p.stdout+p.stderr).strip()
        print(msg[:1200])
        if label=='reject':
            need(p.returncode!=0 and 'step=kernel-or-render-node' in msg and 'verified=0' in msg,'host accepted')
        else:
            need(p.returncode==0 and re.fullmatch('BR_VK status=host-reference verified=0 vendor=0x[0-9a-f]+ device=0x[0-9a-f]+ driver=[0-9]+ frames=2 pixels=24576 bad=0',msg),'validation or pixels')
        outputs[label]=msg
    return dict(build='AArch64 Android API 31',probe=sha(target),bytes=target.stat().st_size,linker='/system/bin/linker64',
        dependencies=libs,shaders=shaders,host=outputs,hardware_exercised=False,
        vm_link=sha(work/'vm_link'),
        sources={n:sha(HERE/n) for n in ['quad.vert','rose.frag','verify.c','build_vk.py','hal.h','link_check.c','vk_events.h']},
        tools={p.name:sha(p) for p in (ROOT/'tools').glob('*.deb')})
if __name__=='__main__':
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('label')
    n=ap.parse_args().label
    need(os.geteuid()!=0 and re.fullmatch('[a-z0-9-]+',n),'Non-root WSL only')
    os.umask(0o077)
    work=ROOT/n
    report=build(work)
    (work/'verification.json').write_text(json.dumps(report,indent=2)+'\n')
    print('OK',report['probe'])
