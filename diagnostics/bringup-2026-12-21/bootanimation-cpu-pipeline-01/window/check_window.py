"""Host-only mock tests, pixel checks and cross-link against r27 Android API 31."""
import argparse
import ctypes as C
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import subprocess
import sys

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
NDK = Path('/opt/bloodrose/tools/android-ndk-r27-min-01/sysroot')
LIB = NDK / 'usr/lib/aarch64-linux-android/31'
INC = NDK / 'usr/include'
TABLE_SHA = 'f5785f330d250247e770ad8789d6a2e40c7ca371214eb7fc54c492a774829996'
ZIP_SHA = 'c2a20030b785594d00f418c8f997029b4989c622a6372bae367209644c63d085'
MOTOROLA = ROOT / 'motorola-bootanimation-media-01'
sys.path.insert(0, str(MOTOROLA))
from verify_scanout import movie_archive, PngReader, ZIP_SHA256


def require(ok, message):
    if not ok:
        raise ValueError(message)


def pin(path):
    data = path.read_bytes()
    return {'sha256':sha256(data).hexdigest(), 'bytes':len(data)}


def dump(path, value):
    with path.open('x') as stream:
        json.dump(value, stream, indent=2)
        stream.write('\n')


def pixels(out):
    # Linux libpng supplies an independent, already-decoded RGBA source.
    # This is not a test of the Android runtime decoder.
    header = ROOT / 'simpledrm-vm-panel-01/bootanimation-rgb-fingerprints.h'
    require(pin(header)['sha256'] == TABLE_SHA and ZIP_SHA256 == ZIP_SHA, 'Stock image identity')
    digests = {line.partition('// ')[2]: bytes(int(s,16) for s in re.findall('0x(..)', line))
               for line in header.read_text().splitlines() if '// part' in line}
    require(len(digests)==102, 'Image digest count')
    center = C.CDLL(str(out / 'libcenter-host.so')).br_center
    center.argtypes = (C.c_void_p, C.c_size_t, C.c_char_p)
    center.restype = C.c_int
    stride = 1088
    extent = stride * 4 * 2400
    target = C.create_string_buffer(extent)
    black = b'\0\0\0\xff'
    pad = b'\xa5' * ((stride-1080)*4)
    top = (black*1080 + pad)*394
    side = black*180
    baseline = PngReader()
    rows = []
    with movie_archive() as movie:
        for name, gray in digests.items():
            rgba = baseline.read(movie.read(name))
            require(len(rgba) == 720*1612*4 and rgba[3::4].count(255) == 720*1612, 'Transparent frame')
            rgb = bytearray(720*1612*3)
            for channel in range(3):
                rgb[channel::3] = rgba[channel::4]
            require(sha256(rgb).digest() == gray, 'Unexpected source RGB')
            C.memset(target, 0xa5, extent)
            require(center(target,stride,rgba) == 0, 'Centering failed')
            expected = sha256(top)
            for i in range(0,len(rgba),2880):
                expected.update(side + rgba[i:i+2880] + side + pad)
            expected.update(top)
            require(sha256(target).digest() == expected.digest(), 'Pixel or padding mismatch')
            rows.append({'movie':name,'sha256_rgba':sha256(rgba).hexdigest(),
                         'sha256_buffer_with_padding':expected.hexdigest()})
    dump(out / 'pixels.json', rows)
    return {'frames':len(rows), 'fully_opaque':True, 'native_window_exercised':False,
            'reference_decoder':'Linux libpng', 'row_padding_checked':True, 'stride_pixels':stride,
            'zip_sha256':ZIP_SHA,'rgb_table_sha256':TABLE_SHA}


def check(out):
    require('microsoft' in os.uname().release.lower() and out.parent == HERE and not out.exists(),
            'Run on local WSL with a new output folder under window')
    out.mkdir()
    env = dict(os.environ, TMPDIR=str(out))
    def run(*args):
        return subprocess.check_output(args,cwd=out,env=env,text=True)
    files = ('center.c','window.c','window.h','test_window.c','test_window_api.h','check_window.py')
    inputs = {name:pin(HERE / name) for name in files}
    warnings = ('-std=c11','-Wall','-Wextra','-Werror','-O2')
    run('gcc',*warnings,'-DBR_WINDOW_HOST_TEST','-no-pie','-fsanitize=address,undefined',
        '-fno-sanitize-recover=all','../window.c','../center.c','../test_window.c','-o','test_window')
    result = run('./test_window').strip()
    require(result.startswith('PASS '), 'Host tests failed')
    run('gcc',*warnings,'-shared','-fPIC','../center.c','-o','libcenter-host.so')
    target = ('clang-18','--target=aarch64-linux-android31','--sysroot='+str(NDK),
              '-isystem',str(INC/'aarch64-linux-android'),*warnings,'-fPIC','-fstack-protector-strong',
              '-D_FORTIFY_SOURCE=2')
    for name in ('center','window'):
        run(*target,'-c','../'+name+'.c','-o',name+'.o')
    run('ld.lld-18','-m','aarch64linux','-shared','--no-undefined','--build-id=sha1','-z','relro',
        '-z','now','-z','noexecstack','-soname','libbrwindow-check.so','-L'+str(LIB),
        LIB/'crtbegin_so.o','window.o','center.o','-ljnigraphics','-lnativewindow','-lc',
        LIB/'crtend_so.o','-o','libbrwindow-check.so')
    elf = run('aarch64-linux-gnu-readelf','-Whlds','libbrwindow-check.so')
    needed = sorted(re.findall(r'Shared library: \[(.*?)\]',elf))
    require(needed == ['libc.so','libjnigraphics.so','libnativewindow.so'] and
            'AArch64' in elf and 'JNI_OnLoad' not in elf, 'Unexpected Android ELF')
    for symbol in ('br_center','br_decode','br_post','AImageDecoder_decodeImage',
                   'ANativeWindow_lock','ANativeWindow_unlockAndPost'):
        require(symbol in elf, 'Missing Android interface ' + symbol)
    with (out/'readelf.txt').open('x') as f:
        f.write(elf)
    images = pixels(out)
    require(inputs == {name:pin(HERE / name) for name in files}, 'Sources changed while testing')
    report = {'scope':'C11 host tests and static ARM64 link only. No Android process was run.',
              'inputs':inputs, 'host_asan_ubsan':result, 'image_checks':images,
              'compiler':run('clang-18','--version').splitlines()[0], 'target':list(target),
              'api':31, 'ndk_subset':'android-ndk-r27-min-01', 'dependencies':needed,
              'ndk_headers':{h:pin(INC/'android'/h) for h in ('native_window.h','imagedecoder.h','bitmap.h')},
              'ndk_stubs':{n:pin(LIB/n) for n in needed},
              'artifacts':{p.name:pin(p) for p in sorted(out.iterdir()) if p.is_file()}}
    dump(out/'verification.json',report)
    print(result)
    print(images['frames'], 'exact frames.', needed, pin(out/'verification.json'))


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',type=Path,required=True)
    check(parser.parse_args().output.resolve())
