#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause
# Copyright (c) 2026, h0nda1337. All rights reserved.
# Derived from BloodRose probe-source/build_probe.py and h0nda1337's helpers:
# https://github.com/h0nda1337/oppo-reno5-lite-cph2205-edk2-uefi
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
"""Package the isolated BloodRose linker/toybox probe offline; no device access."""
import argparse
import gzip
import importlib.util
import json
from pathlib import Path, PurePosixPath
import re
import struct
import sys

ROOT = Path(__file__).resolve().parents[1]
BASE = ROOT / 'probe-source' / 'build_probe.py'
sys.dont_write_bytecode = True
_spec = importlib.util.spec_from_file_location('bloodrose_base_builder', BASE)
_base = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_base)
require, digest, read_bounded = _base.require, _base.digest, _base.read_bounded
protected_header = _base.protected_header
PARTITION_SIZE, STOCK_SHA256, COMPONENTS = _base.PARTITION_SIZE, _base.STOCK_SHA256, _base.COMPONENTS

ALLOWLIST = (
    'bin/linker64', 'bin/toybox', 'lib64/bootstrap/libc.so',
    'lib64/bootstrap/libdl.so', 'lib64/bootstrap/libm.so', 'lib64/libcrypto.so',
    'lib64/libz.so', 'lib64/liblog.so', 'lib64/libprocessgroup.so',
    'lib64/libselinux.so', 'lib64/libc++.so', 'lib64/libbase.so',
    'lib64/libcgrouprc.so', 'lib64/libpcre2.so', 'lib64/libpackagelistparser.so',
)
CONFIG_SHA256 = '9b62dba2cfb6a66d905a0b9464c327bc861c75d6c164abc6ff082093bfa44e04'


def read_json(path):
    return json.loads(read_bounded(path, 2 * 1024**2).decode('utf-8'))


def inspect_elf(data, label, executable=False, allowed_interpreter=None):
    require(data[:7] == b'\x7fELF\x02\x01\x01' and len(data) >= 64,
            f'{label}: expected ELF64 little-endian version 1')
    typ, machine, version, entry, phoff = struct.unpack_from('<HHIQQ', data, 16)
    ehsize, phsize, phcount = struct.unpack_from('<HHH', data, 52)
    require(typ in (2, 3) and machine == 183 and version == 1 and ehsize == 64,
            f'{label}: invalid AArch64 ELF header')
    require(0 < phcount <= 128 and phsize == 56 and phoff >= 64 and
            phoff + phsize * phcount <= len(data), f'{label}: program-header bounds')
    loads, dynamic, interpreter, executable_entry = [], None, None, False
    for n in range(phcount):
        kind, flags, offset, address, _, filesz, memsz, alignment = struct.unpack_from(
            '<IIQQQQQQ', data, phoff + n * phsize)
        require(offset + filesz <= len(data), f'{label}: segment outside file')
        if kind == 1:
            require(filesz <= memsz and (alignment in (0, 1) or
                    alignment & (alignment - 1) == 0), f'{label}: PT_LOAD size/alignment')
            require(alignment in (0, 1) or (offset - address) % alignment == 0,
                    f'{label}: incongruent PT_LOAD')
            loads.append((address, offset, filesz))
            executable_entry |= bool(flags & 1 and address <= entry < address + memsz)
        elif kind == 2:
            require(dynamic is None and filesz % 16 == 0, f'{label}: invalid PT_DYNAMIC')
            dynamic = (offset, filesz)
        elif kind == 3:
            raw = data[offset:offset + filesz]
            require(interpreter is None and 1 < len(raw) <= 256 and
                    raw[-1:] == b'\0' and b'\0' not in raw[:-1], f'{label}: invalid PT_INTERP')
            interpreter = raw[:-1].decode('ascii')
    require(loads and (not executable or executable_entry), f'{label}: invalid load/entry')
    require(interpreter == allowed_interpreter, f'{label}: unexpected PT_INTERP {interpreter!r}')
    needed, soname = [], None
    if dynamic is not None:
        offset, size = dynamic
        tags, ended = [], False
        for pos in range(offset, offset + size, 16):
            tag, value = struct.unpack_from('<qQ', data, pos)
            if tag == 0:
                ended = True
                break
            tags.append((tag, value))
        require(ended, f'{label}: DT_NULL missing')
        strings = [(t, v) for t, v in tags if t in (1, 14)]
        if strings:
            table = [v for t, v in tags if t == 5]
            length = [v for t, v in tags if t == 10]
            require(len(table) == len(length) == 1 and length[0] <= len(data),
                    f'{label}: invalid dynamic string table')
            matches = [o + table[0] - a for a, o, s in loads
                       if a <= table[0] and table[0] + length[0] <= a + s]
            require(len(matches) == 1, f'{label}: string table outside PT_LOAD')
            raw = data[matches[0]:matches[0] + length[0]]
            for tag, value in strings:
                require(value < len(raw), f'{label}: dynamic string offset')
                end = raw.find(b'\0', value)
                require(end >= 0, f'{label}: unterminated dynamic string')
                text = raw[value:end].decode('ascii')
                require(re.fullmatch(r'[A-Za-z0-9_.+-]+', text), f'{label}: unsafe dependency name')
                if tag == 1:
                    needed.append(text)
                else:
                    require(soname is None, f'{label}: duplicate SONAME')
                    soname = text
    return {'elf_class': 64, 'endianness': 'little', 'machine': 183, 'type': typ,
            'entry': entry, 'interpreter': interpreter, 'needed': needed, 'soname': soname,
            'program_headers': phcount, 'load_segments': len(loads)}


