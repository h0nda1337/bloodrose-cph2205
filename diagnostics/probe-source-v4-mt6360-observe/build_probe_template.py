#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause
# Copyright (c) 2026, h0nda1337. All rights reserved.
# Derived from the BloodRose v1/v2 builders and h0nda1337's recovery helpers:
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
"""Package the DT04 native cached MT6360 observation with verified kernel #8."""
import argparse
from datetime import datetime, timezone
import gzip
import hashlib
import importlib.util
import io
import json
from pathlib import Path, PurePosixPath
import re
import struct
import sys
import zlib

import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from bloodrose_identity import required_identity

ROOT = Path(__file__).resolve().parents[1]
V2_SOURCE = ROOT / 'probe-source-v2' / 'build_probe.py'
sys.dont_write_bytecode = True
_spec = importlib.util.spec_from_file_location('bloodrose_v2_helpers', V2_SOURCE)
_v2 = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_v2)
require, digest, read_bounded = _v2.require, _v2.digest, _v2.read_bounded
inspect_elf, load_payload, protected_header = _v2.inspect_elf, _v2.load_payload, _v2.protected_header
PARTITION_SIZE, STOCK_SHA256, COMPONENTS = _v2.PARTITION_SIZE, _v2.STOCK_SHA256, _v2.COMPONENTS
TEMPLATE_SHA256 = '0a10f65dd1b3d12c834a05077267b1589f689b5b4bf71c4114e9eb0434f4bd1b'
TARGET_MODEL, TARGET_SERIAL = 'CPH2205', required_identity(allow_test=True)["serial"]
MIN_BATTERY, MAX_PREFLIGHT_AGE = 20, 120
PREFLIGHT_KEYS = ('model', 'serial', 'normal_boot_completed', 'battery_percent', 'observed_utc')
ACK_COMMIT = 'ebbf6177d5ae521e9902af2816ef56ff366bccfa'
ARCHIVED_KERNEL_SHA256 = '3b153c0a81bd4137b678d405b01d0de2c665465371f60bea66bf58ad44da9627'
UNCHANGED_COMPONENTS = tuple(name for name in COMPONENTS if name not in ('kernel', 'dtb', 'recovery_dtbo'))
DT_VERIFICATION_SHA256 = '6d5638433eef5612852161e527d80d2bb9df685c3bf0ebef81baf5921ce717f0'
DT_REVIEW_SHA256 = '7385f24e1a7e0e66a3b89b9a67b7180428672fc682e9dcd608f09bf69d7e914c'
HOLD_KERNEL_IMAGE_SHA256 = None  # Pin only after actual export/helper review
HOLD_KERNEL_CONFIG_SHA256 = None  # Pin only after actual export/helper review
HOLD_KERNEL_REPORT_SHA256 = None  # Pin only after actual export/helper review
HOLD_KERNEL_TREE = 'f4b2e0e4e29b0c72a58e8dc1910190c12a354ca9'
SECURITY_KERNEL_STATE_SHA256 = None  # Pin only after actual export/helper review
SECURITY_KERNEL_BUILDER_SHA256 = 'f6f78e2e58753595b90665ecb645b75cda1c4c6ff156b071bcee06666182d8f3'
OBSERVE_KERNEL_SPEC_SHA256 = None  # Pin only after actual reviewed export
HOLD_MARKER = 'BLOODROSE_REG_HOLD_V1'
HOLD_PROPERTY = 'bloodrose,hold-unclaimed-mt6359-regulators'
OBS_SOURCE_SHA256 = '830b0e8c8296c80fe13db35fe858cc4738cec10e15b77601cee536889000e997'
OBS_BINARY_SHA256 = 'fe6c9178b463eaacb81cf03f3fda916246b9615521a1dcd4c09bde5ada88c0c8'
OBS_MANIFEST_SHA256 = '7b74d090502c138344aed6d34778b82ce67e07c846f335e9bb09eb2ad6cbf5c3'
OBS_REVIEW_SHA256 = '6f1c64bca88a43f1702b7439783eb9a38d898067a3a8eda9444a80e9a81eb682'


