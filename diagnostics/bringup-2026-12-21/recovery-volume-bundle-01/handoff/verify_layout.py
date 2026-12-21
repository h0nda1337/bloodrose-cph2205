"""Verify all production RAM volumes feed the VM-style layout in a private namespace."""

import argparse
from contextlib import ExitStack
from hashlib import sha256
import json
import os
from pathlib import Path
import sys
import tempfile


HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

from transport import open_checked, send_batch
from verify_native import UnixConnection, check_no_live_backing, compile_receiver, connect
from volumes import VOLUMES


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--receipt', type=Path, required=True)
    parser.add_argument('--bootstrap', action='store_true')
    args = parser.parse_args()
    if os.getuid() != 0 or 'microsoft' not in os.uname().release.lower():
        parser.error('Run this isolated test as root in the local BloodRose WSL distribution')
    if args.receipt.exists() or not args.receipt.resolve().is_relative_to(HERE):
        parser.error('Use a fresh receipt in the handoff directory')
    check_no_live_backing()
    with tempfile.TemporaryDirectory(prefix='bloodrose-layout-') as temp, ExitStack() as stack:
        inputs = open_checked(stack, VOLUMES)
        mode = '-DBLOODROSE_BOOTSTRAP_TEST' if args.bootstrap else '-DBLOODROSE_LAYOUT_TEST'
        exe = compile_receiver(Path(temp) / 'build', VOLUMES, flags=[mode])
        channel, child = connect(exe, extra=['layout'])
        stack.enter_context(channel).settimeout(0.2)
        transferred = send_batch(UnixConnection(channel), VOLUMES, inputs, seconds=150)
        out, err = child.communicate(timeout=8)
    check_no_live_backing()
    lines = out.decode('ascii').splitlines()
    expected = ['child_pid=1 bindings=9 init_readable=1 static_media=1 persistent_paths_absent=1',
                'cleanup_tmp_entries=0 cleanup_dev_entries=0']
    if args.bootstrap:
        expected[0] = ('bootstrap_pid=1 assets=17 rc_readonly=1 donor_exec_mapping=1 media_noexec=1 '
                       'physical_block_gate=denied proc_private=1 sysfs_readonly=1 private_urandom=1 crng_ready=1 '
                       'binder=unsupported android_exec=stubbed')
    if child.returncode != 0 or not transferred['passed'] or lines != expected or err:
        raise RuntimeError(f'Layout failed {transferred!r}; stdout={lines!r}; stderr={err!r}')
    report = {
        'environment': f'native WSL {os.uname().machine} {os.uname().release}',
        'layout_sha256': sha256((HERE / 'layout.h').read_bytes()).hexdigest(),
        'bundle': transferred,
        'observations': lines,
        'ran_android_init': False,
        'loaded_selinux_policy': False,
        'physical_hardware_used': False,
    }
    if args.bootstrap:
        report['bootstrap_sha256'] = sha256((HERE / 'bootstrap.h').read_bytes()).hexdigest()
        report['generated_assets_sha256'] = sha256((HERE / 'bootstrap_assets.generated.h').read_bytes()).hexdigest()
        report['binderfs_native_observed'] = 'mount returned ENODEV'
        report['labeled_private_dev_tested'] = False
    with args.receipt.open('x', encoding='utf-8') as output:
        json.dump(report, output, indent=2)
        output.write('\n')
    print(json.dumps(report, indent=2))


if __name__ == '__main__':
    main()
