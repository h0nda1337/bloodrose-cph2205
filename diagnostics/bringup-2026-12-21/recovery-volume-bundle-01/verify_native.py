"""Exercise the receiver under WSL without connecting or changing any phone."""

import argparse
from contextlib import ExitStack
import errno
from hashlib import sha256
import json
import os
from pathlib import Path
import socket
import subprocess
import tempfile
import time

from build import HERE, SHA_HASH, BASE, pinned
from transport import COMMAND, open_checked, read_line, send_batch
from volumes import VOLUMES, Volume, bundle_digest, pins_header, validate_stream


class UnixConnection:
    def __init__(self, stream):
        self.stream = stream

    def read(self, size):
        try:
            value = self.stream.recv(size)
        except TimeoutError:
            return b''
        if not value:
            raise EOFError('receiver closed the connection')
        return value

    def write(self, data):
        return self.stream.send(data)


def compile_receiver(folder, volumes, flags=()):
    folder.mkdir()
    (folder / 'sha256.h').write_bytes(pinned(BASE / 'sha256.h', SHA_HASH))
    (folder / 'volume_pins.h').write_text(pins_header(volumes), encoding='ascii')
    exe = folder / 'test-receiver'
    subprocess.run(['gcc', '-std=c11', '-Wall', '-Wextra', '-Werror', '-O2', *flags, '-I', str(folder),
                    str(HERE / 'test_receiver.c'), '-o', str(exe)], check=True)
    return exe