def config_values(text):
    values = {}
    for line in text.splitlines():
        if line.startswith('CONFIG_') and '=' in line:
            key, value = line.split('=', 1)
            values[key] = value
        else:
            match = re.fullmatch(r'# (CONFIG_\w+) is not set', line)
            if match:
                values[match[1]] = 'n'
    return values


def complete_linux_banner(image):
    # version.c also carries a weak placeholder without the final build number.
    # Accept only one distinct, bounded, completed linux_banner including its LF.
    banners = {match[0][:-1] for match in re.finditer(rb'Linux version [^\x00\n]{1,2048}\n\x00', image)}
    completed = [banner for banner in banners if re.search(rb'\) #[0-9]+ [^\n]*\n$', banner)]
    require(len(completed) == 1, 'Missing or ambiguous completed Linux build banner')
    return completed[0].decode('ascii')


def load_verified_kernel(image_path, verification_path):
    pins = (HOLD_KERNEL_IMAGE_SHA256, HOLD_KERNEL_CONFIG_SHA256, HOLD_KERNEL_REPORT_SHA256,
            SECURITY_KERNEL_STATE_SHA256, OBSERVE_KERNEL_SPEC_SHA256)
    require(all(isinstance(x, str) and re.fullmatch(r'[0-9a-f]{64}', x) for x in pins),
            'Kernel8 actual export hashes are not pinned; packaging is disabled')
    image = read_bounded(image_path, 512 * 1024**2)
    image_hash = digest(image)
    require(image[56:60] == b'ARM\x64' and image_hash == HOLD_KERNEL_IMAGE_SHA256,
            'This profile accepts only the actually verified native-observation kernel8 Image')
    verification_raw = read_bounded(verification_path, 2 * 1024**2)
    state_raw = read_bounded(Path(verification_path).with_name('builder-state.json'), 2 * 1024**2)
    spec_raw = read_bounded(Path(verification_path).with_name('build-spec.json'), 2 * 1024**2)
    require(digest(verification_raw) == HOLD_KERNEL_REPORT_SHA256 and
            digest(state_raw) == SECURITY_KERNEL_STATE_SHA256 and digest(spec_raw) == OBSERVE_KERNEL_SPEC_SHA256,
            'Kernel8 exported report/state/spec differs from the reviewed actual hashes')
    verified = json.loads(verification_raw, object_pairs_hook=no_duplicate_keys)
    state = json.loads(state_raw, object_pairs_hook=no_duplicate_keys)
    spec = json.loads(spec_raw, object_pairs_hook=no_duplicate_keys)
    require(state.get('verify_complete') is True and state.get('build_complete') is True and
            state.get('build_version') == verified.get('build_version') == 8 and
            state.get('script_sha256') == verified.get('script_sha256') == SECURITY_KERNEL_BUILDER_SHA256 and
            state.get('prepared_tree') == verified.get('prepared_tree') == spec.get('candidate_tree') == HOLD_KERNEL_TREE and
            state.get('spec_sha256') == verified.get('spec_sha256') == digest(spec_raw) and
            state.get('image_sha256') == verified.get('image_sha256') == image_hash and
            state.get('final_config_sha256') == verified.get('final_config_sha256') == HOLD_KERNEL_CONFIG_SHA256,
            'Kernel8 must match its actually configured, built and verified state/spec')
    require(verified.get('source_commit') == ACK_COMMIT and verified.get('kernel_rebuilt') is True and
            verified.get('parent_tree') == '539848a1ae5e62d8985a97c407d0580f95167386' and
            verified.get('parent_artifacts_verified') is True,
            'Kernel8 requires the verified kernel7 parent and exact observation source lineage')
    banner = complete_linux_banner(image)
    require(banner == verified.get('linux_banner') and ') #8 ' in banner and
            all(marker in image for marker in (HOLD_MARKER.encode(), b'BLOODROSE_WDT_RO_V1', b'BLOODROSE_MT6360_OBSERVE_V1')),
            'Kernel8 full banner or diagnostic markers missing')
    artifacts = verified.get('artifacts')
    require(isinstance(artifacts, list), 'Missing kernel8 verified artifacts')
    matching = [a for a in artifacts if isinstance(a, dict) and
                str(a.get('path', '')).replace('\\', '/').endswith('/arch/arm64/boot/Image')]
    require(len(matching) == 1 and matching[0].get('sha256') == image_hash and
            matching[0].get('bytes') == len(image), 'Image is not the verified artifact')
    configs = [a for a in artifacts if isinstance(a, dict) and
               str(a.get('path', '')).replace('\\', '/').endswith('/.config')]
    require(len(configs) == 1 and configs[0].get('sha256') == HOLD_KERNEL_CONFIG_SHA256,
            'Verified kernel8 config artifact missing')
    commands = verified.get('security_compile_commands')
    require(isinstance(commands, list) and {x.get('object') for x in commands} ==
            {'drivers/mfd/mt6360-core.o', 'drivers/regulator/mt6360-observe.o'},
            'Kernel8 report lacks both verified security compile commands')
    begin = image.find(b'IKCFG_ST')
    end = image.find(b'IKCFG_ED', begin + 8)
    require(0 <= begin < end and end - begin <= 4 * 1024**2, 'Image lacks bounded IKCONFIG')
    decoder = zlib.decompressobj(31)
    config = decoder.decompress(image[begin + 8:end], 4 * 1024**2 + 1)
    require(len(config) <= 4 * 1024**2 and decoder.eof and not decoder.unused_data and
            digest(config) == HOLD_KERNEL_CONFIG_SHA256 == verified.get('embedded_config_sha256'),
            'Kernel8 embedded config does not match actual export')
    values = config_values(config.decode())
    required = {'CONFIG_REBOOT_MODE': 'y', 'CONFIG_SYSCON_REBOOT_MODE': 'y',
                'CONFIG_SCSI_UFS_MEDIATEK': 'm', 'CONFIG_DEVTMPFS': 'n',
                'CONFIG_MEDIATEK_WATCHDOG': 'y', 'CONFIG_HW_RANDOM_MT67XX': 'y',
                'CONFIG_WATCHDOG_HANDLE_BOOT_ENABLED': 'y', 'CONFIG_WATCHDOG_OPEN_TIMEOUT': '0',
                'CONFIG_WATCHDOG_NOWAYOUT': 'n', 'CONFIG_WATCHDOG': 'y', 'CONFIG_WATCHDOG_CORE': 'y',
                'CONFIG_RESET_CONTROLLER': 'y', 'CONFIG_CFI_CLANG': 'y', 'CONFIG_SHADOW_CALL_STACK': 'y',
                'CONFIG_CFI_PERMISSIVE': 'n', 'CONFIG_UNWIND_PATCH_PAC_INTO_SCS': 'n', 'CONFIG_DYNAMIC_SCS': 'n',
                'CONFIG_I2C_MT65XX': 'y', 'CONFIG_I2C_CHARDEV': 'y',
                'CONFIG_MFD_MT6360': 'y', 'CONFIG_BLOODROSE_MT6360_OBSERVE': 'y',
                'CONFIG_REGULATOR_MT6360': 'n', 'CONFIG_MMC_MTK': 'n'}
    require(all(values.get(k, 'n') == v for k, v in required.items()),
            'Kernel8 violates native observation/security/watchdog/isolation config')
    release = re.search(rb'Linux version ([^ \x00\n]{1,200}) ', image)
    require(release is not None, 'Kernel8 release missing')
    stream = io.BytesIO()
    with gzip.GzipFile(filename='', mode='wb', fileobj=stream, compresslevel=6, mtime=0) as compressed:
        compressed.write(image)
    return image, stream.getvalue(), verification_raw, {
        'sha256': image_hash, 'size_bytes': len(image), 'release': release[1].decode('ascii'),
        'linux_banner': banner, 'regulator_hold_marker': HOLD_MARKER,
        'regulator_hold_root_property_required': HOLD_PROPERTY, 'build_version': 8,
        'native_MT6360_profile': 'BLOODROSE_MT6360_OBSERVE_V1', 'native_phase': 'observe-only',
        'prepared_tree': HOLD_KERNEL_TREE, 'source_commit': ACK_COMMIT,
        'embedded_config_sha256': digest(config), 'final_config_sha256': digest(config),
        'required_config': required, 'verification_report_sha256': digest(verification_raw),
        'builder_verification_accepted': True, 'builder_state_sha256': digest(state_raw),
        'builder_source_sha256': SECURITY_KERNEL_BUILDER_SHA256, 'builder_spec_sha256': digest(spec_raw),
        'CFI_and_SCS_configured': True, 'CFI_permissive': False,
        'CFI_SCS_runtime_integrity_verified': False, 'physical_execution_verified': False}


