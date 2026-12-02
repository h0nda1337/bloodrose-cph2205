#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause
# Copyright (c) 2026 h0nda1337
"""Generate a private C header; never query or operate a device."""
import argparse
import json
from pathlib import Path
import sys

sys.dont_write_bytecode=True
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'diagnostics'))
from bloodrose_identity import HOST_TEST_SERIAL, c_header, load_identity


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument('--config', type=Path, help='Required private JSON: model, serial, host_test_only=false')
    mode.add_argument('--host-tests-only', action='store_true', help='Create fixture blocked for ARM/Android and device tools')
    parser.add_argument('--output-dir', type=Path, required=True, help='New private/generated output directory')
    args = parser.parse_args()
    output = args.output_dir.resolve()
    for owned in ('diagnostics', 'tools', 'docs', 'kernel', 'LICENSES'):
        if output == ROOT / owned or (ROOT / owned) in output.parents:
            parser.error('Generated identity must stay outside public source subtrees')
    identity = ({'model': 'CPH2205', 'serial': HOST_TEST_SERIAL, 'host_test_only': True}
                if args.host_tests_only else load_identity(args.config, allow_test=False))
    output.mkdir(parents=True, exist_ok=True)
    header = output / 'bloodrose_private_identity.h'
    with header.open('x', encoding='utf-8', newline='\n') as stream:
        stream.write(c_header(identity))
    if args.host_tests_only:
        with (output / 'host-test-identity.json').open('x', encoding='utf-8', newline='\n') as stream:
            json.dump(identity, stream, indent=2)
            stream.write('\n')
    print(json.dumps({'header_generated': True, 'host_test_only': identity['host_test_only'], 'device_actions': 0}))


if __name__ == '__main__':
    main()
