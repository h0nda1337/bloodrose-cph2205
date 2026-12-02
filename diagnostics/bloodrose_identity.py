# SPDX-License-Identifier: BSD-2-Clause
# Copyright (c) 2026 h0nda1337
"""Required local identity. No operational identity is distributed."""
import json
import os
from pathlib import Path
import re
import stat

HOST_TEST_SERIAL = 'HOSTTESTONLY0000'


def _unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError('Duplicate identity key')
        result[key] = value
    return result


def load_identity(path, *, allow_test=False):
    """A fixture may be read by offline parsers, never a device operation."""
    path = Path(path)
    info = path.lstat()
    if not stat.S_ISREG(info.st_mode) or not 1 <= info.st_size <= 4096:
        raise ValueError('Identity must be a bounded regular file')
    raw = path.read_bytes()
    if len(raw) != info.st_size or len(raw) > 4096:
        raise ValueError('Identity changed while reading')
    value = json.loads(raw.decode('utf-8'), object_pairs_hook=_unique)
    if set(value) != {'model', 'serial', 'host_test_only'}:
        raise ValueError('Identity requires exactly model, serial and host_test_only')
    if value['model'] != 'CPH2205' or type(value['host_test_only']) is not bool:
        raise ValueError('Only an explicit CPH2205 identity is accepted')
    serial = value['serial']
    if not isinstance(serial, str) or not re.fullmatch(r'[A-Za-z0-9]{8,64}', serial):
        raise ValueError('An exact alphanumeric serial is required; wildcards are forbidden')
    if value['host_test_only']:
        if not allow_test or serial != HOST_TEST_SERIAL:
            raise ValueError('Host fixture cannot authorize a device operation or production build')
    elif serial == HOST_TEST_SERIAL:
        raise ValueError('Fixture serial cannot be used as a production identity')
    return value


def required_identity(*, allow_test=False):
    path = os.environ.get('BLOODROSE_IDENTITY_CONFIG')
    if not path:
        raise RuntimeError('BLOODROSE_IDENTITY_CONFIG must name a private local identity file; no default exists')
    return load_identity(path, allow_test=allow_test)


def c_header(identity):
    serial = json.dumps(identity['serial'])
    barrier = ''
    if identity['host_test_only']:
        barrier = ('#define BLOODROSE_HOST_TEST_IDENTITY 1\n'
                   '#if defined(__aarch64__) || defined(__arm__) || defined(__ANDROID__)\n'
                   '#error "Host-test identity cannot compile an ARM/Android diagnostic"\n'
                   '#endif\n')
    return ('/* Generated private file. Do not commit or distribute. */\n'
            '#ifndef BLOODROSE_PRIVATE_IDENTITY_H\n#define BLOODROSE_PRIVATE_IDENTITY_H\n'
            + barrier + '#define BLOODROSE_EXPECTED_SERIAL ' + serial + '\n#endif\n')
