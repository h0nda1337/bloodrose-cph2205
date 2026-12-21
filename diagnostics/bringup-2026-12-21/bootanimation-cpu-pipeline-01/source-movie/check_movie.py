"""Recreate the table, test with the ZIP via stdin and produce a local ARM64 object."""
import argparse
from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
from zipfile import ZipFile
from generate import HERE, NAMES, ZIP_PIN, entries, generate, original, require

NDK = Path('/opt/bloodrose/tools/android-ndk-r27-min-01/sysroot')
COMMON = ['-std=c11','-Wall','-Wextra','-Werror']
CROSS = ['clang-18','--target=aarch64-linux-android31','--sysroot='+str(NDK),
         '-isystem',str(NDK/'usr/include/aarch64-linux-android'),*COMMON,
         '-O3','-fPIC','-fstack-protector-strong','-D_FORTIFY_SOURCE=2','-c','movie.c']


def check():
    raw = original()
    rows = generate(raw)
    for bad in (b'',raw[:100],raw[:-1]+b'\xff'):
        require(bad != raw,'Invalid test fixture')
        try:
            entries(bad)
        except ValueError:
            continue
        raise ValueError('Unknown input accepted by generator')
    with TemporaryDirectory(dir=HERE) as tmp:
        root = Path(tmp)
        env = dict(os.environ,TMPDIR=str(root))
        host = root/'test'
        subprocess.run(['gcc',*COMMON,'-O2','-no-pie','-fsanitize=address,undefined',
                        '-fno-sanitize-recover=all','-pthread','movie.c','test_movie.c','-o',host],
                       cwd=HERE,env=env,check=True)
        lines = subprocess.check_output([host],input=raw,env=env,cwd=HERE).splitlines()
        with ZipFile(BytesIO(raw)) as z:
            for i,(line,name,row) in enumerate(zip(lines,NAMES,rows,strict=True)):
                slot,frame,offset,size = map(int,line.split())
                require(slot == i and (offset,size,frame)==row, 'C table differs')
                expected = z.read(name)
                require(f'part{int(frame>=61)}/poweron_{frame:02d}.png' == name and
                        raw[offset:offset+size] == expected,'Incorrect bytes or frame ID')
        out = root/'movie.o'
        subprocess.run([*CROSS,'-o',out],cwd=HERE,env=env,check=True)
        obj = out.read_bytes()
        require(obj[:6]==b'\x7fELF\x02\x01' and obj[16:20]==b'\x01\x00\xb7\x00','Expected AArch64 REL')
        nm = subprocess.check_output(['llvm-nm-19','-g',out],text=True).splitlines()
        exports = sorted(s.split()[-1] for s in nm if ' T ' in s)
        imports = sorted(s.split()[-1] for s in nm if ' U ' in s)
        require(exports == ['br_movie_frame','br_movie_verify'] and
                set(imports) <= {'__stack_chk_fail','memcmp','memcpy','memset'},'Unexpected symbols')
        target = HERE/'movie.arm64.o'
        if target.exists():
            require(target.read_bytes()==obj,'Installed object differs')
        else:
            with target.open('xb') as f:
                f.write(obj)
    return dict(scope='Local only, synthetic worker scheduling. Original compressed PNG slices, no decoding or playback.',
                zip_sha256=ZIP_PIN, zip_bytes=len(raw), stored_pngs=len(rows), byte_identical_members=len(lines),
                numeric_order=[r[2] for r in rows], workers=4, concurrent_lookups=4*102*8,
                host_sanitizers=['address','undefined'],
                rejected=['null pointers','wrong archive sizes','index 102 and UINT_MAX','invalid PNG and IEND',
                          'mutated ZIP payload','mutated ZIP end','untrusted generator input'],
                object='movie.arm64.o',arch='AArch64',api=31,compiler=CROSS,
                object_sha256=sha256(obj).hexdigest(),imports=imports,exports=exports,
                sources_sha256={p:sha256((HERE/p).read_bytes()).hexdigest() for p in
                               ('generate.py','movie.c','movie.h','movie_sha.inc','movie_table.inc',
                                'test_movie.c','check_movie.py')})


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',type=Path)
    args = parser.parse_args()
    result = check()
    if args.output:
        if args.output.resolve().parent != HERE:
            parser.error('Choose a fresh output beside this script')
        with args.output.open('x') as f:
            json.dump(result,f,indent=2)
            f.write('\n')
    print(result['byte_identical_members'],result['concurrent_lookups'],result['object_sha256'])