def load_payload(root, recipe_path, manifest_path):
    root = root.resolve()
    recipe, manifest = read_json(recipe_path), read_json(manifest_path)
    files = recipe['optional_uname_probe']['files']
    require(isinstance(files, list) and len(files) == len(ALLOWLIST) and
            set(files) == set(ALLOWLIST), 'Recipe must contain exactly the reviewed 15-file allowlist')
    manifest_files = manifest['files']
    by_payload = {}
    for source, item in manifest_files.items():
        path = item['payload_path']
        require(path not in by_payload, 'Duplicate manifest payload path')
        by_payload[path] = (source, item)
    result = {}
    for path in ALLOWLIST:
        require(path in by_payload, f'Manifest missing {path}')
        source, item = by_payload[path]
        actual = (root / path).resolve()
        require(actual.is_relative_to(root), 'Payload source escapes payload directory')
        require(isinstance(item['size'], int) and 64 <= item['size'] <= 16 * 1024**2 and
                re.fullmatch('[0-9a-f]{64}', item['sha256']), f'Invalid manifest size/hash: {path}')
        data = read_bounded(actual, 16 * 1024**2)
        require(len(data) == item['size'] and digest(data) == item['sha256'],
                f'Payload size/SHA256 mismatch: {path}')
        elf = inspect_elf(data, path, executable=path.startswith('bin/'),
                          allowed_interpreter='/system/bin/linker64' if path == 'bin/toybox' else None)
        require(all(elf[k] == item[k] for k in ('elf_class', 'endianness', 'machine',
                    'type', 'entry', 'interpreter', 'needed', 'soname')), f'ELF/manifest mismatch: {path}')
        destination = 'payload/' + (path[4:] if path.startswith('bin/') else path)
        result[path] = {'source': source, 'path': actual, 'destination': destination,
                        'data': data, 'elf': elf}
    require(sum(len(f['data']) for f in result.values()) <= 28 * 1024**2,
            'Payload exceeds total bound')
    providers = {}
    for path, f in result.items():
        name = f['elf']['soname']
        if name:
            require(name not in providers, 'Duplicate dependency provider')
            providers[name] = path
    require(providers.get('ld-android.so') == 'bin/linker64', 'Loaded linker SONAME mismatch')
    used, pending = set(), ['bin/linker64', 'bin/toybox']
    while pending:
        path = pending.pop()
        if path in used:
            continue
        used.add(path)
        for name in result[path]['elf']['needed']:
            require(name in providers, f'Missing dependency {name} required by {path}')
            pending.append(providers[name])
    require(used == set(ALLOWLIST), 'Payload contains unreachable files outside dependency closure')
    return result


