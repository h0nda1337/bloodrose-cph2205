"""Run the bounded recovery supervisor against isolated local Linux test processes."""

import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import tempfile


HERE = Path(__file__).resolve().parent


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--receipt', type=Path, required=True)
    args = parser.parse_args()
    if os.getuid() != 0 or 'microsoft' not in os.uname().release.lower():
        parser.error('Run this isolated test as root in the local BloodRose WSL distribution')
    if args.receipt.exists() or not args.receipt.resolve().is_relative_to(HERE):
        parser.error('Use a fresh receipt in the handoff directory')
    with tempfile.TemporaryDirectory(prefix='bloodrose-supervisor-build-') as temporary:
        exe = Path(temporary) / 'test-supervisor'
        subprocess.run(['gcc', '-std=c11', '-O2', '-Wall', '-Wextra', '-Werror',
                        str(HERE / 'test_supervisor.c'), '-o', str(exe)], check=True)
        tested = subprocess.run([str(exe)], capture_output=True, text=True, timeout=12)
    print(tested.stdout, end='')
    if tested.returncode != 0 or tested.stderr:
        raise RuntimeError(f'Supervisor test exit={tested.returncode} stderr={tested.stderr!r}')
    scenarios = ('normal-exit', 'process-tree-timeout', 'nested-reboot', 'already-expired', 'signal-denied')
    observations = [line for line in tested.stdout.splitlines() if line.startswith('scenario=')]
    if len(observations) != len(scenarios) or 'descendant_pid=2' not in tested.stdout.splitlines():
        raise RuntimeError('Incomplete supervisor evidence')
    receipt = {
        'environment': f'native WSL {os.uname().machine} {os.uname().release}',
        'supervisor_sha256': sha256((HERE / 'supervisor.h').read_bytes()).hexdigest(),
        'scenario_results': dict(zip(scenarios, observations, strict=True)),
        'observed': tested.stdout.splitlines(),
        'physical_reboot': False,
        'loaded_android_or_selinux_policy': False,
    }
    with args.receipt.open('x', encoding='utf-8') as output:
        json.dump(receipt, output, indent=2)
        output.write('\n')


if __name__ == '__main__':
    main()