def connect(exe, timeout_ms=180_000, extra=()):
    local, child = socket.socketpair()
    with child:
        process = subprocess.Popen([str(exe), str(child.fileno()), str(timeout_ms), *extra],
                                   pass_fds=(child.fileno(),), stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    return local, process


def confirm_cleanup(process, exit_code):
    out, err = process.communicate(timeout=8)
    if process.returncode != exit_code or out != b'cleanup_tmp_entries=0 cleanup_dev_entries=0\n' or err:
        raise AssertionError(f'receiver exit={process.returncode}, stdout={out!r}, stderr={err!r}')


def check_no_live_backing():
    for node in Path('/sys/class/block').glob('loop*/loop/backing_file'):
        try:
            if 'bloodrose-volumes.' in node.read_text():
                raise AssertionError(f'Receiver left a bound loop at {node}')
        except FileNotFoundError:
            continue


def line(expected, channel, deadline):
    observed = read_line(channel, deadline).decode().strip()
    if expected != observed:
        raise AssertionError(f'Expected {expected!r}, got {observed!r}')
    return observed


def status(stage, error, verified, mounted):
    return f'BRVOL/1 RESULT ok=0 stage={stage} errno={error} verified={verified} mounted={mounted} cleanup=1'


def begin(local, volumes, deadline):
    channel = UnixConnection(local)
    identity = bundle_digest(volumes)
    local.sendall(COMMAND)
    line(f'BRVOL/1 READY {identity} {len(volumes)} {sum(v.size for v in volumes)}', channel, deadline)
    return channel, f'BRVOL/1 COMMIT {identity}\n'.encode()


def want(index, volumes, channel, deadline):
    v = volumes[index]
    line(f'BRVOL/1 WANT {index} {v.name} {v.size} {v.sha}', channel, deadline)
    return v.path.read_bytes()


def test_negative(exe, volumes, case):
    local, process = connect(exe, 900 if case == 'deadline-abort' else 10_000)
    with local:
        local.settimeout(0.2)
        deadline = time.monotonic() + 5
        channel, commit = begin(local, volumes, deadline)
        for index in range(len(volumes)):
            data = want(index, volumes, channel, deadline)
            if case == 'changed-sha256':
                local.sendall(bytes([data[0] ^ 1]) + data[1:])
                expected = status('receive', errno.EBADMSG, 0, 0)
                break
            if case == 'truncated-transfer':
                local.sendall(data[:256])
                local.shutdown(socket.SHUT_WR)
                expected = status('receive', errno.EPIPE, 0, 0)
                break
            if case == 'deadline-abort':
                local.sendall(data[:256])
                try:
                    read_line(channel, deadline)
                except EOFError:
                    break
                raise AssertionError('deadline did not abort the partial upload')
            local.sendall(data)
        else:
            if case == 'incorrect-commit':
                local.sendall(b'WRONG\n')
                expected = status('commit', errno.EBADMSG, len(volumes), 0)
            elif case == 'queued-bytes':
                local.sendall(commit + b'REBOOT\n')
                expected = status('commit', errno.EBADMSG, len(volumes), 0)
            elif case == 'second-mount-fails':
                local.sendall(commit)
                expected = status('mount', errno.EINVAL, len(volumes), 1)
            else:
                raise ValueError(case)
        observed = 'connection closed at deadline' if case == 'deadline-abort' else line(expected, channel, deadline)
        confirm_cleanup(process, 1)
    check_no_live_backing()
    return {'name': case, 'observed': observed, 'private_staging_entries_after_cleanup': 0,
            'live_loop_backing_after_cleanup': 0}


def small_fixtures(folder):
    source = folder / 'source'
    source.mkdir()
    (source / 'expected.txt').write_text('BloodRose EROFS witness\n', encoding='ascii')
    good = folder / 'fixture.erofs'
    subprocess.run(['mkfs.erofs', str(good), str(source)], check=True, capture_output=True)
    bad = folder / 'broken.erofs'
    damaged = bytearray(good.read_bytes())
    damaged[1036] = 0  # The EROFS superblock block-size bits are invalid. The image head still matches.
    bad.write_bytes(damaged)

    def describe(name, file):
        return Volume(name, file, file.stat().st_size, sha256(file.read_bytes()).hexdigest(), 'expected.txt')

    good_pin = describe('first', good)
    broken = (good_pin, describe('second', bad))
    for v in broken:
        with v.path.open('rb') as stream:
            validate_stream(v, stream)
    return (good_pin, describe('second', good)), broken


def test_transport(exe, volumes):
    with ExitStack() as stack:
        inputs = open_checked(stack, volumes)
        local, process = connect(exe)
        stack.enter_context(local)
        local.settimeout(0.2)
        observed = send_batch(UnixConnection(local), volumes, inputs, seconds=150)
        if not observed['passed']:
            out, err = process.communicate(timeout=8)
            raise AssertionError(f'{observed}, receiver stdout={out!r}, stderr={err!r}')
        confirm_cleanup(process, 0)
    check_no_live_backing()
    return observed


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--receipt', type=Path, required=True)
    args = parser.parse_args()
    if os.getuid() != 0 or 'microsoft' not in os.uname().release.lower():
        parser.error('Run as root in the local BloodRose WSL instance')
    if args.receipt.exists() or not args.receipt.resolve().is_relative_to(HERE):
        parser.error('Use a fresh receipt file inside this isolated experiment')
    check_no_live_backing()
    with tempfile.TemporaryDirectory(prefix='bloodrose-volume-native-') as temp:
        folder = Path(temp)
        fixture, broken = small_fixtures(folder)
        receiver_ok = compile_receiver(folder / 'valid', fixture)
        good = test_transport(receiver_ok, fixture)
        print(good['result_line'], flush=True)
        negatives = []
        for case in ('changed-sha256', 'truncated-transfer', 'incorrect-commit', 'queued-bytes', 'deadline-abort'):
            negatives.append(test_negative(receiver_ok, fixture, case))
            print(negatives[-1], flush=True)
        negatives.append(test_negative(compile_receiver(folder / 'broken', broken), broken, 'second-mount-fails'))
        print(negatives[-1], flush=True)
        full = test_transport(compile_receiver(folder / 'production', VOLUMES), VOLUMES)
        print(full['result_line'], flush=True)
    report = {
        'environment': f'native WSL {os.uname().machine} {os.uname().release}',
        'transport': 'Unix socketpair with exact BRVOL/1 production framing',
        'mounts': 'live read-only EROFS in a private mount namespace with loop backing on tmpfs noswap',
        'production': full,
        'bundle_bytes': sum(v.size for v in VOLUMES),
        'volumes': [{'name': v.name, 'bytes': v.size, 'sha256': v.sha, 'mounted_witness': v.witness}
                    for v in VOLUMES],
        'negative_cases': negatives,
        'physical_hardware_used': False,
    }
    args.receipt.write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')


if __name__ == '__main__':
    main()
