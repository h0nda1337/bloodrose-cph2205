"""Derive the physical RAM-only data mirror RC from the #22 heap profile."""
import argparse
import json
from pathlib import Path
import sys

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from generate import INIT, PIN_POLICY, ROOT, ZYGOTE, decode, digest, encode, inventory, pinned, require

PARENT = HERE.parent / 'heap'
HEADER = HERE / 'bootstrap_assets.generated.h'
REPORT = HERE / 'assets.json'
HEADER_SHA = '34fd543c01a0be6e57d8bc3ec65a5bab95c83591d7d1acd1445e2c1a5a093933'
REPORT_SHA = '1b2d2a36d4d28b74b8a811f43f47eb22276c70e5057f3ea5a01c90c7a7ce0806'
POLICY = ROOT / 'drm-cadence-01/policy-01/cadence.policy30'
DONOR = ROOT / 'donor-metadata/system_a/system_a/system/etc/init/hw/init.rc'
DONOR_SHA = '5da006c70c6f2aa6d55e2d42fa0e7c0c8e6191554f68e4bfe6554bab28c85ba5'
BEGIN = b'    mount tmpfs tmpfs /data_mirror '
END = b'    mount none /data/misc/profiles/ref /data_mirror/ref_profiles bind rec'
MISC = b'    mkdir /data/misc_ce 01771 system misc encryption=None'
ANCHOR = b'    restorecon /data/misc/profiles/cur/0\n'
INSERT_SHA = '54517d456fb3e7257e629c5f3f906b4c32f95456b9c49cbe2307561922a9e312'


def extract(raw):
    rows = raw.split(b'\n')
    require(digest(raw) == DONOR_SHA and rows[1076] == MISC and
            [n for n, line in enumerate(rows) if line.startswith(BEGIN)] == [1092] and
            rows.count(END) == 1 and rows[1118] == END, 'Unexpected donor mirror boundaries')
    selected = [line for line in rows[1092:1119] if line.strip() and not line.lstrip().startswith(b'#')]
    addition = b'\n'.join([MISC, b'    restorecon /data/misc_ce', *selected, b''])
    require(digest(addition) == INSERT_SHA, 'Unexpected donor mirror commands')
    return addition


def inputs():
    raw = pinned(PARENT / HEADER.name, HEADER_SHA)
    base = decode(raw)
    info = json.loads(pinned(PARENT / REPORT.name, REPORT_SHA))
    require(encode(base) == raw and len(base) == 17 and inventory(base) == info['assets'] and
            info['header_sha256'] == HEADER_SHA and info['physical_policy_sha256'] == PIN_POLICY
            and len(info['required_file_bindings_from_graphics']) == 6, 'Heap profile mismatch')
    pinned(POLICY, PIN_POLICY)
    return base, info, pinned(DONOR, DONOR_SHA)


def validate(base, updated, raw):
    require(list(base) == list(updated) and [k for k in base if base[k] != updated[k]] == [INIT],
            'Unexpected payload change')
    init = base[INIT]
    require(init.count(ANCHOR) == 1 and ANCHOR + b'    start lmkd\n    start installd\n' in init and
            b'/data_mirror' not in init and b'/data/misc_ce' not in init, 'Unexpected insertion point')
    require(updated[INIT] == init.replace(ANCHOR, ANCHOR + extract(raw)),
            'Mirror commands must immediately precede lmkd and installd')


def build():
    base, info, raw = inputs()
    block = extract(raw)
    result = base | {INIT: base[INIT].replace(ANCHOR, ANCHOR + block)}
    header = encode(result)
    parsed = decode(header)
    validate(base, parsed, raw)
    require(encode(parsed) == header, 'Header did not round trip')
    info.update(parent_sha256=HEADER_SHA, parent_receipt_sha256=REPORT_SHA,
                header_sha256=digest(header), header_bytes=len(header),
                assets=inventory(parsed), changed_from_parent=[INIT],
                data_mirror=dict(source='system_a:/system/etc/init/hw/init.rc',
                                 source_sha256=DONOR_SHA, misc_ce_line=1077,
                                 lines=[1093, 1119], inserted_after=ANCHOR.decode().strip(),
                                 inserted_bytes=len(block), inserted_sha256=digest(block),
                                 launcher_requires_mountpoint='/data_mirror'),
                limit='Offline RC only. Mounts and app startup require runtime verification.')
    return header, (json.dumps(info, indent=2) + '\n').encode('ascii')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--write', action='store_true')
    args = parser.parse_args()
    header, report = build()
    for path, data in ((HEADER, header), (REPORT, report)):
        if args.write and not path.exists():
            with path.open('xb') as fp:
                fp.write(data)
        require(not path.is_symlink() and path.read_bytes() == data, 'Unexpected file ' + path.name)
    print(json.dumps(dict(header_sha256=digest(header), receipt_sha256=digest(report),
                          init_rc=json.loads(report)['assets'][INIT])))
