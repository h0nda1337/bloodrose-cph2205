"""Diskless animation control with equivalent CPU task policies on Linux 6.6."""
from argparse import ArgumentParser
import json
from pathlib import Path
import sys
from unittest.mock import patch

from profiles import (BASE, HEADER, HERE, INIT, PINS, ROOT, VENDOR, decode, derive, read_inputs,
                      require, sha)
sys.path.insert(0, str(ROOT/'bootanimation-texture-study-01'))
from prepare_timing import RAM, base, checkpoint, prefix


def metadata(files):
    return {name:dict(sha256=sha(data), bytes=len(data)) for name,data in files.items()}


def build(out):
    require(out.parent == RAM and not out.exists() and out.name.startswith('candidate-'),
            'Expected a new RAM guest')
    original = checkpoint()
    require(sha(BASE.read_bytes()) == HEADER and metadata(decode(BASE.read_bytes())) == original['assets'],
            'Mismatch between control #26 and #21 virtual assets')
    files = read_inputs()
    common, values = derive(files)
    observer = (HERE/'observe-vm.rc').read_bytes()
    guest, vm = derive(files, prefix()+observer+b'\n')
    require(guest != common and vm[INIT].endswith(values[INIT]) and
            all(vm[k] == v for k,v in values.items() if k != INIT), 'Incorrect guest overlay')
    def generate(path, *flags):
        require(not any(flags), 'Timing candidate must use ordinary RAM startup')
        with path.open('xb') as f:
            f.write(guest)
        return metadata(vm)
    graphics = original['graphics_overlay']
    with patch.object(base, 'generate_assets', generate):
        base.prepare(out, backing_rootfs=True, memory_mib=9216, profile=original['profile'],
                     overlay=base.CADENCE_COST_RECEIPT, overlay_sha=graphics['sha256'],
                     composer_sha=graphics['composer_sha256'], callback_writer=True)
    actual = json.loads((out/'prepared.json').read_bytes())
    delta = sorted(k for k in actual.keys() | original.keys() if actual.get(k) != original.get(k))
    require(set(delta) <= {'assets','elf_sha256','elf_bytes'} and
            actual['assets'] == metadata(vm), 'Unrelated change to control')
    raw = (out/'runtime-init').read_bytes()
    require(sha(raw) == actual['elf_sha256'] and len(raw) == actual['elf_bytes'] and
            raw.count(vm[INIT]) == raw.count(vm[VENDOR]) == 1 and
            (out/'source/handoff/bootstrap_assets.generated.h').read_bytes() == guest and
            base.digest(out/'runtime-panel.dtb') == original['dt']['sha256'], 'Unverified guest bootstrap')
    proof = dict(scope='QEMU only. Runtime behavior still requires observation.', input_sha256=PINS,
                 reference_sha256=HEADER, cpu_header_sha256=sha(common), guest_header_sha256=sha(guest),
                 prepared_sha256=base.digest(out/'prepared.json'), changed_fields=delta,
                 expected_cpu_profiles=metadata(values)[VENDOR], graphics=graphics['sha256'],
                 diagnostic_only_prefix_bytes=len(vm[INIT])-len(values[INIT]),
                 original_five_volumes=True, original_policy=True, original_screen_geometry=True)
    with (out/'cpu-prepared.json').open('x') as f:
        json.dump(proof,f,indent=2)
        f.write('\n')
    print(json.dumps(proof))


if __name__ == '__main__':
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('--output',type=Path,required=True)
    build(parser.parse_args().output.resolve())
