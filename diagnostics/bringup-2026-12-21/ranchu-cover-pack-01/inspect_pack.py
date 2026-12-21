"""Check the linked Android loop, preserving the original shader-free HWC ABI."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys

from render_pack import BASE, BASE_PIN, HEADER, HERE, E, digest, new, read, require, verify
from build_pack import BUILDER, PIXEL_PIN


def decode(elf):
    symbols = subprocess.check_output(['aarch64-linux-gnu-nm','-S',elf], text=True)
    found, = [line.split() for line in symbols.splitlines() if 'TrySystemMovieSha256IZNS0_6direct10DirectTint' in line]
    start, length = int(found[0],16), int(found[1],16)
    dis = subprocess.check_output(['aarch64-linux-gnu-objdump','-d','--start-address='+hex(start),
                                   '--stop-address='+hex(start+length), elf], text=True)
    pattern = r'^\s*([0-9a-f]+):\s+([0-9a-f]{8})\s+(.*)$'
    inst = [(int(a,16), op, ' '.join(code.split('<')[0].split('//')[0].split()))
            for a, op, code in re.findall(pattern,dis,re.M)]
    require(len(inst)*4 == length and all(a == start+4*i for i,(a,_,_) in enumerate(inst)),
            'Non-contiguous digest code')
    return inst


def prove_loop(inst):
    # Match in the actual DirectTint streaming SHA function. A different ld4
    # exists in the fallback SHA code and would not prove the change.
    i, = [n for n,(_,_,s) in enumerate(inst) if s.startswith('ld4 ')]
    before, loop = inst[i-1], inst[i:i+5]
    expect = ['ld4 {v0.16b-v3.16b}, [x8], #64','add x9, x9, #0x10','cmp x9, #0x2c0',
              'st3 {v0.16b-v2.16b}, [x10], #48','b.cc '+format(loop[0][0],'x')]
    require([s for _,_,s in loop] == expect and before[2] == 'mov x9, #0xfffffffffffffff0',
            'Unexpected vector packing loop')
    body = [s for _,_,s in inst]
    require('mov w2, #0x870' in body[i+5:i+11] and 'cmp w24, #0x64c' in body[i+11:i+24],
            'Digest input length or height changed')
    # Model byte indexes from the verified contiguous register groups and two
    # post-increments, checking the exact per-row byte permutation for all lanes.
    source, packed, counter = 0, [], -16
    while True:
        regs = [list(range(source+channel,source+64,4)) for channel in range(4)]
        source += 64
        counter += 16
        packed.extend(x for pixel in zip(*regs[:3],strict=True) for x in pixel)
        if counter >= 0x2c0:
            break
    require(source == 720*4 and packed == [k for k in range(source) if k%4 != 3],
            'Mismatch with original RGB byte order')
    return dict(instructions=[{'address':hex(a),'opcode':op,'assembly':s} for a,op,s in inst[i-1:i+5]],
                groups_per_row=source//64, rows=1612, input_bytes_per_row=source,
                digest_bytes_per_row=len(packed), packed_positions_checked=len(packed),
                digest_bytes_per_frame=len(packed)*1612)


def check(folder):
    verify()
    read(E/'build_e.py',BUILDER)
    sys.path.insert(0,str(E))
    import build_e
    require(folder.parent == HERE and folder.resolve() == folder, 'Expected local output')
    baseline = json.loads(read(BASE/'build.json',BASE_PIN))
    actual = json.loads((folder/'build.json').read_bytes())
    newelf = folder/baseline['binary']
    oldelf = BASE/baseline['binary']
    require(actual['binary'] == baseline['binary'] and digest(newelf) == actual['candidate_sha256'] and
            actual['comparison_sha256'] == PIXEL_PIN and
            actual['source_sha256'] == baseline['source_sha256'] | {HEADER:digest(HERE/HEADER)} and
            build_e.imports(newelf) == build_e.imports(oldelf) and
            build_e.needed(newelf) == build_e.needed(oldelf) and actual['translation_units'] == 28,
            'Unexpected build or ABI')
    for name,pin in actual['source_sha256'].items():
        read(folder/'review-source'/name,pin)
    previous = decode(oldelf)
    require(not any(op.startswith(('ld4 ','st3 ')) for _,_,op in previous) and
            all(any(op.startswith(key+' ') for _,_,op in previous)
                for key in ('ldrb','ldrh','strb','strh')), 'Unexpected E scalar digest packing')
    result = prove_loop(decode(newelf))
    return dict(scope='Static inspection of the linked Android ARM64 executable, not a runtime test.',
                comparison_elf_sha256=digest(oldelf), compositor_sha256=digest(newelf),
                builder_receipt_sha256=digest(folder/'build.json'), host_pixels_sha256=PIXEL_PIN,
                changed_source=HEADER, source_sha256=actual['source_sha256'],
                old_rgb_loop_scalar=True, packed_rgb_loop=result, unchanged_needed=True,
                unchanged_dynamic_imports=len(build_e.imports(newelf)), user_qemu=shutil.which('qemu-aarch64'),
                arm_executed=False, vm_used=False, phone_used=False)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--input',type=Path,required=True)
    parser.add_argument('--output',type=Path,required=True)
    args = parser.parse_args()
    report = check(args.input.absolute())
    with new(args.output.absolute()).open('x') as stream:
        json.dump(report,stream,indent=2)
        stream.write('\n')
    print(json.dumps(report,indent=2))
