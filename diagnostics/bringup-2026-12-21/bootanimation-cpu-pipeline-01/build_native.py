"""Build a VM-only PIE for a pinned Android platform ABI. Never installs the executable."""
from argparse import ArgumentParser
from pathlib import Path
from tempfile import TemporaryDirectory
from hashlib import sha256
import json, re
from build import HERE, SYS, LIB, SOURCES, HEADERS, FLAGS, sh, digest

DONOR=Path('/opt/bloodrose/erofs-vndk31-01/tree-vndk31/system/lib64')
PINS={
'libgui.so':'28a7273c56ee603c49cece46d1d6bb14b7d67eb05864e3c832b5cccd68bc34db',
'libbinder.so':'e831ee446552bd9fcf6d3ec496893c019925715d460188a30c2325cde4aaeb23',
'libandroid.so':'b930b5d0690b282c854b96747a41f24a4b98c816158949047d9972cf0f88871f',
'libbootanimation.so':'b406031576b8be9ee5fab5c7bb7b3c44b5a9f23bcab012bb614bc0eb4f57b9d9',
'libutils.so':'6432a2e6f1b52798fde2e7a9957dc88a98a526d721de41ae52affb2f566b9cc2',
'libjnigraphics.so':'3a91e23bdce1c51a885c8539e55e93f230c5ea48ea221a9b4da1a9f2bf87892b',
'libnativewindow.so':'fcaa35ec9c22274334a95df2e82711be742e79bcecb1fddc0a1b5f18bd2c8d65',
'liblog.so':'e8e9f129a36a6c0145d08574a6b80731bdd63e38fc7d24432c85f67974c263cc'}
def require(v,msg):
    if not v: raise ValueError(msg)
def build_native(out):
    require(out.parent==HERE and not out.exists(),'New output beside script required')
    require(all(digest(DONOR/k)==v for k,v in PINS.items()),'Donor ABI changed')
    before=json.loads((HERE/'artifacts-01/build.json').read_bytes())
    require(all(digest(HERE/k)==v for k,v in before['sources'].items()),'Unexpected producer source')
    with TemporaryDirectory(prefix='br-native-') as tmp:
        tmp=Path(tmp)
        objects=[]
        for i,source in enumerate([*SOURCES,'surface.cpp']):
            obj=tmp/f'{i}.o'
            flags=FLAGS if source.endswith('.c') else ['-std=c++17','-fno-rtti','-fno-exceptions',*FLAGS[1:]]
            sh(['clang-18','--target=aarch64-linux-android31','--sysroot='+str(SYS),
                '-isystem',SYS/'usr/include/aarch64-linux-android',*flags,'-fPIE','-c',source,'-o',obj])
            objects.append(obj)
        elf=tmp/'bootanimation'
        deps=[k for k in PINS if k!='libbootanimation.so']
        sh(['ld.lld-18','-m','aarch64linux','-pie','--dynamic-linker=/system/bin/linker64',
            '--build-id=sha1','--no-undefined','-z','relro','-z','now','-z','noexecstack',
            LIB/'crtbegin_dynamic.o',*objects,*[DONOR/name for name in deps],LIB/'libc.so',
            LIB/'crtend_android.o','-o',elf])
        desc=sh(['aarch64-linux-gnu-readelf','-h','-l','-d','-W','--dyn-syms',elf])
        linked=re.findall(r'Shared library: \[(.*?)\]',desc)
        require(sorted(linked)==sorted(deps+['libc.so']) and
                all(s in desc for s in ('AArch64','/system/bin/linker64','AImageDecoder_decodeImage',
                    'ANativeWindow_unlockAndPost','createSurfaceE','ProcessState4self','getSurfaceE',
                    'ASurfaceTransaction_delete','BIND_NOW')) and 'TEXTREL' not in desc and
                b'bloodrose_virt\0' in elf.read_bytes(),'Unexpected guest executable')
        report=dict(scope='VM only, ARM64 guest ABI. Not validated on hardware.',sha256=digest(elf),
                    bytes=elf.stat().st_size,sources={s:digest(HERE/s) for s in SOURCES+HEADERS+
                        ['surface.cpp','build_native.py','build.py']},donor=PINS,dependencies=linked,
                    ndk_api=31,hardware='bloodrose_virt',max_posts=128,output='bootanimation',
                    guard_property='ro.boot.hardware',readelf_sha256=sha256(desc.encode()).hexdigest())
        out.mkdir()
        (out/'bootanimation').write_bytes(elf.read_bytes())
        (out/'readelf.txt').write_text(desc)
        (out/'build.json').write_text(json.dumps(report,indent=2)+'\n')
        print(report['sha256'],report['bytes'],report['dependencies'])

if __name__=='__main__':
    p=ArgumentParser()
    p.add_argument('--output',type=Path,required=True)
    build_native(p.parse_args().output.resolve())
