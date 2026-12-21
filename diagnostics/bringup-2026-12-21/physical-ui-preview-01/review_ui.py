"""Offline gate for a reviewed UI package. No adb, fastboot, device or USB operations."""
from datetime import datetime, timezone
from hashlib import sha256
import argparse
import json
from pathlib import Path
import runpy
from tempfile import TemporaryDirectory

HERE = Path(__file__).resolve().parent
API = runpy.run_path(str(HERE / 'rehearse.py'))
ROOT = HERE.parent
PROFILES = {
    'ui-user0': '562522d08f3332a8cd584eceb2e3a94cb39cef47748b98c486cbeac549ee36c3',
    'ui-location': '1a8ad4cb6d1eff844d14a3d0d26acf48f72cae10fa256b91e8b246fcba393d42',
    'ui-radio': '248a484eb221b2f5ada11d00c7609d3e4b339776a3a40bc7320b80dbe4064974',
    'ui-env': 'b82a54252a6d8a9db9c1160ef474e3b1d1822bc90be0a16bbb2465bcd0d92489',
    'ui-heap': 'f4c953ed9893c8dca052d087d898d6d91448ce639c01550768da66e144a75822',
    'ui-mirror': 'e5f37b234b88942665df094fc6f9218c88219582a4b638396a2c7fa9a5f27618',
}
from install_recovery_trial import verify_ram14_preflight, verify_takeover_image, PARTITION_SIZE


def guard(ok, msg):
    if not ok:
        raise ValueError(msg)


def unpack(folder, summary):
    image = API['read_pinned'](folder / 'package/recovery.img', summary['candidate_sha256'])
    build = json.loads(API['read_pinned'](folder / 'package/build.json', summary['build_sha256']))
    verify_ram14_preflight(image, json.loads((folder / 'preflight.json').read_bytes()))
    verify_takeover_image(image, build)
    guard(len(image) == PARTITION_SIZE and build['candidate_sha256'] == summary['candidate_sha256']
          and build['kernel_build'] == 22 and build['ramdisk_round_trip']
          and build['stock_avb_properties_verified'] and build['dt_preserved'], 'Bad package')
    parsed = API['AndroidV2'](image)
    sections = {key: sha256(raw).hexdigest() for key, raw in parsed.components.items() if key != 'ramdisk'}
    entries = API['parse_newc'](API['inflate_ramdisk'](parsed.components['ramdisk']))
    members = []
    for entry in entries:
        if entry.name == 'host-preflight.txt':
            # File length and literal data vary with a separately verified ColorOS observation.
            members.append((entry.name, entry.fields[:6] + entry.fields[7:], None))
        else:
            members.append((entry.name, entry.fields, sha256(entry.data).hexdigest()))
    return sections, members, build['cmdline_delta'], build['inherited_sections']


def rebuild(folder, pre, arm):
    (folder / 'preflight.json').write_bytes(pre)
    at = datetime.fromisoformat(json.loads(pre)['observed_utc'])
    return API['prepare_run'].pack(folder, arm, utc=at)


def review(folder, arm, now=None):
    logged = json.loads(API['read_pinned'](HERE / ('rehearsal-'+arm[3:]+'.json'), PROFILES[arm]))['variant']
    saved = json.loads((folder / 'package/pack-summary.json').read_bytes())
    guards = {k: v for k, v in logged.items() if k not in ('candidate_sha256', 'build_sha256')}
    guard(all(saved.get(k) == v for k, v in guards.items()) and saved['arm'] == arm, 'Wrong profile')
    pre = (folder / 'preflight.json').read_bytes()
    timestamp = datetime.fromisoformat(json.loads(pre)['observed_utc'])
    with TemporaryDirectory(dir=HERE) as d:
        tmp = Path(d)
        base = API['read_pinned'](API['PREFLIGHT'], API['PREFLIGHT_SHA'])
        guard(rebuild(tmp, base, arm) == logged, 'Failed to reproduce historical package')
        guard(unpack(tmp, logged) == unpack(folder, saved), 'Package changed beyond host preflight')
    elapsed = ((now or datetime.now(timezone.utc)) - timestamp).total_seconds()
    guard(0 <= elapsed <= 120, 'Expired ColorOS observation')
    return saved['candidate_sha256']


def selftest(arm):
    with TemporaryDirectory(dir=HERE) as d:
        tmp = Path(d)
        data = json.loads(API['read_pinned'](API['PREFLIGHT'], API['PREFLIGHT_SHA']))
        data['battery_percent'] = 100 if data['battery_percent'] != 100 else 99
        at = datetime.fromisoformat(data['observed_utc'])
        saved = rebuild(tmp, json.dumps(data).encode(), arm)
        guard(review(tmp, arm, now=at) == saved['candidate_sha256'], 'Bad test hash')
        path = tmp / 'package/recovery.img'
        with path.open('r+b') as f:
            f.seek(5000)
            b = f.read(1)
            f.seek(5000)
            f.write(bytes([b[0] ^ 1]))
        try:
            unpack(tmp, saved)
        except (RuntimeError, ValueError):
            return
        raise ValueError('Changed payload accepted')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--arm', choices=tuple(PROFILES), default='ui-heap')
    g = parser.add_mutually_exclusive_group(required=True)
    g.add_argument('--selftest', action='store_true')
    g.add_argument('--run', type=Path)
    args = parser.parse_args()
    if args.selftest:
        selftest(args.arm)
        print('Offline preflight variation accepted, changed payload rejected')
    else:
        folder = args.run.resolve()
        guard(folder.parent == ROOT and folder.name.startswith('physical-kernel22-'+args.arm+'-'), 'Bad path')
        print(review(folder, args.arm))

