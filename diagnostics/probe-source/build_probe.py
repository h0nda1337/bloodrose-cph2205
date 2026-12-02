#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause
# Copyright (c) 2026, h0nda1337. All rights reserved.
# Adapted from h0nda1337's prepare_minimal_diagnostic.py; shared image/archive/AVB
# helpers are imported read-only from reference-uefi/scripts under BSD-2-Clause.
# Source: https://github.com/h0nda1337/oppo-reno5-lite-cph2205-edk2-uefi
#
# Redistribution and use in source and binary forms, with or without
# modification, are permitted provided that the following conditions are met:
# 1. Redistributions of source code must retain the above copyright notice,
#    this list of conditions and the following disclaimer.
# 2. Redistributions in binary form must reproduce the above copyright notice,
#    this list of conditions and the following disclaimer in the documentation
#    and/or other materials provided with the distribution.
# THIS SOFTWARE IS PROVIDED BY THE COPYRIGHT HOLDERS AND CONTRIBUTORS "AS IS"
# AND ANY EXPRESS OR IMPLIED WARRANTIES, INCLUDING, BUT NOT LIMITED TO, THE
# IMPLIED WARRANTIES OF MERCHANTABILITY AND FITNESS FOR A PARTICULAR PURPOSE
# ARE DISCLAIMED. IN NO EVENT SHALL THE COPYRIGHT HOLDER OR CONTRIBUTORS BE
# LIABLE FOR ANY DIRECT, INDIRECT, INCIDENTAL, SPECIAL, EXEMPLARY, OR
# CONSEQUENTIAL DAMAGES (INCLUDING, BUT NOT LIMITED TO, PROCUREMENT OF
# SUBSTITUTE GOODS OR SERVICES; LOSS OF USE, DATA, OR PROFITS; OR BUSINESS
# INTERRUPTION) HOWEVER CAUSED AND ON ANY THEORY OF LIABILITY, WHETHER IN
# CONTRACT, STRICT LIABILITY, OR TORT (INCLUDING NEGLIGENCE OR OTHERWISE)
# ARISING IN ANY WAY OUT OF THE USE OF THIS SOFTWARE, EVEN IF ADVISED OF THE
# POSSIBILITY OF SUCH DAMAGE.
"""Build an offline stock-kernel BloodRose recovery probe; never accesses a phone."""
import argparse
import gzip
import hashlib
import json
from pathlib import Path
import struct
import sys

PARTITION_SIZE = 64 * 1024**2
STOCK_SHA256 = 'ac989e3009148792101a764a82fca8ca6212ec0afdd84e13d3b85e87364903b1'
COMPONENTS = ('kernel', 'second', 'recovery_dtbo', 'dtb')


def require(condition, message):
    if not condition:
        raise ValueError(message)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def read_bounded(path, maximum):
    size = path.stat().st_size
    require(64 <= size <= maximum, f'Unexpected file size: {path}')
    with path.open('rb') as source:
        data = source.read(maximum + 1)
    require(len(data) == size, f'Input changed while reading: {path}')
    return data


def elf_info(data, label):
    require(len(data) >= 64 and data[:7] == b'\x7fELF\x02\x01\x01',
            f'{label} must be ELF64 little-endian version 1')
    typ, machine, version, entry, phoff = struct.unpack_from('<HHIQQ', data, 16)
    ehsize, phsize, phcount = struct.unpack_from('<HHH', data, 52)
    require(typ in (2, 3) and machine == 183 and version == 1 and ehsize == 64,
            f'{label} must be an executable AArch64 ELF')
    require(0 < phcount <= 128 and phsize == 56 and phoff >= 64 and
            phoff + phcount * phsize <= len(data), f'{label}: invalid program headers')
    executable_entry = False
    load_count = 0
    for index in range(phcount):
        kind, flags, offset, address, _, filesz, memsz, alignment = struct.unpack_from(
            '<IIQQQQQQ', data, phoff + index * phsize)
        require(kind != 3, f'{label} requires PT_INTERP; minimal ramdisk cannot supply it')
        require(offset + filesz <= len(data), f'{label}: segment outside file')
        if kind == 1:
            require(filesz <= memsz and (alignment in (0, 1) or
                    alignment & (alignment - 1) == 0), f'{label}: invalid PT_LOAD')
            require(alignment in (0, 1) or (offset - address) % alignment == 0,
                    f'{label}: PT_LOAD alignment mismatch')
            executable_entry |= bool(flags & 1 and address <= entry < address + memsz)
            load_count += 1
    require(load_count and executable_entry, f'{label}: entry is outside executable PT_LOAD')
    return {'elf_class': 64, 'byte_order': 'little', 'machine': 'AArch64',
            'type': typ, 'entry': entry, 'program_headers': phcount,
            'load_segments': load_count, 'pt_interp_present': False}


def protected_header(header):
    # Only the ramdisk size, component-ID digest, and recovery-DTBO position
    # are derived when repacking Android v2. Everything else must stay exact.
    result = bytearray(header)
    for start, end in ((16, 20), (576, 608), (1636, 1644)):
        result[start:end] = bytes(end - start)
    return bytes(result)


