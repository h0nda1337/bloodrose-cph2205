"""Derive the donor's storage environment and two init aliases for the #22 RAM preview."""
from argparse import ArgumentParser
import json
from pathlib import Path
import sys

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
PARENT = HERE.parent / 'mirror'
sys.path.insert(0, str(PARENT))
from generate_mirror import (DONOR, DONOR_SHA, INIT, PIN_POLICY, POLICY, ROOT, decode, digest,
                             encode, inventory, pinned, require)

HEADER = HERE / 'bootstrap_assets.generated.h'
REPORT = HERE / 'assets.json'
HEADER_SHA = '530a113a24993241a0a603ce06f3a162996061c82150127ffe56c179aa6e23cb'
REPORT_SHA = '00bb2c461c7c511bc50d3ac186078f5743f76279c89d98aaac762c14cabb1ad6'
ENV = ROOT / 'donor-metadata/system_a/system_a/init.environ.rc'
ENV_SHA = 'cb612c1ab9a5edf2a70664a881e6f80aa3b97088c98ef7a8dca69d569c1a8b14'
EARLY = b'on early-init\n    export ASEC_MOUNTPOINT /mnt/asec\n'
VOLUME = b'    mkdir /mnt/runtime/full/self 0755 root root\n'


def inputs():
    header = pinned(PARENT / HEADER.name, HEADER_SHA)
    base = decode(header)
    info = json.loads(pinned(PARENT / REPORT.name, REPORT_SHA))
    require(encode(base) == header and len(base) == 17 and inventory(base) == info['assets'] and
            info['header_sha256'] == HEADER_SHA and info['physical_policy_sha256'] == PIN_POLICY and
            len(info['required_file_bindings_from_graphics']) == 6, 'Mismatch in mirror assets')
    pinned(POLICY, PIN_POLICY)
    return base, info, pinned(ENV, ENV_SHA), pinned(DONOR, DONOR_SHA)


def storage(env, rc):
    require(digest(env) == ENV_SHA and digest(rc) == DONOR_SHA, 'Unexpected donor source')
    lines = env.splitlines()
    require([line for line in lines if line.startswith(b'on ')] == [b'on early-init'] and
            lines.index(b'on early-init') < 6, 'Unexpected environment stage')
    exports = [lines[6], lines[10]]
    links = rc.splitlines()[302:304]
    require(exports == [b'    export ANDROID_STORAGE /storage', b'    export EXTERNAL_STORAGE /sdcard']
            and links == [b'    symlink /storage/self/primary /mnt/sdcard',
                          b'    symlink /mnt/user/0/primary /mnt/runtime/default/self/primary'],
            'Unexpected donor storage settings')
    return b'\n'.join(exports) + b'\n', b'\n'.join(links) + b'\n'


def change(init, env, rc):
    exports, aliases = storage(env, rc)
    require(init.count(EARLY) == init.count(VOLUME) == 1 and init.index(EARLY) < init.index(VOLUME)
            and not any(key in init for key in (b'export ANDROID_STORAGE ', b'export EXTERNAL_STORAGE ',
                         b' /mnt/sdcard\n', b' /mnt/runtime/default/self/primary\n')),
            'Unexpected anchors or duplicate storage setup')
    return init.replace(EARLY, EARLY + exports).replace(VOLUME, VOLUME + aliases)


def validate(base, result, env, rc):
    require(list(base) == list(result) and [k for k in base if result[k] != base[k]] == [INIT] and
            result[INIT] == change(base[INIT], env, rc), 'Unexpected payload or RC change')


def build():
    base, info, env, rc = inputs()
    result = base | {INIT: change(base[INIT], env, rc)}
    header = encode(result)
    decoded = decode(header)
    validate(base, decoded, env, rc)
    require(encode(decoded) == header, 'Non-canonical header')
    addition = b''.join(storage(env, rc))
    info.update(parent_sha256=HEADER_SHA, parent_receipt_sha256=REPORT_SHA, header_sha256=digest(header),
                header_bytes=len(header), assets=inventory(decoded), changed_from_parent=[INIT],
                storage_env=dict(source='system_a:/init.environ.rc', source_sha256=ENV_SHA, lines=[7, 11],
                                 aliases_source='system_a:/system/etc/init/hw/init.rc',
                                 aliases_sha256=DONOR_SHA, aliases_lines=[303, 304],
                                 exports_and_aliases_sha256=digest(addition), inserted_bytes=len(addition),
                                 launcher_requires_symlink={'/sdcard': '/storage/self/primary'}),
                limit='Offline RC only. The launcher must supply the root symlink. No mounted media verified.')
    return header, (json.dumps(info, indent=2) + '\n').encode('ascii')


if __name__ == '__main__':
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('--write', action='store_true')
    args = parser.parse_args()
    header, report = build()
    for path, data in ((HEADER, header), (REPORT, report)):
        if args.write and not path.exists():
            with path.open('xb') as output:
                output.write(data)
        require(not path.is_symlink() and path.read_bytes() == data, 'Unexpected file ' + path.name)
    print(json.dumps(dict(header_sha256=digest(header), receipt_sha256=digest(report),
                          init_rc=json.loads(report)['assets'][INIT],
                          delta_sha256=json.loads(report)['storage_env']['exports_and_aliases_sha256'])))
