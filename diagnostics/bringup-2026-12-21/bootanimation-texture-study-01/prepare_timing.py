"""Prepare a diskless control #26 variant with Motorola's native frame logger.

Builds a new VM launcher only. Never runs a VM or uses ADB/fastboot.
"""
from argparse import ArgumentParser
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
RAM = HERE.parent/'recovery-volume-bundle-01/handoff/ram14'
CONTROL = RAM/'candidate-26-cost-observation'
RECEIPT = 'b70920ed9b99d2c0a09c99c8c0fd53c0ca0a5731cfae38ca9c21c830066f1dfa'
HEADER = 'dffd6c183b2d69e743a435e1cf5a0adcb9ed74a6146831b4b7aafb5f03945fff'
INIT = 'bloodrose/init.rc'
PROP = b'setprop persist.sys.animation.log true'
sys.path.insert(0, str(RAM))
import prepare_candidate as base
generator = base.generate_assets


def require(ok, description):
    if not ok:
        raise ValueError(description)


def checkpoint():
    raw = (CONTROL/'prepared.json').read_bytes()
    require(sha256(raw).hexdigest() == RECEIPT, 'Unknown reference VM')
    return json.loads(raw)


def prefix():
    rc = (HERE/'vm-timing.rc').read_bytes()
    commands = [line for line in rc.splitlines() if line and not line.startswith(b'#')]
    require(commands == [b'on early-init && property:ro.boot.hardware=bloodrose_virt',
                         b'    '+PROP] and rc.endswith(b'\n'), 'Unexpected diagnostic action')
    return rc + b'\n'


def extract(header):
    asset = re.search(r'\{"/bloodrose/init.rc", (asset_\d+),', header)[1]
    body = re.search(r'unsigned char '+asset+r'\[\] = \{(.*?)\};', header, re.S)[1]
    raw = bytes(int(v, 16) for v in re.findall(r'0x([\da-f]{2})', body))
    return body, raw


def diagnostic_assets(path, *flags):
    require(not path.exists() and not any(flags), 'Only the unmodified 9 GiB base profile is supported')
    with TemporaryDirectory(dir=path.parent) as tmp:
        initial = Path(tmp)/'base.h'
        manifest = generator(initial, *flags)
        raw = initial.read_bytes()
    require(sha256(raw).hexdigest() == HEADER and manifest == checkpoint()['assets'], 'Unexpected base assets')
    text = raw.decode('ascii')
    body, original = extract(text)
    initial = sha256(original).hexdigest()
    require(text.count(body) == text.count(initial) == 1 and initial == manifest[INIT]['sha256']
            and PROP not in original and b'BootAnimation:V' in original, 'Unexpected base logger')
    rc = prefix() + original
    changed = sha256(rc).hexdigest()
    new_body = '\n' + ''.join('    ' + ', '.join(f'0x{b:02x}' for b in rc[n:n+24]) + ',\n'
                             for n in range(0, len(rc), 24))
    converted = text.replace(body, new_body).replace(initial, changed)
    require(extract(converted)[1] == rc, 'RC emission mismatch')
    manifest[INIT] = dict(sha256=changed, bytes=len(rc))
    with path.open('xb') as out:
        out.write(converted.encode('ascii'))
    return manifest


def verify(folder):
    reference = checkpoint()
    data = json.loads((folder/'prepared.json').read_bytes())
    for key in ('elf_bytes', 'elf_sha256', 'assets'):
        require(data.keys() == reference.keys() and key in data, 'Receipt fields changed')
    require(all(data[k] == v for k,v in reference.items() if k not in ('assets','elf_bytes','elf_sha256')),
            'Unexpected non-RC changes')
    with TemporaryDirectory(dir=HERE) as tmp:
        header = Path(tmp)/'asset.h'
        desired = diagnostic_assets(header)
        require(header.read_bytes() == (folder/'source/handoff/bootstrap_assets.generated.h').read_bytes(),
                'Unrecognized generated assets')
        expected = extract(header.read_text())[1]
    binary = (folder/'runtime-init').read_bytes()
    require(data['assets'] == desired and data['elf_bytes'] == len(binary) and
            data['elf_sha256'] == sha256(binary).hexdigest() and binary.count(expected) == 1 and
            data['dt']['sha256'] == base.digest(folder/'runtime-panel.dtb'), 'Launch input mismatch')
    return {'base_sha256': RECEIPT, 'candidate_sha256': base.digest(folder/'prepared.json'),
            'rc_prefix_sha256': sha256(prefix()).hexdigest(), 'modified_asset': INIT,
            'executable_sha256':data['elf_sha256'], 'all_five_volumes_unchanged': True,
            'vm_only': True, 'property': PROP.decode()}


def build(out):
    require('microsoft' in os.uname().release.lower() and out.parent in (RAM, HERE) and not out.exists(),
            'Expected a new local VM output directory')
    control = checkpoint()
    graphics = control['graphics_overlay']
    with patch.object(base, 'generate_assets', diagnostic_assets):
        base.prepare(out, backing_rootfs=True, memory_mib=9216, profile=control['profile'],
                     overlay=base.CADENCE_COST_RECEIPT, overlay_sha=graphics['sha256'],
                     composer_sha=graphics['composer_sha256'], callback_writer=True)
    result = verify(out)
    with (out/'timing-prepared.json').open('x') as fp:
        json.dump(result, fp, indent=2)
        fp.write('\n')
    print(json.dumps(result))


if __name__ == '__main__':
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('--output',type=Path,required=True)
    build(parser.parse_args().output.resolve())