def build(args):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from bloodrose_identity import required_identity
    required_identity(allow_test=False)  # Legacy entrypoint also rejects fixtures before input reads.
    reference = args.reference_scripts.resolve()
    output = args.output.resolve()
    require(not output.exists(), 'Output directory must be fresh')
    require(not output.is_relative_to(reference.parent),
            'Output must be outside the reference repository')
    helpers = [reference / name for name in ('recovery_image.py', 'recovery_avb.py')]
    require(all(path.is_file() for path in helpers) and args.avbtool.is_file(),
            'Image helpers or avbtool are missing')
    # Importing must not create __pycache__ inside the reference checkout.
    sys.dont_write_bytecode = True
    sys.path.insert(0, str(reference))
    from recovery_image import AndroidV2, Entry, inflate_ramdisk, pack_newc, parse_newc
    from recovery_avb import add_footer, properties

    stock = read_bounded(args.stock_recovery, PARTITION_SIZE)
    require(len(stock) == PARTITION_SIZE and digest(stock) == STOCK_SHA256,
            'Original recovery size/SHA256 mismatch')
    original_props = properties(stock)
    require(len(original_props) == 5, 'Expected exactly the five reviewed stock AVB properties')
    init = read_bounded(args.init, 4 * 1024**2)
    linker = read_bounded(args.linker, 16 * 1024**2)
    init_info, linker_info = elf_info(init, 'init'), elf_info(linker, 'linker64')
    entries = []
    paths = ('dev', 'proc', 'sys', 'tmp', 'config', 'payload', 'init', 'payload/linker64')
    for index, name in enumerate(paths, 1):
        data = init if name == 'init' else linker if name == 'payload/linker64' else b''
        mode = 0o100755 if data else 0o040755
        fields = (index, mode, 0, 0, 1, 0, len(data), 0, 0, 0, 0, len(name) + 1, 0)
        entries.append(Entry(name, fields, data))
    archive = pack_newc(entries)
    require(len(archive) <= 21 * 1024**2 and parse_newc(archive) == entries,
            'Minimal newc bounds/round-trip failure')
    ramdisk = gzip.compress(archive, compresslevel=9, mtime=0)
    original = AndroidV2(stock)
    packed = original.replace_ramdisk(ramdisk)
    require(len(packed) < PARTITION_SIZE - 64 * 1024, 'Candidate leaves insufficient AVB space')
    changed = AndroidV2(packed)
    require(protected_header(original.header) == protected_header(changed.header),
            'Unexpected Android header/cmdline change')
    require(all(original.components[k] == changed.components[k] for k in COMPONENTS),
            'Unexpected non-ramdisk component change')

    output.mkdir(parents=True)
    image = output / 'recovery.img'
    image.write_bytes(packed)
    retained = add_footer(image, stock, args.avbtool, PARTITION_SIZE)
    candidate = image.read_bytes()
    final = AndroidV2(candidate)
    require(len(candidate) == PARTITION_SIZE, 'Final recovery must be exactly 64 MiB')
    require(retained == original_props == properties(candidate), 'AVB properties changed')
    require(protected_header(original.header) == protected_header(final.header),
            'Final header/cmdline change')
    require(all(original.components[k] == final.components[k] for k in COMPONENTS),
            'Final non-ramdisk component change')
    require(parse_newc(inflate_ramdisk(final.components['ramdisk'])) == entries,
            'Final embedded ramdisk round-trip failure')
    inputs = {'stock_recovery': (args.stock_recovery, stock),
              'init': (args.init, init), 'linker': (args.linker, linker)}
    report = {
        'schema_version': 1, 'project': 'BloodRose', 'purpose': 'isolated-donor-linker-probe',
        'inputs': {name: {'path': str(path.resolve()), 'size_bytes': len(data), 'sha256': digest(data)}
                   for name, (path, data) in inputs.items()},
        'tools': {str(path.resolve()): digest(path.read_bytes())
                  for path in [Path(__file__), args.avbtool, *helpers]},
        'elf': {'init': init_info, 'linker': linker_info},
        'candidate_size_bytes': len(candidate), 'candidate_sha256': digest(candidate),
        'ramdisk_paths': list(paths), 'ramdisk_archive_sha256': digest(archive),
        'oem_ramdisk_retained': False,
        'unchanged_components': {name: digest(final.components[name]) for name in COMPONENTS},
        'android_header_preserved_except_repacking_fields': True, 'cmdline_preserved': True,
        'stock_avb_properties_preserved': retained,
        'avb_algorithm': 'NONE', 'oem_signature_valid': False,
        'host_build_verified': True, 'phone_operations_performed': False,
        'physical_execution_verified': False, 'payload_execution_verified': False,
        'source_attribution': 'h0nda1337/oppo-reno5-lite-cph2205-edk2-uefi scripts, BSD-2-Clause',
    }
    (output / 'build.json').write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--init', type=Path, required=True)
    parser.add_argument('--linker', type=Path, required=True)
    parser.add_argument('--stock-recovery', type=Path, required=True)
    parser.add_argument('--avbtool', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--reference-scripts', type=Path,
                        default=Path(__file__).resolve().parents[1] / 'reference-uefi' / 'scripts')
    print(json.dumps(build(parser.parse_args()), indent=2))


if __name__ == '__main__':
    main()
