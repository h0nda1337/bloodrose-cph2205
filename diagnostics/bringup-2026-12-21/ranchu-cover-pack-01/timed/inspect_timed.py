"""Compare the timed variant against the retained #31/#33 instrumentation and source recipe."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from build_timed import (HERE, PACK, OLD_ART, HEADER, REFS, ORIG, PINS, PARENT, NEW, reference,
                         inventory, original, install, digest, read, require, check_build, render_present)
read(PACK/'inspect_pack.py','116476d2c3b0e4a05139d071843ed5882b4c848aebe95e7d39a79653e7064492')
from inspect_pack import decode, prove_loop


def fresh(path):
    require(path.parent == HERE and path.resolve() == path and not path.exists(), 'Choose new local output')
    return path


def inspection(folder):
    require(folder.parent == HERE and folder.resolve() == folder, 'Expected a local instrumented build')
    prior = reference()
    report = check_build(folder,prior)
    source = report['source_sha256']
    with TemporaryDirectory(prefix='br-timed-inspection-') as tmp:
        base = original(Path(tmp)/'original',prior)
        new = Path(tmp)/'proposed'
        render_present.baseline(new)
        install(new,prior,base)
        after = inventory(new)
        changed = sorted(n for n in set(base)|set(after) if base.get(n)!=after.get(n))
        require(changed == [HEADER] and {name:after[name] for name in source} == source,
                'Unexpected regenerated source delta')
    old = OLD_ART/prior['binary']
    binary = folder/report['binary']
    text = binary.read_bytes()
    traces = {}
    for prefix in prior['trace_prefixes']:
        key = prefix.encode()+b' n='
        full = key + text.split(key,1)[1].split(b'\0',1)[0]
        require(old.read_bytes().count(full+b'\0') == text.count(full+b'\0') == 1,
                'Changed trace '+prefix)
        traces[prefix] = full.decode()
    oldops = [item[2] for item in decode(old)]
    require(all(any(s.startswith(op+' ') for s in oldops) for op in ('ldrb','ldrh','strb','strh')) and
            not any(s.startswith(('ld4 ','st3 ')) for s in oldops),'Unexpected parent assembly')
    loop = prove_loop(decode(binary))
    tested = json.loads(read(PACK/'arm64-01.json','059d92186872d30a9cc607b82cdf6d50c11afa673162a070dfeff5b200117c73'))
    require(tested['passed'] and tested['source_loop_sha256'] == sha256(NEW).hexdigest() and
            [i['opcode'] for i in loop['instructions']] == [i['opcode'] for i in tested['linked_loop']],
            'Different NEON loop from the original isolated ARM test')
    return dict(scope='Offline Android ARM64 build, intended only for a future diskless VM.',
                reference_guests_prepared_sha256=REFS,reference_composer_sha256=PARENT,
                reference_receipt_sha256=PINS[OLD_ART/'build.json'],compositor_sha256=digest(binary),
                build_receipt_sha256=digest(folder/'build.json'),generated_file_count=len(base),
                changed_sources=changed, generated_tree_before=base, modified_source_sha256=source[HEADER],
                verified_archived_sources=list(source), includes_and_loop_only=True,
                trace_formats_preserved=traces,clock=report['clock'],max_records_each=report['max_records_each'],
                unchanged_needed=True,unchanged_dynamic_imports=report['unchanged_dynamic_imports'],
                translation_units=report['translation_units'],packed_rgb_loop=loop,previous_untimed_opcodes_match=True,
                executable_run=False,phone_used=False,system_vm_used=False,volume_created=False)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--input',required=True,type=Path)
    parser.add_argument('--output',required=True,type=Path)
    args = parser.parse_args()
    result = inspection(args.input.absolute())
    with fresh(args.output.absolute()).open('x') as out:
        json.dump(result,out,indent=2)
        out.write('\n')
    print(json.dumps({k:v for k,v in result.items() if k!='generated_tree_before'},indent=2))