def load_reviewed_observe_helper(path):
    candidate = ROOT / 'kernel-reference/mt6360-observe-diagnostic-01'
    review_path = ROOT / 'kernel-reference/mt6360-observe-probe-review-01/helper-independent-review.json'
    binary = read_bounded(path, 4 * 1024**2)
    inputs = {'observe_source': (candidate / 'mt6360_observe.c', read_bounded(candidate / 'mt6360_observe.c', 128 * 1024)),
              'observe_manifest': (candidate / 'candidate-manifest.json', read_bounded(candidate / 'candidate-manifest.json', 128 * 1024)),
              'observe_independent_review': (review_path, read_bounded(review_path, 128 * 1024))}
    require(digest(binary) == OBS_BINARY_SHA256 and digest(inputs['observe_source'][1]) == OBS_SOURCE_SHA256 and
            digest(inputs['observe_manifest'][1]) == OBS_MANIFEST_SHA256 and
            digest(inputs['observe_independent_review'][1]) == OBS_REVIEW_SHA256,
            'Native sysfs helper/source/review changed')
    review = json.loads(inputs['observe_independent_review'][1], object_pairs_hook=no_duplicate_keys)
    require(review.get('accepted_for_packaging') is True and review.get('blocking_findings') == [] and
            review.get('source_sha256') == OBS_SOURCE_SHA256 and review.get('binary_sha256') == OBS_BINARY_SHA256,
            'Native sysfs helper independent review did not pass')
    elf = inspect_elf(binary, 'mt6360-observe-sysfs', executable=True)
    require(not elf['needed'] and elf['interpreter'] is None,
            'Native sysfs helper must be static without PT_INTERP/DT_NEEDED')
    return binary, elf, inputs


