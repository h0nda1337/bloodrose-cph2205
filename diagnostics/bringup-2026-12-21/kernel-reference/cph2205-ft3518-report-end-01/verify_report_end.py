#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause
"""Verify control flow of the FT3518 report reader in the local pinned Image."""
from hashlib import sha256
import importlib.util
from pathlib import Path
import re
import struct
import subprocess
import sys

REF = Path(__file__).resolve().parent.parent
HELPER = REF / 'sd-static-01' / 'inspect_stock_msdc.py'
IMAGE = REF / 'rng-port-candidate' / 'stock-Image.bin'
HELPER_SHA = '81b3a513ae6722bd3969cf0a63c6d0895283ac9c716dad7cbf2dbfea9a956368'
IMAGE_SHA = '64d8a3e08f9d4293cfa17c25aca6990965c58f3042404d18fcd80dd4f2f47e31'


def require(ok, context):
    if not ok:
        raise ValueError(context)


def read_anchors():
    require(sha256(HELPER.read_bytes()).hexdigest() == HELPER_SHA, 'Unexpected kallsyms helper')
    spec = importlib.util.spec_from_file_location('inspect_stock_msdc', HELPER)
    helper = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(helper)
    data = IMAGE.read_bytes()
    require(sha256(data).hexdigest() == IMAGE_SHA, 'Unexpected stock Image')
    names, addresses, base, review = helper.find_symbols(data)
    require(review['count'] == 141192 and review['all_markers_equal'], 'Invalid symbol table')
    anchors = {name[1:]: addr - base for name, addr in zip(names, addresses) if name[0] in 'Tt'}
    return data, anchors, base


def instructions(start, stop):
    # Read the original in place. Keep transient disassembly in memory.
    cmd = ['aarch64-linux-gnu-objdump', '-D', '-b', 'binary', '-m', 'aarch64',
           '--start-address=' + hex(start), '--stop-address=' + hex(stop), str(IMAGE)]
    text = subprocess.check_output(cmd, text=True, timeout=30)
    pattern = r'^\s*([0-9a-f]+):\s+[0-9a-f]{8}\s+([^\n]+)'
    return {int(a, 16): ' '.join(line.split('//', 1)[0].split())
            for a, line in re.findall(pattern, text, re.M)}


