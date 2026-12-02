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

"""Kernel8 actual-export pins over the preserved, reviewed preparation template."""
import hashlib
import importlib.util
import json
from pathlib import Path
import sys

sys.dont_write_bytecode = True
_HERE = Path(__file__).resolve().parent
_TEMPLATE = _HERE / 'build_probe_template.py'
_TEMPLATE_SHA256 = '773da21e745ef88da652e829a8af88f4f9919b1b66a6c8240f5eb1a7ff26575f'
if hashlib.sha256(_TEMPLATE.read_bytes()).hexdigest() != _TEMPLATE_SHA256:
    raise ValueError('Preserved preparation template changed')
_load_spec = importlib.util.spec_from_file_location('bloodrose_preserved_observe_packer', _TEMPLATE)
_template = importlib.util.module_from_spec(_load_spec)
_load_spec.loader.exec_module(_template)
# Runtime defaults and tools provenance refer to this effective pin override.
_template.__file__ = str(Path(__file__).resolve())
_template.HOLD_KERNEL_IMAGE_SHA256 = '666f58de9ba8766d0f58a7a81ee80aacb6c3213304105f8db845959dc736cb96'
_template.HOLD_KERNEL_CONFIG_SHA256 = '2438857340e88539b0cdbcf7ad7163008445a57d981bfc784c903b323446c1bd'
_template.HOLD_KERNEL_REPORT_SHA256 = 'e4f02102d27638a7f72527811bb0607bf8106071d90881d3e79de2e0d0835e39'
_template.SECURITY_KERNEL_STATE_SHA256 = '3fa5e6c86e3cddde79004f7cf5d604a7f907309eefc8bc37ba126d82b7f8f46e'
_template.OBSERVE_KERNEL_SPEC_SHA256 = 'a5750db5bd872453965b8ccdd0e138745aab8eb3aa76f3948efd535a38c2f9be'
_template.SECURITY_KERNEL_BUILDER_SHA256 = '7cb4d100f19651bba1865876277ec9d4f7b44183185594098abe2bdb81560f99'
_VERIFY_DRIVER_SHA256 = '430ec1283573c6c47c4ae7d1cadd99a5a869472e1aa8b93dba906faad2bed87d'
_VERIFY_BASE_METHOD_SHA256 = '3ec68a1519b97cb440e7acf96f7e118252baa8003881163717408587eb5e2dce'
_ORIGINAL_LOAD = _template.load_verified_kernel


def load_verified_kernel(image_path, verification_path):
    result = _ORIGINAL_LOAD(image_path, verification_path)
    image, compressed, report_raw, summary = result
    report = json.loads(report_raw, object_pairs_hook=_template.no_duplicate_keys)
    state_raw = _template.read_bounded(Path(verification_path).with_name('builder-state.json'), 2 * 1024**2)
    state = json.loads(state_raw, object_pairs_hook=_template.no_duplicate_keys)
    provenance = {
        'verification_driver_sha256': _VERIFY_DRIVER_SHA256,
        'verification_driver_build_script_sha256': _template.SECURITY_KERNEL_BUILDER_SHA256,
        'verification_driver_base_method_sha256': _VERIFY_BASE_METHOD_SHA256,
        'verification_driver_role': 'verification_only; original build script and artifacts unchanged'}
    _template.require(all(state.get(k) == report.get(k) == v for k, v in provenance.items()),
                      'Kernel8 verification-only driver provenance differs')
    builder_source = _template.ROOT / 'kernel-build/rebuild_observe_kernel_fix2.py'
    driver_source = _template.ROOT / 'kernel-build/verify_observe_kernel_driver.py'
    _template.require(_template.digest(_template.read_bounded(builder_source, 2 * 1024**2)) ==
                      _template.SECURITY_KERNEL_BUILDER_SHA256 and
                      _template.digest(_template.read_bounded(driver_source, 2 * 1024**2)) == _VERIFY_DRIVER_SHA256,
                      'Frozen actual build or verification-only source changed')
    summary.update(provenance)
    summary.update(pin_override_sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
                   preserved_pin_template_sha256=_TEMPLATE_SHA256,
                   completed_identical_banner_copies_deduplicated=True)
    return image, compressed, report_raw, summary


_template.load_verified_kernel = load_verified_kernel
_ORIGINAL_BUILD = _template.build


def build(args):
    report = _ORIGINAL_BUILD(args)
    extra = {'kernel8_builder_state': Path(args.kernel_verification).with_name('builder-state.json'),
             'kernel8_build_spec': Path(args.kernel_verification).with_name('build-spec.json'),
             'kernel8_actual_builder': _template.ROOT / 'kernel-build/rebuild_observe_kernel_fix2.py',
             'kernel8_verification_driver': _template.ROOT / 'kernel-build/verify_observe_kernel_driver.py',
             'preserved_packer_template': _TEMPLATE}
    for key, path in extra.items():
        raw = _template.read_bounded(path, 2 * 1024**2)
        report['inputs'][key] = {'path': str(path.resolve()), 'size_bytes': len(raw), 'sha256': _template.digest(raw)}
    report['tools'][str(_TEMPLATE.resolve())] = _TEMPLATE_SHA256
    report['kernel8_pin_override'] = {'compiled_builder_sha256': _template.SECURITY_KERNEL_BUILDER_SHA256,
                                    'verification_only_driver_sha256': _VERIFY_DRIVER_SHA256,
                                    'preserved_template_sha256': _TEMPLATE_SHA256}
    (args.output / 'build.json').write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')
    return report


_template.build = build
globals().update({key: value for key, value in vars(_template).items() if not key.startswith('__')})

if __name__ == '__main__':
    _template.main()
