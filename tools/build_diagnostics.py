#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause
# Copyright (c) 2026 h0nda1337
"""Crossbuild one local diagnostic from source; no image/flash/USB action.

Static helpers use an explicitly supplied Zig C compiler (musl). The separate
HMI client requires genuine Android NDK API31 CRT/headers/link stubs and Bionic
at runtime. NDK stubs must never be packaged as runtime libraries.
"""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import sys

sys.dont_write_bytecode=True
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'diagnostics'))
from bloodrose_identity import c_header, load_identity

SOURCES={
    'collector':'probe-source-v4-mt6360-observe/capture_init.c',
    'crc':'helpers/crc/i2c_crc.c',
    'identity':'helpers/identity/i2c_identity.c',
    'observe':'helpers/observe/mt6360_observe.c',
    'bpf':'helpers/bpf/bpf_probe.c',
    'hmi':'helpers/hmi/gralloc_hmi.c',
}


def run(argv):
    result=subprocess.run([str(x) for x in argv],capture_output=True)
    if result.returncode:
        raise RuntimeError(result.stderr.decode(errors='replace'))


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('helper',choices=SOURCES)
    parser.add_argument('--identity',required=True,type=Path)
    parser.add_argument('--output-dir',required=True,type=Path)
    parser.add_argument('--zig',help='Explicit Zig executable for static helpers')
    parser.add_argument('--clang',help='Explicit Clang executable for Android HMI')
    parser.add_argument('--lld',help='Explicit ld.lld executable for Android HMI')
    parser.add_argument('--ndk-sysroot',type=Path,help='Official Android NDK sysroot, not host libc')
    args=parser.parse_args()
    identity=load_identity(args.identity,allow_test=False)
    output=args.output_dir.resolve()
    for name in ('diagnostics','tools','docs','kernel','LICENSES'):
        if output==ROOT/name or ROOT/name in output.parents:
            parser.error('Build outputs must stay outside public source subtrees')
    if args.helper=='hmi':
        if not (args.clang and args.lld and args.ndk_sysroot):
            parser.error('HMI requires explicit --clang, --lld and --ndk-sysroot')
        sysroot=args.ndk_sysroot.resolve()
        lib=sysroot/'usr/lib/aarch64-linux-android/31'
        required=[lib/n for n in ('crtbegin_dynamic.o','crtend_android.o','libc.so','libdl.so')]
        if not all(p.is_file() for p in required):
            parser.error('Missing genuine API31 CRT/link inputs; no fallback toolchain')
        pinned={
            'crtbegin_dynamic.o':'7883ebea519f849309abce24a275aab0a34c9bf65e80063045c26fee7b17f97a',
            'crtend_android.o':'60ac71634f21a7b2ba70e0c60deaaeee2058f4aa06b7000dc63677771a87c3b6',
            'libc.so':'ed30aff900e0bd6468ae5ee9011cd4d7c4c918a620788a2a82ba0d4ce8fe385b',
            'libdl.so':'3d72d67860c21c4f1ede92a0d0794651358b66bb55f7627d93b3d88e6aa210c2',
        }
        if any(hashlib.sha256(path.read_bytes()).hexdigest()!=pinned[path.name] for path in required):
            parser.error('CRT/link inputs differ from reviewed official NDKr27 API31; review a new toolchain explicitly')
    elif not args.zig:
        parser.error('Static helpers require an explicit --zig executable')
    output.mkdir(parents=True,exist_ok=True)
    header=output/'bloodrose_private_identity.h'
    with header.open('x',encoding='utf-8',newline='\n') as stream:
        stream.write(c_header(identity))
    source=ROOT/'diagnostics'/SOURCES[args.helper]
    binary=output/args.helper
    if binary.exists():
        parser.error('Use a fresh output directory')
    if args.helper=='hmi':
        obj=output/'gralloc_hmi.o'
        run([args.clang,'--target=aarch64-linux-android31','--sysroot='+str(sysroot),
             '-isystem',sysroot/'usr/include/aarch64-linux-android','-std=c11','-Wall','-Wextra','-Werror','-O2',
             '-fPIE','-fstack-protector-strong','-D_FORTIFY_SOURCE=2','-I'+str(output),'-c',source,'-o',obj])
        run([args.lld,'-m','aarch64linux','-pie','--dynamic-linker=/system/bin/linker64','--no-undefined',
             '--build-id=sha1','-z','relro','-z','now','-z','noexecstack','-L'+str(lib),
             lib/'crtbegin_dynamic.o',obj,'-lc','-ldl',lib/'crtend_android.o','-o',binary])
    else:
        run([args.zig,'cc','-target','aarch64-linux-musl','-static','-std=c11','-Wall','-Wextra','-Werror',
             '-O2','-I'+str(output),source,'-o',binary])
    result={'scope':'New local crossbuild only; not executed or accepted for packaging/phone',
            'helper':args.helper,'source_sha256':hashlib.sha256(source.read_bytes()).hexdigest(),
            'binary_sha256':hashlib.sha256(binary.read_bytes()).hexdigest(),'binary_bytes':binary.stat().st_size,
            'identity_config_required':True,'host_test_identity':False,'images_created':0,'device_operations':0}
    (output/'build-receipt.json').write_text(json.dumps(result,indent=2)+'\n')
    print(json.dumps(result))


if __name__=='__main__':
    main()
