"""Add the reviewed empty user-zero directories to the physical launcher init script."""
import argparse
import json
from pathlib import Path
import sys

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from generate import INIT, PIN_POLICY, ROOT, decode, digest, encode, inventory, pinned, require

PARENT = HERE.parent / 'storage-env'
HEADER = HERE / 'bootstrap_assets.generated.h'
REPORT = HERE / 'assets.json'
HEADER_SHA = '0ce06381affadeb3203bac35c3fa4549233b68b4f251e7c91085c6e9fb648cf9'
REPORT_SHA = '58f0cda7a694f2b75d2431bb636b034c54aace1bff9a9d29309ac728d8dae32f'
POLICY = ROOT / 'drm-cadence-01/policy-01/cadence.policy30'
MODULE = ROOT / 'ui-user0-profile-01/user_zero.py'
MODULE_SHA = 'fae5a0834dd3fa453e3034a7022b1edabfa86d9a76534a22354ba2b0d087f694'
BLOCK_SHA = '93e942801cc381aad44e2e19f1cac44396996051271a6d2715d2b16510b592eb'
ANCHOR = b'    restorecon /data/misc_ce\n'
require(MODULE.resolve() == MODULE, 'Unexpected user-zero source')
pinned(MODULE, MODULE_SHA)
sys.path.insert(0, str(MODULE.parent))
import user_zero as user
require(Path(user.__file__).resolve() == MODULE and user.ANCHOR == ANCHOR, 'Wrong init helper')


def inputs():
    raw = pinned(PARENT / HEADER.name, HEADER_SHA)
    base = decode(raw)
    info = json.loads(pinned(PARENT / REPORT.name, REPORT_SHA))
    require(encode(base) == raw and len(base) == 17 and inventory(base) == info['assets']
            and info['header_sha256'] == HEADER_SHA and info['physical_policy_sha256'] == PIN_POLICY
            and len(info['required_file_bindings_from_graphics']) == 6, 'Storage profile mismatch')
    pinned(POLICY, PIN_POLICY)
    return base, info


def validate(base, result):
    require(list(base) == list(result) and [k for k in base if result[k] != base[k]] == [INIT],
            'Unexpected physical asset change')
    block = user.recipe()
    require(digest(block) == BLOCK_SHA and len(block) == 944 and len(user.DIRS) == 10,
            'Unknown user zero recipe')
    require(base[INIT].count(ANCHOR) == 1 and result[INIT] == user.install(base[INIT]) ==
            base[INIT].replace(ANCHOR, ANCHOR + block) and result[INIT].count(block) == 1,
            'User directory insertion diverged')
    require(not any(tag in result[INIT] for tag in (b'ro.hw_timeout_multiplier', b'bloodrose_virt',
            b'bloodrose-framework-logcat', b'keymint', b'roles.xml', b'runtime-permissions.xml')),
            'VM-only or persistent state in physical init')
    commands = block.splitlines()
    require(len(commands) == 20, 'Directory initialization count')
    for i, (path, attrs) in enumerate(user.DIRS):
        name = b'/data/' + path.encode('ascii')
        require(commands[2*i:2*i+2] == [b'    mkdir ' + name + b' ' + attrs.encode('ascii'),
                                         b'    restorecon ' + name], 'Expected mkdir and restorecon only')


def build():
    base, info = inputs()
    result = base | {INIT: user.install(base[INIT])}
    header = encode(result)
    parsed = decode(header)
    validate(base, parsed)
    require(encode(parsed) == header, 'Noncanonical header')
    info.update(parent_sha256=HEADER_SHA, parent_receipt_sha256=REPORT_SHA,
                header_sha256=digest(header), header_bytes=len(header),
                assets=inventory(parsed), changed_from_parent=[INIT],
                user0=dict(source='ui-user0-profile-01/user_zero.py', source_sha256=MODULE_SHA,
                           inserted_sha256=BLOCK_SHA, inserted_bytes=len(user.recipe()),
                           directories=[p for p, _ in user.DIRS], seeded_files=[]),
                limit='Offline only. Android creates the runtime files in the RAM guest.')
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