def build(args):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from bloodrose_identity import required_identity
    required_identity(allow_test=False)  # Legacy entrypoint also rejects fixtures before input reads.
    output, reference = args.output.resolve(), args.reference_scripts.resolve()
    require(not output.exists() and not output.is_relative_to(reference.parent),
            'Choose a fresh output directory outside the reference checkout')
    helpers = [reference / name for name in ('recovery_image.py', 'recovery_avb.py')]
    require(all(p.is_file() for p in helpers) and args.avbtool.is_file(), 'Missing image/AVB helpers')
    sys.path.insert(0, str(reference))
    from recovery_image import AndroidV2, Entry, inflate_ramdisk, pack_newc, parse_newc
    from recovery_avb import add_footer, properties

    stock = read_bounded(args.stock_recovery, PARTITION_SIZE)
    require(len(stock) == PARTITION_SIZE and digest(stock) == STOCK_SHA256, 'Stock recovery mismatch')
    original_props = properties(stock)
    require(len(original_props) == 5, 'Expected five reviewed original AVB properties')
    init = read_bounded(args.init, 4 * 1024**2)
    init_elf = inspect_elf(init, 'init', executable=True)
    require(not init_elf['needed'], 'Init must be static, with no DT_NEEDED')
    payload = load_payload(args.payload_dir, args.recipe, args.elf_manifest)
    config = read_bounded(args.linker_config, 16 * 1024)
    require(digest(config) == CONFIG_SHA256, 'Linker config differs from reviewed minimal config')
    files = {'init': (init, 0o100755), 'linkerconfig/ld.config.txt': (config, 0o100644)}
    for item in payload.values():
        files[item['destination']] = (item['data'],
             0o100755 if item['destination'] in ('payload/linker64', 'payload/toybox') else 0o100644)
    directories = {'dev', 'proc', 'sys', 'tmp', 'config', 'payload', 'linkerconfig'}
    for name in files:
        directories.update(str(p) for p in PurePosixPath(name).parents if str(p) != '.')
    entries = []
    for name in sorted(directories, key=lambda n: (n.count('/'), n)) + sorted(files):
        data, mode = files[name] if name in files else (b'', 0o040755)
        fields = (len(entries) + 1, mode, 0, 0, 1, 0, len(data), 0, 0, 0, 0, len(name) + 1, 0)
        entries.append(Entry(name, fields, data))
    archive = pack_newc(entries)
    require(len(archive) <= 33 * 1024**2 and parse_newc(archive) == entries, 'newc bounds/round trip')
    original = AndroidV2(stock)
    packed = original.replace_ramdisk(gzip.compress(archive, compresslevel=9, mtime=0))
    changed = AndroidV2(packed)
    require(len(packed) < PARTITION_SIZE - 64 * 1024 and
            protected_header(original.header) == protected_header(changed.header) and
            all(original.components[k] == changed.components[k] for k in COMPONENTS),
            'Repacking size/header/non-ramdisk verification failed')
    output.mkdir(parents=True)
    image = output / 'recovery.img'
    image.write_bytes(packed)
    retained = add_footer(image, stock, args.avbtool, PARTITION_SIZE)
    candidate = image.read_bytes()
    final = AndroidV2(candidate)
    require(len(candidate) == PARTITION_SIZE and retained == original_props == properties(candidate),
            'Final size/AVB property mismatch')
    require(protected_header(original.header) == protected_header(final.header) and
            all(original.components[k] == final.components[k] for k in COMPONENTS) and
            parse_newc(inflate_ramdisk(final.components['ramdisk'])) == entries,
            'Final header/components/ramdisk round-trip verification failed')
    inputs = {'stock_recovery': args.stock_recovery, 'init': args.init,
              'recipe': args.recipe, 'elf_manifest': args.elf_manifest, 'linker_config': args.linker_config}
    report = {
        'schema_version': 2, 'project': 'BloodRose', 'purpose': 'isolated-donor-linker-toybox-uname-probe',
        'inputs': {name: {'path': str(p.resolve()), 'size_bytes': p.stat().st_size,
                          'sha256': digest(p.read_bytes())} for name, p in inputs.items()},
        'tools': {str(p.resolve()): digest(p.read_bytes()) for p in [Path(__file__), BASE, args.avbtool, *helpers]},
        'init_elf': init_elf,
        'payload': {path: {'donor_source': f['source'], 'host_path': str(f['path']),
                           'ramdisk_path': f['destination'], 'size_bytes': len(f['data']),
                           'sha256': digest(f['data']), 'elf': f['elf']} for path, f in payload.items()},
        'linker_config_ramdisk_path': 'linkerconfig/ld.config.txt',
        'dependency_closure_verified': True, 'donor_runtime_execution_method': 'explicit linker64 execve',
        'ramdisk_paths': [e.name for e in entries], 'ramdisk_archive_sha256': digest(archive),
        'candidate_size_bytes': len(candidate), 'candidate_sha256': digest(candidate),
        'oem_ramdisk_retained': False, 'cmdline_preserved': True,
        'android_header_preserved_except_repacking_fields': True,
        'unchanged_components': {k: digest(final.components[k]) for k in COMPONENTS},
        'stock_avb_properties_preserved': retained, 'avb_algorithm': 'NONE', 'oem_signature_valid': False,
        'host_build_verified': True, 'phone_operations_performed': False,
        'physical_execution_verified': False, 'payload_execution_verified': False,
        'source_attribution': 'h0nda1337/oppo-reno5-lite-cph2205-edk2-uefi scripts, BSD-2-Clause',
    }
    (output / 'build.json').write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--init', type=Path, required=True)
    parser.add_argument('--stock-recovery', type=Path, required=True)
    parser.add_argument('--avbtool', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--payload-dir', type=Path, default=ROOT / 'probe-payload')
    parser.add_argument('--recipe', type=Path, default=ROOT / 'probe-payload' / 'probe-recipe.json')
    parser.add_argument('--elf-manifest', type=Path, default=ROOT / 'probe-payload' / 'elf-manifest.json')
    parser.add_argument('--linker-config', type=Path,
                        default=Path(__file__).resolve().parent / 'payload-config' / 'ld.config.txt')
    parser.add_argument('--reference-scripts', type=Path, default=ROOT / 'reference-uefi' / 'scripts')
    print(json.dumps(build(parser.parse_args()), indent=2))


if __name__ == '__main__':
    main()
