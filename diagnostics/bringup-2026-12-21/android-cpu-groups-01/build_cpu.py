"""Build the #21 RAM launcher with only the CPU group setup and profile overrides."""
from argparse import ArgumentParser
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

from profiles import (HEADER, HERE, INIT, ROOT, VENDOR, decode, derive, read_inputs, require, sha)
sys.path.insert(0,str(ROOT/'drm-cadence-01'))
from prepare_run import profile
from package_pair import BASE, load_pins, read_pinned, write
from launcher import ZIG, validate_stream, zig_path

PARENT = 'e2affaebae790ee0cd060cfeebb14e0719baf75bb2790694ca9728a3e7fcbf55'
GEN = 'handoff/bootstrap_assets.generated.h'
VM = ROOT/'recovery-volume-bundle-01/handoff/ram14/candidate-28-cpu-profiles'


def build(out):
    require(out.parent == HERE and not out.exists(), 'Choose a new local output')
    directory, pin, manifest, msha, policy = profile('movie-vector')
    require(pin == PARENT, 'Unknown launcher')
    parent = json.loads(read_pinned(directory/'compile.json', pin))
    receipt = json.loads(read_pinned(BASE/'compile.json', parent['physical_baseline_compile_sha256']))
    require(parent['display_report']['kernel_build'] == 21 and parent['manifest_sha256'] == msha and
            parent['policy_sha256'] == policy, 'Incorrect baseline')
    read_pinned(directory/parent['binary'], parent['elf_sha256'])
    read_pinned(ROOT/'drm-cadence-01/policy-01/cadence.policy30', policy)
    volumes = load_pins(manifest,msha,directory/'compile.json',pin)
    for v in volumes:
        with v.path.open('rb') as stream:
            validate_stream(v,stream)
    sources = {n:read_pinned(directory/'source'/n, h) for n,h in parent['pinned_source_sha256'].items()}
    require(sha(sources[GEN]) == HEADER, 'Unknown generated source')
    original = decode(sources[GEN])
    sources[GEN], values = derive(read_inputs())
    vm = json.loads((VM/'cpu-prepared.json').read_bytes())
    guest = decode(read_pinned(VM/'source'/GEN, vm['guest_header_sha256']))
    require(sha(sources[GEN]) == vm['cpu_header_sha256'] and
            set(guest) == set(values) == set(original) | {VENDOR} and
            all(guest[k] == v for k,v in values.items() if k != INIT) and
            guest[INIT][vm['diagnostic_only_prefix_bytes']:] == values[INIT] and
            values[INIT].endswith(original[INIT]) and
            all(values[k] == v for k,v in original.items() if k != INIT), 'Profile drift')
    with TemporaryDirectory(dir=HERE) as tmp:
        stage = Path(tmp)/'stage'
        source = stage/'source'
        for name,data in sources.items():
            p = source/name
            p.parent.mkdir(parents=True,exist_ok=True)
            p.write_bytes(data)
        target = stage/parent['binary']
        subprocess.run([str(ZIG),*receipt['flags'],'-I',zig_path(source),
                        zig_path(source/'handoff/ram14/physical_ram14.c'),
                        zig_path(source/'handoff/transition/transition.c'),
                        '-o',zig_path(target)],cwd=tmp,check=True)
        raw = target.read_bytes()
        info = subprocess.check_output(['readelf','-Whl',target],text=True)
        markers = [b'BRDISPLAY/2 BEGIN kernel=21',b'BRMOVIE/1 %u ',b'BRBLIT/1 ',b'BRCAD/1 END',
                   policy.encode(), parent['provisional_bundle_sha256'].encode(),values[VENDOR],values[INIT]]
        require('AArch64' in info and 'INTERP' not in info and 'DYNAMIC' not in info and
                all(x in raw for x in markers) and raw.count(values[VENDOR]) == 1 and
                not any(x in raw for x in (b'BRCPU_BEGIN',b'br-vm-animation-cost',
                                             b'setprop persist.sys.animation.log true')), 'Invalid ARM64 bootstrap')
        digest = sha(raw)
        (stage/'provisional-self.pin').write_text(f'{len(raw)} {digest}\n')
        evidence = parent | dict(scope='Kernel #21, CPU groups, unchanged E volumes and SELinux',
                                 parent_launcher_sha256=pin,
                                 pinned_source_sha256={n:sha(raw) for n,raw in sources.items()},
                                 cpu_setup_sha256=sha(values[INIT]), cpu_profiles_sha256=sha(values[VENDOR]),
                                 elf_sha256=digest,elf_bytes=len(raw),physical_execution=False)
        signature = write(stage/'compile.json',evidence)
        load_pins(manifest,msha,stage/'compile.json',signature)
        stage.rename(out)
        print(json.dumps(dict(elf_sha256=digest,compile_sha256=signature,volumes=len(volumes))))


if __name__ == '__main__':
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('--output',type=Path,required=True)
    build(parser.parse_args().output.resolve())
