"""Append only the six ART heap settings to the pinned #22 audio assets."""
import argparse
import json
from pathlib import Path
import sys

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from generate import PIN_POLICY, PROP, ROOT, decode, digest, encode, inventory, pinned, require

PARENT = HERE.parent / 'audio'
OUTPUT = HERE / 'bootstrap_assets.generated.h'
REPORT = HERE / 'assets.json'
PARENT_HEADER = '964f3effa49163c3c868304b69b90f20b4240f111c46abf2b876686438bceb44'
PARENT_REPORT = 'd1efbc4287eacdefca44cb62a35ae2c13195d73a880d4e0eb84d88bc2caaf218'
RC = ROOT / 'donor-metadata/vendor_a/vendor_a/etc/init/init.md.rc'
RC_SHA = '51c8b854972cafeb6592303a3fcf30ed667314ff66f42720341e0819850c685d'
CONTEXTS = ROOT / 'donor-metadata/system_a/system_a/system/etc/selinux/plat_property_contexts'
CONTEXTS_SHA = '3d24eb8827bb21ce6dc3df7820a89267c0357f5ebdda54e9ed3f4e24feaf721c'
POLICY = ROOT / 'drm-cadence-01/policy-01/cadence.policy30'
GATE = b'on early-init && property:ro.boot.ddrsize.range="[6144,)"'
PROFILE = ((b'startsize', b'16m'), (b'growthlimit', b'256m'), (b'size', b'512m'),
           (b'targetutilization', b'0.5'), (b'minfree', b'8m'), (b'maxfree', b'32m'))
HEAP = b'dalvik.vm.heap'


def extract(raw):
    lines = raw.splitlines()
    require(len(lines) >= 1109 and lines.count(GATE) == 1 and lines[1101] == GATE
            and not lines[1108].strip(), 'Unexpected ART profile boundary')
    items = [line.split() for line in lines[1102:1108]]
    require(items == [[b'setprop', HEAP + key, value] for key, value in PROFILE],
            'Unexpected ART profile keys, sequence or values')
    return b''.join(key + b'=' + value + b'\n' for _, key, value in items)


def inputs():
    header = pinned(PARENT / OUTPUT.name, PARENT_HEADER)
    info = json.loads(pinned(PARENT / REPORT.name, PARENT_REPORT))
    base = decode(header)
    require(encode(base) == header and len(base) == 17 and info['assets'] == inventory(base)
            and info['header_sha256'] == PARENT_HEADER and info['physical_policy_sha256'] == PIN_POLICY
            and len(info['required_file_bindings_from_graphics']) == 6, 'Audio input mismatch')
    pinned(POLICY, PIN_POLICY)
    contexts = [line.split() for line in pinned(CONTEXTS, CONTEXTS_SHA).splitlines()]
    for key, _ in PROFILE:
        require([row[1:] for row in contexts if row and row[0] == HEAP + key] ==
                [[b'u:object_r:dalvik_config_prop:s0', b'exact', b'string']], 'Unexpected heap type')
    return base, info, pinned(RC, RC_SHA)


def validate(base, result, rc):
    require(list(base) == list(result) and [k for k in base if base[k] != result[k]] == [PROP],
            'Only vendor/build.prop may change')
    require(base[PROP].endswith(b'\n') and HEAP not in base[PROP]
            and result[PROP] == base[PROP] + extract(rc), 'Unexpected heap or property change')


def build():
    base, info, rc = inputs()
    suffix = extract(rc)
    result = base | {PROP: base[PROP] + suffix}
    header = encode(result)
    validate(base, decode(header), rc)
    require(encode(decode(header)) == header, 'Non-canonical header')
    info.update(parent_sha256=PARENT_HEADER, parent_receipt_sha256=PARENT_REPORT,
                header_sha256=digest(header), header_bytes=len(header), assets=inventory(result),
                changed_from_parent=[PROP],
                heap_profile=dict(source='vendor_a:/etc/init/init.md.rc', source_sha256=RC_SHA,
                                  lines=[1102, 1108], nominal_mib='[6144,)',
                                  properties=suffix.decode('ascii').splitlines(),
                                  suffix_sha256=digest(suffix), property_contexts_sha256=CONTEXTS_SHA),
                limit='Offline only. ART limits, service startup and screen state require runtime evidence.')
    return header, (json.dumps(info, indent=2) + '\n').encode('ascii')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--write', action='store_true')
    args = parser.parse_args()
    header, report = build()
    for path, blob in ((OUTPUT, header), (REPORT, report)):
        if args.write and not path.exists():
            with path.open('xb') as output:
                output.write(blob)
        require(not path.is_symlink() and path.read_bytes() == blob, 'Unexpected file ' + path.name)
    print(json.dumps(dict(header_sha256=digest(header), receipt_sha256=digest(report),
                          vendor_build_prop=json.loads(report)['assets'][PROP])))
