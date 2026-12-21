"""Compile the isolated native producer, run host fault tests and check its dynamic imports."""
import json
from argparse import ArgumentParser
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from subprocess import check_output, run
import re

HERE = Path(__file__).resolve().parent
SYS = Path('/opt/bloodrose/tools/android-ndk-r27-min-01/sysroot')
LIB = SYS / 'usr/lib/aarch64-linux-android/31'
SOURCES = ['pipeline.c', 'source-movie/movie.c', 'window/center.c', 'window/window.c', 'android.c']
HEADERS = ['pipeline.h','source-movie/movie.h','source-movie/movie_table.inc',
           'source-movie/movie_sha.inc','window/window.h']
FLAGS = ['-std=c11','-O2','-Wall','-Wextra','-Werror','-fstack-protector-strong','-D_FORTIFY_SOURCE=2']

def sh(args):
    return check_output(args,cwd=HERE,text=True,timeout=50)

def digest(file):
    return sha256(file.read_bytes()).hexdigest()

def build(out):
    if out.parent != HERE or out.exists():
        raise ValueError('Choose a new local output directory')
    with TemporaryDirectory(prefix='br-pipeline-') as d:
        d=Path(d)
        test=d/'test'
        sh(['gcc',*FLAGS,'-pthread','-fsanitize=address,undefined','-fno-omit-frame-pointer',
            'pipeline.c','test_queue.c','-o',test])
        tests=sh([test]).strip()
        objs=[]
        for i,source in enumerate(SOURCES):
            obj=d/f'{i}.o'
            sh(['clang-18','--target=aarch64-linux-android31','--sysroot='+str(SYS),
                '-isystem',SYS/'usr/include/aarch64-linux-android',*FLAGS,'-fPIC','-fvisibility=hidden',
                '-c',source,'-o',obj])
            objs.append(obj)
        elf=d/'libbr_movie.so'
        sh(['ld.lld-18','-m','aarch64linux','-shared','-soname',elf.name,'--build-id=sha1',
            '--no-undefined','-z','relro','-z','now','-z','noexecstack','-L'+str(LIB),
            LIB/'crtbegin_so.o',*objs,'-ljnigraphics','-lnativewindow','-lc',LIB/'crtend_so.o','-o',elf])
        desc=sh(['aarch64-linux-gnu-readelf','-h','-d','-W','--dyn-syms',elf])
        deps=re.findall(r'Shared library: \[(.*?)\]', desc)
        exports=[line.split()[-1] for line in desc.splitlines() if ' GLOBAL ' in line and ' UND ' not in line]
        if (sorted(deps)!=['libc.so','libjnigraphics.so','libnativewindow.so'] or exports!=['br_play_surface']
                or 'AArch64' not in desc or 'AImageDecoder_decodeImage' not in desc or
                'ANativeWindow_unlockAndPost' not in desc or 'TEXTREL' in desc):
            raise ValueError((exports,deps,'Unexpected NDK linkage'))
        report=dict(scope='Native library only. No surface or service has been started.',
                    sha256=digest(elf),bytes=elf.stat().st_size,dependencies=deps,exports=exports,
                    sources={s:digest(HERE/s) for s in SOURCES+HEADERS+['test_queue.c','build.py']},
                    api=31,arch='arm64',queue_buffers=8,max_rgba_bytes=37140480,host_sanitizers=tests)
        out.mkdir()
        (out/elf.name).write_bytes(elf.read_bytes())
        (out/'readelf.txt').write_text(desc)
        (out/'build.json').write_text(json.dumps(report,indent=2)+'\n')
        print(tests,report['sha256'],deps)

if __name__=='__main__':
    p=ArgumentParser()
    p.add_argument('--output',type=Path,required=True)
    build(p.parse_args().output.resolve())