def protected_rebuild_header(header):
    result = bytearray(protected_header(header))
    result[8:12] = bytes(4)  # Compressed kernel length is also derived in V4.
    result[1632:1644] = bytes(12)  # Embedded recovery DTBO size and offset.
    result[1648:1652] = bytes(4)  # Embedded base DT table size; address stays protected.
    return bytes(result)


def replace_kernel_ramdisk(base, kernel_gzip, ramdisk, dt_components):
    header = bytearray(base.header)
    struct.pack_into('<I', header, 8, len(kernel_gzip))
    struct.pack_into('<I', header, 16, len(ramdisk))
    struct.pack_into('<I', header, 1632, len(dt_components['recovery_dtbo']))
    struct.pack_into('<I', header, 1648, len(dt_components['dtb']))
    parts = dict(base.components, kernel=kernel_gzip, ramdisk=ramdisk, **dt_components)
    result = bytearray(header)
    for name in ('kernel', 'ramdisk', 'second', 'recovery_dtbo', 'dtb'):
        data = parts[name]
        if name == 'recovery_dtbo':
            struct.pack_into('<Q', result, 1636, len(result) if data else 0)
        result.extend(data)
        result.extend(bytes((-len(result)) % base.page))
    identity = hashlib.sha1()
    for name in ('kernel', 'ramdisk', 'second', 'recovery_dtbo', 'dtb'):
        identity.update(parts[name])
        identity.update(struct.pack('<I', len(parts[name])))
    result[576:608] = identity.digest() + bytes(12)
    return bytes(result)


