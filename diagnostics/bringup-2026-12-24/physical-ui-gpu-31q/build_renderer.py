#!/usr/bin/env python3
"""Build local Android arm64 renderer libraries. No adb or boot operations."""
from pathlib import Path as P
from hashlib import sha256
import json,os,re,subprocess as sp,sys,shutil,tempfile
HERE=P(__file__).resolve().parent
LAB=HERE.parent/'kernel-reference/mt6779-powervr-31'
S=LAB/'ddk-memory31-10'
def digest(path):
    return sha256(path.read_bytes()).hexdigest()
def need(pred,msg):
    if not pred:
        raise ValueError(msg)
def pinned(path,h):
    need(digest(path)==h,str(path))
    return path
def build():
    need(os.geteuid()!=0,'unprivileged build only')
    for f,h in {'hal.h':'5451dac7e048ce14ce13f717b8d4211979c12679a046da107c22c1a780bbf069',
        'build_egl.py':'b70376db4a6a356a51b768eb426c94a1876e4dfb6ca02f707ccfce2986dc2aa7',
        'build_mesa.py':'7fd17f750007882ea7dc511048f2e9025891aada4f5254480e7f509630b77009'}.items():
        pinned(S/f,h)
    sys.path.insert(0,str(S))
    import build_egl as base
    parent=base.OUT/'egl-01'
    evidence=pinned(parent/'verification.json','536cbfddbbeff4ce249a51bde4d7a2e53ca64ff5f47a9dd2622626c76ffa8cb0')
    meta=json.loads(evidence.read_bytes())
    for name,h in meta['files'].items(): pinned(parent/name,h)
    out=HERE/'renderer-01'
    inputs={n:digest(HERE/n) for n in ['build_renderer.py','br_layers.h','br_bounds.h','br_gles.c','hwc_client.c','br_gpu_diag.h','br_ahb.h','br_ahb.c']}
    need(not out.exists(),'publish only to a new directory')
    with tempfile.TemporaryDirectory(prefix='br-graphics-') as temp:
        w=P(temp)
        for f in ('libglapi.so','libEGL_rose.so','libGLESv2_rose.so'):
            shutil.copyfile(parent/f,w/f)
        (w/'br_hardware.h').write_text((S/'hal.h').read_text().split('#define INSTANCE_API(X)')[0])
        cc=base.NDK/'bin/aarch64-linux-android31-clang'
        flags=[cc,'-std=c11','-fPIC','-O2','-fvisibility=hidden','-fstack-protector-strong','-Wall',
               '-Wextra','-Werror','-D_FORTIFY_SOURCE=2','-ffile-prefix-map='+str(HERE)+'=/br/graphics','-I',w]
        base.run(*flags,'-c',HERE/'hwc_client.c','-o',w/'client.o')
        # Keep the original ABI control independent of the AHB experiment.
        previous=pinned(HERE.parent/'physical-ui-gpu-31o/hwc_client.c',
            '98d080012d264b1283e0d39fb1a28c908f4b410bed4d61b52389e2a97497fb97')
        base.run(*flags,'-c',previous,'-o',w/'previous.o')
        base.relink(w,w/'previous.o')
        base.run(*flags,'-c',HERE/'br_ahb.c','-o',w/'ahb.o')
        # Retain the stock build check and export one read-only progress function.
        args,target=base.driver_recipe()
        original=next(a for a in args if a.endswith('/dri_rose.sym'))
        export=P(original).read_text()
        need(''.join(export.split())=='{global:__driDriverGetExtensions_zink;local:*;};','export list')
        symbols=w/'dri.sym'
        symbols.write_text(export.replace('  local:', '    br_zink_status_v1;\n    br_zink_ahb_status_v1;\n  local:'))
        driver=w/'zink_dri.so'
        z=base.NDK/'sysroot/usr/lib/aarch64-linux-android/libz.a'
        cmd=[driver if a==target else symbols if a==original else a for a in args if a not in ('-lz','-lvulkan')]
        cmd.insert(cmd.index('-Wl,--start-group'),w/'client.o')
        cmd.insert(cmd.index('-Wl,--start-group'),w/'ahb.o')
        cmd.insert(cmd.index('-Wl,--end-group'),z)
        base.run(*cmd,'-lnativewindow','-ldl','-Wl,-z,noexecstack,-z,relro,-z,now')
        base.run(base.NDK/'bin/llvm-strip','--strip-unneeded',driver)
        lib='libbr_gles.so'
        base.run(*flags,'-shared','-Wl,-soname,'+lib,'-Wl,--no-undefined,-z,now,-z,relro,-z,noexecstack',
            HERE/'br_gles.c','-L'+str(w),'-lEGL_rose','-lGLESv2_rose','-llog','-o',w/lib)
        base.run(base.NDK/'bin/llvm-strip','--strip-unneeded',w/lib)
        keep=['libglapi.so','libEGL_rose.so','libGLESv2_rose.so','zink_dri.so',lib]
        deps={}
        for f in keep:
            report=base.run(base.NDK/'bin/llvm-readelf','--dyn-symbols','-hdWl',w/f).decode()
            deps[f]=re.findall(r'\(NEEDED\).*?\[([^\]]+)\]',report)
            need('AArch64' in report and 'GNU_RELRO' in report and 'TEXTREL' not in report and
                set(deps[f])<=set(keep+['libc.so','libm.so','libdl.so','liblog.so','libnativewindow.so']),'ELF '+f)
            if f=='zink_dri.so':
                need('br_zink_ahb_status_v1' in report and 'AHardwareBuffer_isSupported' in report
                     and 'br_zink_status_v1' in report and '__driDriverGetExtensions_zink' in report and
                     not re.search(r'\bUND vk',report) and set(deps[f])=={'libc.so','libm.so','libdl.so','liblog.so','libglapi.so','libnativewindow.so'}
                     and 'BIND_NOW' in report and (w/f).stat().st_size<16*1024**2,'driver and diagnostic')
            if f==lib:
                need('br_compose_v1' in report and 'br_compose_retained_v2' in report and 'BIND_NOW' in report and
                    {'libEGL_rose.so','libGLESv2_rose.so'}<=set(deps[f]),'private EGL and GLES')
        need(all(digest(HERE/k)==v for k,v in inputs.items()),'source drift')
        info=dict(source=inputs,parent=digest(evidence),files={f:digest(w/f) for f in keep},deps=deps,api=31)
        with tempfile.TemporaryDirectory(dir=HERE) as base_temp:
            folder=P(base_temp)/'result'
            folder.mkdir()
            for f in keep: shutil.copyfile(w/f,folder/f)
            (folder/'build.json').write_text(json.dumps(info,indent=2)+'\n')
            folder.rename(out)
    print('ARM64 renderer',digest(out/'build.json'),info['files'][lib])
if __name__=='__main__':
    build()
