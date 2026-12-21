"""Build the #31/#33 instrumented Android compositor with the single NEON packing change."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
PACK = HERE.parent
ROOT = PACK.parent
ORIG = ROOT/'ranchu-present-cost-01'
OLD_ART = ORIG/'artifacts-01'
RAM = ROOT/'recovery-volume-bundle-01/handoff/ram14'
REFS = {
    'candidate-31-present-cost': '581c051e2811628ff2c28358fe1930daff3582cc0c49b39be10b5fb66113270d',
    'candidate-31b-present-cost-ten': '581c051e2811628ff2c28358fe1930daff3582cc0c49b39be10b5fb66113270d',
    'candidate-33-cpu-player': '1e09855a4e070c127a23a60ef8205055e6060c7e141fad5c7fd089a28ca83371',
}
PINS = {
    PACK/'render_pack.py': 'a4fc56bdc317d8336ebb9db2a0070dcfad88d2ae368e2f0ea527cc4d5713aacc',
    ORIG/'build_present.py': '0d7019529a3081b586b184bfc4bd68f7cd8b5bb29cfb9c0cc7008ad5dbfa57bb',
    ORIG/'render_present.py': '7aa331fdc55a85d867f2818cf89285b6d9d505bdec6cf38e8f0f356071b7a3bc',
    OLD_ART/'build.json': 'f38cca2344ec2791bd2bd746d8e6b9347d25b7b602da822507584c01ebc14216',
}
PARENT = 'ae47f5d588382ffdb670c8c792303c55796f3eb16714e7d9785cfbee2d46540d'
for filename, pin in PINS.items():
    if filename.resolve() != filename or sha256(filename.read_bytes()).hexdigest() != pin:
        raise ValueError('Unexpected input '+str(filename))
sys.path[:0] = [str(PACK),str(ORIG)]
import render_pack as pack
import build_present, render_present
from render_pack import HEADER, NEW, OLD, digest, read, require


def reference():
    pack.verify()
    prior = json.loads(read(OLD_ART/'build.json',PINS[OLD_ART/'build.json']))
    read(OLD_ART/prior['binary'], PARENT)
    require(prior['candidate_sha256'] == PARENT and set(prior['source_sha256']) == set(render_present.FILES),
            'Unexpected instrumented composer')
    for key,pin in prior['source_sha256'].items():
        read(OLD_ART/'review-source'/key,pin)
    for name,pin in REFS.items():
        guest = json.loads(read(RAM/name/'prepared.json',pin))
        require(guest['graphics_overlay']['composer_sha256'] == PARENT,
                'Unexpected guest control compositor '+name)
    return prior


def transformed(data):
    include = b'#include "SimpleDrmCopy.h"\n'
    require(data.count(OLD)==1 and data.count(include)==1 and b'arm_neon.h' not in data,
            'Unexpected prior header')
    changed = data.replace(include,include+b'#include <arm_neon.h>\n').replace(OLD,NEW)
    require(changed.replace(NEW,OLD).replace(b'#include <arm_neon.h>\n',b'') == data,
            'Unrelated edit in instrumented filter')
    return changed


def inventory(folder):
    files = sorted(folder.rglob('*'))
    require(not any(p.is_symlink() for p in files),'Source links not supported')
    return {p.relative_to(folder).as_posix():digest(p) for p in files if p.is_file()}


def original(folder, prior):
    render_present.baseline(folder)
    render_present.instrument(folder)
    base = inventory(folder)
    require(all(base[k] == pin for k,pin in prior['source_sha256'].items()),'Instrumented tree changed')
    return base


def install(folder, prior, before):
    render_present.instrument(folder)
    require(inventory(folder) == before,'Pre-change instrumented material differs')
    path = folder/HEADER
    data = transformed(read(path,prior['source_sha256'][HEADER]))
    path.write_bytes(data)
    require(inventory(folder) == before | {HEADER:sha256(data).hexdigest()},'Unexpected extra source changes')


def check_build(folder, prior):
    report = json.loads((folder/'build.json').read_bytes())
    binary = folder/prior['binary']
    prev = OLD_ART/prior['binary']
    expected = transformed((OLD_ART/'review-source'/HEADER).read_bytes())
    hashes = prior['source_sha256'] | {HEADER:sha256(expected).hexdigest()}
    require(inventory(folder/'review-source') == hashes and
            report == dict(prior,parent_sha256=PARENT,baseline_sha256=PARENT,
                           candidate_sha256=digest(binary),source_sha256=hashes) and
            digest(binary) != PARENT and build_present.imports(prev) == build_present.imports(binary) and
            build_present.needed(prev) == build_present.needed(binary), 'Unexpected instrumented product')
    for tag in prior['trace_prefixes']:
        prefix = tag.encode()+b' n='
        def fmt(elf):
            data = elf.read_bytes()
            require(data.count(prefix)==1,'Missing trace format '+tag)
            return data.split(prefix,1)[1].split(b'\0',1)[0]
        require(fmt(binary) == fmt(prev),'Changed log format '+tag)
    return report


def build(destination):
    require(destination.parent == HERE and destination.resolve() == destination and not destination.exists(),
            'A fresh local output is required')
    prior = reference()
    with TemporaryDirectory(prefix='br-original-present-') as tmp:
        before = original(Path(tmp)/'hwc3',prior)
    # build_present uses E_SHA for its receipt. Its actual parent for this run
    # is the pinned instrumented build. The original E validator is left intact.
    def baseline(src):
        render_present.baseline(src)
        return OLD_ART/prior['binary']
    with patch.object(build_present,'HERE',HERE), patch.object(build_present,'E_SHA',PARENT), \
         patch.object(build_present,'baseline',baseline), \
         patch.object(build_present,'instrument',lambda src:install(src,prior,before)):
        build_present.build(destination)
    check_build(destination,prior)
    print('build receipt',digest(destination/'build.json'))


if __name__ == '__main__':
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument('--output',type=Path,required=True)
    build(cli.parse_args().output.absolute())