def load_reviewed_dt(bundle, review_path):
    verification_path = bundle / 'verification.json'
    verification_raw = read_bounded(verification_path, 128 * 1024)
    review_raw = read_bounded(review_path, 128 * 1024)
    require(digest(verification_raw) == DT_VERIFICATION_SHA256 and digest(review_raw) == DT_REVIEW_SHA256,
            'DT04 evidence differs from its frozen independent review')
    verification = json.loads(verification_raw.decode(), object_pairs_hook=no_duplicate_keys)
    review = json.loads(review_raw.decode(), object_pairs_hook=no_duplicate_keys)
    require(review.get('accepted_for_matching_passive_kernel_packaging') is True and
            review.get('blocking_findings') == [] and review.get('MMC_disabled_in_all_profiles') is True and
            len(review.get('independent_fdtoverlay_runs', [])) == 20 and
            review.get('MFD02_review_sha256') == 'fecf4c468889e1afddbe1e037393c674f61ccae263f3588684c9bdf6f40acbf9',
            'DT04 requires the independently reviewed native passive MFD02 profile')
    components, inputs = {}, {'dt_verification': (verification_path, verification_raw),
                              'dt_independent_review': (review_path, review_raw)}
    for key, name in (('dtb', 'dtb.table'), ('recovery_dtbo', 'recovery-dtbo.table')):
        path = bundle / name
        raw = read_bounded(path, 2 * 1024**2)
        expected = verification['artifacts'][name]
        require(len(raw) == expected['bytes'] and digest(raw) == expected['sha256'], 'Reviewed DT04 table changed')
        components[key] = raw
        inputs['reviewed_' + key] = (path, raw)
    return components, inputs


def observation_age(observed):
    require(isinstance(observed, str) and
            re.fullmatch(r'\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z', observed),
            'observed_utc must be UTC YYYY-MM-DDTHH:MM:SSZ')
    when = datetime.strptime(observed, '%Y-%m-%dT%H:%M:%SZ').replace(tzinfo=timezone.utc)
    age = (datetime.now(timezone.utc) - when).total_seconds()
    require(0 <= age <= MAX_PREFLIGHT_AGE, 'ColorOS host preflight is future-dated or older than 120 seconds')
    return age


def no_duplicate_keys(pairs):
    result = {}
    for key, value in pairs:
        require(key not in result, 'Duplicate host-preflight JSON key')
        result[key] = value
    return result


def load_preflight(path):
    require(1 <= path.stat().st_size <= 4096, 'Host-preflight JSON exceeds bounds')
    raw = path.read_bytes()
    require(len(raw) <= 4096, 'Host-preflight JSON changed/exceeds bounds')
    data = json.loads(raw.decode('ascii'), object_pairs_hook=no_duplicate_keys)
    require(isinstance(data, dict) and set(data) == set(PREFLIGHT_KEYS),
            'Host-preflight JSON must contain exactly the five canonical fields')
    require(data['model'] == TARGET_MODEL and data['serial'] == TARGET_SERIAL,
            'Host-preflight target identity mismatch')
    require(type(data['normal_boot_completed']) is int and data['normal_boot_completed'] == 1,
            'Host preflight must confirm normal_boot_completed=1 as a JSON integer')
    require(type(data['battery_percent']) is int and MIN_BATTERY <= data['battery_percent'] <= 100,
            'Prior ColorOS host battery must be an integer from 20 to 100')
    age = observation_age(data['observed_utc'])
    text = 'BLOODROSE_HOST_PREFLIGHT_V1\n' + ''.join(f'{key}={data[key]}\n' for key in PREFLIGHT_KEYS)
    encoded = text.encode('ascii')
    require(len(encoded) <= 4096, 'Embedded preflight text exceeds bounds')
    return data, raw, encoded, age


def command_line(image):
    return (image.header[64:576].split(b'\0', 1)[0] + b' ' +
            image.header[608:1632].split(b'\0', 1)[0])