def main():
    data, syms, base = read_anchors()
    code = instructions(0xd18108, 0xd21274)
    code.update(instructions(0xd3f564, 0xd42200))
    checked = 0

    def at(offset, expected):
        nonlocal checked
        require(code.get(offset) == expected, 'Unexpected control flow at ' + hex(offset))
        checked += 1

    def call(site, name):
        at(site, 'bl ' + hex(syms[name]))

    # Callback table selected by fts_tp_probe. Optional recovery hooks are absent.
    at(0xd3f6a4, 'adrp x8, 0x2366000')
    at(0xd3f6a8, 'add x8, x8, #0xe18')
    at(0xd3f6ac, 'str x8, [x21, #3312]')
    callbacks = {0x00: 'fts_get_chip_info', 0x08: 'fts_mode_switch', 0x10: 'fts_get_touch_points',
                 0x70: 'fts_u32_trigger_reason', 0xa8: None, 0xb8: None}
    for offset, name in callbacks.items():
        pointer, = struct.unpack_from('<Q', data, 0x2366e18 + offset)
        require(pointer == (base + syms[name] if name else 0), 'Unexpected FT3518 callback')

    # Trigger dispatch, including the first 15-byte register window.
    at(0xd1aab4, 'orr x3, x8, #0x2000')
    call(0xd1aac4, 'request_threaded_irq')
    call(0xd1ad6c, 'tp_work_func')
    at(0xd20104, 'ldp x9, x8, [x8, #104]')
    at(0xd2014c, 'blr x8')
    at(0xd41f30, 'str x8, [x20, #3]!')
    at(0xd41f78, 'mov w1, #0x1')
    at(0xd41f7c, 'mov w2, #0xf')
    at(0xd41f80, 'mov x3, x20')
    call(0xd41f84, 'touch_i2c_read_block')
    at(0xd41f88, 'tbnz w0, #31, 0xd4208c')
    at(0xd41f90, 'cmp w8, #0xff')
    at(0xd41f94, 'b.eq 0xd41fd8')
    at(0xd41fd8, 'ldrb w9, [x19, #4]')
    at(0xd41fdc, 'cmp w9, #0xff')
    at(0xd41fe0, 'b.eq 0xd4205c')
    at(0xd41fe4, 'cbnz w9, 0xd41f98')
    at(0xd41fe8, 'ldrb w9, [x19, #5]')
    at(0xd41fec, 'cmp w9, #0xff')
    at(0xd41ff0, 'b.ne 0xd41f98')
    at(0xd42004, 'mov w20, wzr')
    at(0xd42138, 'mov w20, wzr')

    # The reset-marker branch consumes the final byte, returns bit 6, and
    # reaches the common mode-reapply and release paths, not the GPIO reset.
    at(0xd4205c, 'cbnz w21, 0xd41f98')
    at(0xd42060, 'ldrb w9, [x19, #5]')
    at(0xd42064, 'cmp w9, #0xff')
    at(0xd42068, 'b.ne 0xd41f98')
    at(0xd4207c, 'mov w1, #0x3e')
    call(0xd42080, 'touch_i2c_read_byte')
    at(0xd42084, 'mov w20, #0x40')
    at(0xd42088, 'b 0xd41fc0')
    at(0xd41fc0, 'mov w0, w20')
    at(0xd20194, 'tbnz w20, #6, 0xd21210')
    at(0xd21228, 'ldr x8, [x8, #184]')
    at(0xd21248, 'ldr x8, [x8, #168]')
    call(0xd2125c, 'operate_mode_switch')
    call(0xd21264, 'tp_btnkey_release')
    call(0xd2126c, 'tp_touch_release')

    # The marker at object offset 17 is report[14], since the buffer begins at 3.
    at(0xd411d4, 'ldrb w8, [x0, #17]')
    at(0xd411e4, 'cmp w8, #0xff')
    at(0xd411ec, 'b.eq 0xd41410')
    at(0xd411f4, 'mov w1, #0x10')
    at(0xd411f8, 'mov w2, #0x2f')
    call(0xd411fc, 'touch_i2c_read_block')
    at(0xd41204, 'tbnz w0, #31, 0xd41420')
    at(0xd41410, 'mov w1, #0x3e')
    call(0xd41414, 'touch_i2c_read_byte')
    at(0xd4141c, 'tbz w0, #31, 0xd41208')
    at(0xd4142c, 'b 0xd41470')
    at(0xd18904, 'mov w2, #0x1')
    call(0xd18908, 'touch_i2c_read_block')

    # MODE_NORMAL is the first case. Its success path has no register writes.
    at(0xd1d140, 'mov w1, wzr')
    at(0xd1d144, 'blr x8')
    at(0xd40c34, 'adrp x9, 0x14ab000')
    at(0xd40c3c, 'add x9, x9, #0xfea')
    at(0xd40c40, 'adr x10, 0xd40c5c')
    case0, = struct.unpack_from('<H', data, 0x14abfea)
    require(0xd40c5c + 4 * case0 == 0xd40c84, 'Unexpected normal mode target')
    call(0xd40c8c, 'printk')
    at(0xd40c90, 'b 0xd40c5c')
    at(0xd40c60, 'str w19, [x20, #84]')
    at(0xd40c80, 'ret')
    require(sha256(IMAGE.read_bytes()).hexdigest() == IMAGE_SHA, 'Image changed during review')
    print(f'OK: {checked} instruction checks, {len(callbacks)} callbacks, mode 0 and stock SHA-256.')
    print('Static evidence only. Pre-interrupt behavior and the effect of reading 0x3e remain unverified.')


if __name__ == '__main__':
    sys.dont_write_bytecode = True
    main()
