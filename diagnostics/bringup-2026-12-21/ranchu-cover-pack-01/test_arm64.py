"""Run just the verified row-packing loop under local AArch64 user translation."""
import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

from inspect_pack import check
from render_pack import HERE, ROOT, HEADER, NEW, digest, new, read, require, verify

TOOL = Path('/opt/bloodrose/tools/arm-user-validation-01/root/usr/bin/qemu-aarch64')
TOOL_PIN = 'ea6fe6e5b3acfa6569d90f45cf790520dafdedb02e70fcd273aec6b4cdce04c0'
CODE = ['928001e9','4cdf0100','91004129','f10b013f','4c9f4140','54ffff83']


def test(artifacts, out):
    verify()
    read(TOOL, TOOL_PIN)
    inspected = check(artifacts)
    instructions = inspected['packed_rgb_loop']['instructions']
    require([x['opcode'] for x in instructions] == CODE,'Unexpected loop opcodes')
    raw = (artifacts/'review-source'/HEADER).read_bytes()
    require(raw.count(NEW)==1,'Missing original ARM intrinsics')
    first = raw.index(NEW)
    body = raw[first:first+len(NEW)]
    sys.path.insert(0,str(ROOT/'simpledrm-vm-panel-01'))
    from verify_animation import PngReader,movie_archive,ZIP_SHA256
    with TemporaryDirectory(prefix='br-arm-row-') as tmp:
        stage = Path(tmp)
        (stage/'row.cpp').write_bytes(b'''#include <arm_neon.h>
struct Rgb { uint8_t* target; uint8_t* data() { return target; } };
extern "C" void pack_source(const uint8_t *row, uint8_t *out) {
    Rgb rgb{out};
''' + body + b'\n}\n')
        # The six fixed instructions use x8/x10 as source and destination
        # cursors. The only branch is relative, back to LD4 in the same loop.
        (stage/'linked.S').write_text('''.text
.p2align 2
.globl pack_linked
.type pack_linked,%function
pack_linked:
    mov x8,x0
    mov x10,x1
''' + ''.join('    .inst 0x'+word+'\n' for word in CODE) + '''    ret
.size pack_linked,.-pack_linked
.section .note.GNU-stack,"",%progbits
''')
        subprocess.run(['clang++-19','--target=aarch64-linux-gnu','-std=c++17','-O2','-Werror','-Wall','-Wextra',
                        '-fno-exceptions','-fno-rtti','-ffreestanding','-c','row.cpp','-o','row.o'],check=True,cwd=stage)
        subprocess.run(['aarch64-linux-gnu-gcc','-static','-std=c11','-O2','-fno-tree-vectorize','-Wall','-Werror',
                        '-Wextra', HERE/'test_arm64.c','row.o','linked.S','-o','test'],check=True,cwd=stage)
        binary = stage/'test'
        for name in ('pack_source','pack_linked'):
            code = subprocess.check_output(['aarch64-linux-gnu-objdump','--disassemble='+name,binary],text=True)
            require('ld4' in code and 'st3' in code and (name!='pack_linked' or all(op in code for op in CODE)),
                    'Missing ARM instructions in '+name)
        qver = subprocess.check_output([TOOL,'--version'],text=True).splitlines()[0]
        stream_digest = sha256()
        reader = PngReader()
        with movie_archive() as movie:
            names = sorted(n for n in movie.namelist() if n.endswith('.png'))
            require(len(names)==102 and ZIP_SHA256 == 'c2a20030b785594d00f418c8f997029b4989c622a6372bae367209644c63d085',
                    'Different source movie')
            with subprocess.Popen([TOOL,binary],cwd=stage,stdin=subprocess.PIPE,stdout=subprocess.PIPE) as trial:
                try:
                    for name in names:
                        rgba = reader.read(movie.read(name))
                        require(len(rgba)==720*1612*4 and rgba[3::4].count(255)==720*1612, 'Nonopaque frame')
                        stream_digest.update(rgba)
                        require(trial.stdin.write(rgba)==len(rgba),'Short input')
                    trial.stdin.close()
                    require(trial.wait(timeout=45)==0, 'Unexpected ARM comparison error')
                    message = trial.stdout.read().decode().strip()
                    require(message=='ok 2 loops 512 synthetic rows 2 guard cases 164424 movie rows',
                            'Incomplete comparison')
                except BaseException:
                    trial.kill()
                    raise
        result = dict(scope='Linux AArch64 process under qemu-aarch64 user translation. Isolated loop only.',
                      qemu_user_sha256=TOOL_PIN,qemu_user_version=qver,
                      linked_composer_sha256=inspected['compositor_sha256'],
                      header_sha256=digest(artifacts/'review-source'/HEADER),
                      source_loop_sha256=sha256(body).hexdigest(),linked_loop=instructions,
                      cases=['exact C++ loop body from the generated Android header',
                             'six exact instructions from the linked Android loop'],
                      harness_sha256=digest(HERE/'test_arm64.c'),isolated_test_elf_sha256=digest(binary),
                      zip_sha256=ZIP_SHA256,input_rgba_sha256=stream_digest.hexdigest(),
                      movie_frames=102,rows_per_frame=1612,rgb_positions_per_implementation=102*1612*720*3,
                      input_output_alignment_pairs=256,synthetic_alpha_patterns=2,
                      source_canaries=True,destination_canaries=True,guarded_both_ends=True,
                      readonly_source_guard_pages=True,passed=True,stdout=message,
                      full_compositor_executed=False,device_used=False,system_vm_used=False,timing_measured=False)
        with out.open('x') as target:
            json.dump(result,target,indent=2)
            target.write('\n')
        print(message,digest(out))


if __name__ == '__main__':
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument('--input',type=Path,required=True)
    cli.add_argument('--output',type=Path,required=True)
    opts=cli.parse_args()
    test(opts.input.absolute(),new(opts.output.absolute()))