def build(args):
    required_identity(allow_test=False)  # Synthetic identity cannot package a device image.
    output, reference = args.output.resolve(), args.reference_scripts.resolve()
    require(not output.exists() and not output.is_relative_to(reference.parent),
            'Choose a fresh output directory outside the reference checkout')
    helpers = [reference / name for name in ('recovery_image.py', 'recovery_avb.py')]
    require(all(p.is_file() for p in helpers) and args.avbtool.is_file(), 'Missing image/AVB helpers')
    sys.path.insert(0, str(reference))
    from recovery_image import AndroidV2, Entry, inflate_ramdisk, pack_newc, parse_newc
    from recovery_avb import add_footer, properties

    baseline, preflight_raw, preflight_text, first_age = load_preflight(args.host_preflight)
    stock = read_bounded(args.stock_recovery, PARTITION_SIZE)
    require(len(stock) == PARTITION_SIZE and digest(stock) == STOCK_SHA256,
            'Exact original stock recovery provenance check failed')
    template = read_bounded(args.ack_template, PARTITION_SIZE)
    require(len(template) == PARTITION_SIZE and digest(template) == TEMPLATE_SHA256,
            'Exact ACK recovery template size/SHA256 check failed')
    original_props = properties(stock)
    require(len(original_props) == 5 and properties(template) == original_props,
            'ACK template AVB properties must equal all five original stock properties')
    stock_image, base = AndroidV2(stock), AndroidV2(template)
    dt_components, dt_inputs = load_reviewed_dt(args.dt_bundle, args.dt_review)
    require(command_line(base).split().count(b'cpuidle.off=1') == 1,
            'ACK template must contain exactly one cpuidle.off=1 token')
    kernel_raw, kernel_gzip, verification_raw, kernel_report = load_verified_kernel(
        args.kernel_image, args.kernel_verification)
    kernel_address, ramdisk_address = (struct.unpack_from('<I', base.header, offset)[0] for offset in (12, 20))
    expanded_size = max(len(kernel_raw), struct.unpack_from('<Q', kernel_raw, 16)[0])
    require(kernel_address + expanded_size < ramdisk_address, 'Expanded rebuilt kernel overlaps ramdisk load address')
    init = read_bounded(args.init, 4 * 1024**2)
    init_elf = inspect_elf(init, 'init', executable=True)
    require(not init_elf['needed'], 'Collector init must be static with no DT_NEEDED/PT_INTERP')
    instrumentation_raw = read_bounded(args.instrumentation_report, 64 * 1024)
    instrumentation = json.loads(instrumentation_raw.decode('utf-8'), object_pairs_hook=no_duplicate_keys)
    require(instrumentation.get('compilado') is True and instrumentation.get('probe_version') == 4 and
            instrumentation.get('binary', {}).get('sha256') == digest(init),
            'Collector does not match its compiled V4 instrumentation report')
    if args.init_source is not None:
        require(digest(read_bounded(args.init_source, 1024 * 1024)) == instrumentation.get('source', {}).get('sha256'),
                'Collector source differs from its V4 compilation record')
    bpf = read_bounded(args.bpf_probe, 4 * 1024**2)
    bpf_elf = inspect_elf(bpf, 'bpf-probe', executable=True)
    require(not bpf_elf['needed'], 'bpf-probe must be static with no DT_NEEDED/PT_INTERP')
    i2c, i2c_elf, observe_inputs = load_reviewed_observe_helper(args.observe_probe)
    require(instrumentation.get('observe_helper', {}).get('sha256') == digest(i2c),
            'Native sysfs helper differs from its compilation and review record')
    payload = load_payload(args.payload_dir, args.recipe, args.elf_manifest)
    config = read_bounded(args.linker_config, 16 * 1024)
    require(digest(config) == _v2.CONFIG_SHA256, 'Config differs from reviewed minimal config')
    files = {'init': (init, 0o100755), 'payload/bpf-probe': (bpf, 0o100755),
             'bin/mt6360-observe-sysfs': (i2c, 0o100755),
             'linkerconfig/ld.config.txt': (config, 0o100644),
             'host-preflight.txt': (preflight_text, 0o100644)}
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
    require(len(files) == 20, 'Unexpected extra/missing ramdisk file')
    archive = pack_newc(entries)
    require(len(archive) <= 33 * 1024**2 and parse_newc(archive) == entries, 'newc bounds/round trip')
    packed = replace_kernel_ramdisk(base, kernel_gzip, gzip.compress(archive, compresslevel=9, mtime=0), dt_components)
    changed = AndroidV2(packed)
    require(len(packed) < PARTITION_SIZE - 64 * 1024 and
            protected_rebuild_header(base.header) == protected_rebuild_header(changed.header) and
            changed.components['kernel'] == kernel_gzip and
            all(changed.components[k] == value for k, value in dt_components.items()) and
            all(base.components[k] == changed.components[k] for k in UNCHANGED_COMPONENTS),
            'Repacking changed protected ACK header/DT components or exceeded bounds')
    observation_age(baseline['observed_utc'])
    output.mkdir(parents=True)
    image = output / 'recovery.img'
    image.write_bytes(packed)
    # Use original stock solely as AVB-property provenance, never as the kernel base.
    retained = add_footer(image, stock, args.avbtool, PARTITION_SIZE)
    candidate = image.read_bytes()
    final = AndroidV2(candidate)
    require(len(candidate) == PARTITION_SIZE and retained == original_props == properties(candidate),
            'Final partition size or stock AVB properties changed')
    require(protected_rebuild_header(base.header) == protected_rebuild_header(final.header) and
            command_line(base) == command_line(final) and
            final.components['kernel'] == kernel_gzip and gzip.decompress(final.components['kernel']) == kernel_raw and
            all(final.components[k] == value for k, value in dt_components.items()) and
            all(base.components[k] == final.components[k] for k in UNCHANGED_COMPONENTS) and
            parse_newc(inflate_ramdisk(final.components['ramdisk'])) == entries,
            'Final ACK header/cmdline/components or embedded ramdisk verification failed')
    final_age = observation_age(baseline['observed_utc'])
    input_data = {'stock_recovery': (args.stock_recovery, stock),
                  'ack_template': (args.ack_template, template), 'init': (args.init, init),
                  'bpf_probe': (args.bpf_probe, bpf), 'host_preflight': (args.host_preflight, preflight_raw),
                  'linker_config': (args.linker_config, config),
                  'new_kernel_image': (args.kernel_image, kernel_raw),
                  'kernel_verification': (args.kernel_verification, verification_raw),
                  'instrumentation_report': (args.instrumentation_report, instrumentation_raw)}
    input_data.update(dt_inputs)
    input_data.update(observe_inputs)
    input_data['mt6360_sysfs_helper'] = (args.observe_probe, i2c)
    for key, path in (('recipe', args.recipe), ('elf_manifest', args.elf_manifest)):
        input_data[key] = (path, read_bounded(path, 2 * 1024**2))
    report = {
        'schema_version': 4, 'project': 'BloodRose', 'purpose': 'isolated-native-mt6360-cached-observation-donor-and-bpf-probe',
        'inputs': {name: {'path': str(p.resolve()), 'size_bytes': len(data), 'sha256': digest(data)}
                   for name, (p, data) in input_data.items()},
        'tools': {str(p.resolve()): digest(p.read_bytes())
                  for p in [Path(__file__), V2_SOURCE, _v2.BASE, args.avbtool, *helpers]},
        'init_elf': init_elf, 'bpf_probe_elf': bpf_elf, 'observe_helper_elf': i2c_elf,
        'host_preflight': {'measurement_context': 'prior ColorOS host observation, not recovery runtime',
                           'values': baseline, 'age_seconds_at_start': first_age,
                           'age_seconds_at_final_validation': final_age,
                           'maximum_age_seconds': MAX_PREFLIGHT_AGE,
                           'minimum_host_battery_percent': MIN_BATTERY,
                           'ramdisk_path': 'host-preflight.txt', 'sha256': digest(preflight_text)},
        'runtime_battery_status': 'unavailable',
        'payload': {path: {'donor_source': f['source'], 'host_path': str(f['path']),
                           'ramdisk_path': f['destination'], 'size_bytes': len(f['data']),
                           'sha256': digest(f['data']), 'elf': f['elf']} for path, f in payload.items()},
        'extra_payload': {'bpf-probe': {'ramdisk_path': 'payload/bpf-probe',
                                      'size_bytes': len(bpf), 'sha256': digest(bpf)},
                          'mt6360-observe-sysfs': {'ramdisk_path': 'bin/mt6360-observe-sysfs',
                                           'size_bytes': len(i2c), 'sha256': digest(i2c)}},
        'dependency_closure_verified': True, 'linker_config_ramdisk_path': 'linkerconfig/ld.config.txt',
        'ramdisk_paths': [e.name for e in entries], 'ramdisk_archive_sha256': digest(archive),
        'candidate_size_bytes': len(candidate), 'candidate_sha256': digest(candidate),
        'oem_ramdisk_retained': False, 'kernel_base': 'verified ACK #8 CFI/SCS rebuild in the authorized remote workspace',
        'new_kernel': kernel_report, 'template_kernel_replaced': True,
        'compressed_kernel_sha256': digest(kernel_gzip),
        'stock_role': 'original provenance and five AVB properties; not kernel base',
        'unchanged_template_components': {k: {'sha256': digest(final.components[k]),
                                             'size_bytes': len(final.components[k])} for k in UNCHANGED_COMPONENTS},
        'template_vs_stock_components_equal': {k: base.components[k] == stock_image.components[k]
                                              for k in COMPONENTS},
        'template_cmdline_preserved': True, 'cpuidle_off_1_preserved': True,
        'fourth_child': 'mt6360_observe', 'helper_userspace_I2C_operations': 0, 'old_identity_helper_included': False,
        'reviewed_i2c5_dt_tables_embedded': True, 'native_observer_only_two_providers': True, 'MMC_MTK_disabled': True,
        'physical_dtbo_partition_write_required': False,
        'android_header_preserved_except_repacking_fields': True,
        'stock_avb_properties_preserved': retained, 'avb_algorithm': 'NONE', 'oem_signature_valid': False,
        'modules_included': False, 'host_build_verified': True, 'phone_operations_performed': False,
        'physical_execution_verified': False, 'payload_execution_verified': False,
        'source_attribution': 'h0nda1337/oppo-reno5-lite-cph2205-edk2-uefi scripts, BSD-2-Clause',
    }
    if args.init_source is not None:
        source = read_bounded(args.init_source, 1024 * 1024)
        report['init_source'] = {'path': str(args.init_source.resolve()), 'size_bytes': len(source),
                                 'sha256': digest(source)}
    (output / 'build.json').write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--init', type=Path, required=True)
    parser.add_argument('--bpf-probe', type=Path, required=True)
    parser.add_argument('--observe-probe', type=Path,
                        default=ROOT / 'kernel-reference/mt6360-observe-diagnostic-01/mt6360-observe-sysfs')
    parser.add_argument('--dt-bundle', type=Path,
                        default=ROOT / 'kernel-reference/i2c-dt-candidate-04')
    parser.add_argument('--dt-review', type=Path,
                        default=ROOT / 'kernel-reference/i2c-dt-review-04/independent-review.json')
    parser.add_argument('--host-preflight', type=Path, required=True)
    parser.add_argument('--kernel-image', type=Path, required=True,
                        help='Uncompressed newly rebuilt arm64 Image, copied from verified local Linux output')
    parser.add_argument('--kernel-verification', type=Path, required=True,
                        help='verification.json emitted by kernel-build/rebuild_kernel.py verify')
    parser.add_argument('--instrumentation-report', type=Path,
                        default=Path(__file__).resolve().parent / 'instrumentation-build.json')
    parser.add_argument('--stock-recovery', type=Path, required=True)
    parser.add_argument('--avbtool', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--init-source', type=Path, default=Path(__file__).resolve().parent / 'capture_init.c')
    parser.add_argument('--ack-template', type=Path, default=ROOT / 'kernel-reference' / 'ack66-template.img')
    parser.add_argument('--payload-dir', type=Path, default=ROOT / 'probe-payload')
    parser.add_argument('--recipe', type=Path, default=ROOT / 'probe-payload' / 'probe-recipe.json')
    parser.add_argument('--elf-manifest', type=Path, default=ROOT / 'probe-payload' / 'elf-manifest.json')
    parser.add_argument('--linker-config', type=Path,
                        default=ROOT / 'probe-source-v2' / 'payload-config' / 'ld.config.txt')
    parser.add_argument('--reference-scripts', type=Path, default=ROOT / 'reference-uefi' / 'scripts')
    print(json.dumps(build(parser.parse_args()), indent=2))


if __name__ == '__main__':
    main()
