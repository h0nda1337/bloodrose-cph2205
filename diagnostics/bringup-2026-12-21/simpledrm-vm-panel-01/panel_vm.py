#!/usr/bin/env python3
"""Exercise the Oppo panel geometry on the ACK simpledrm driver in an isolated VM."""

import argparse
from contextlib import closing
import gzip
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import socket
import stat
import subprocess
import sys
import tempfile
import time


HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
KERNEL = ROOT / 'kernel-build/kernel12-fsverity-local-01/Image'
KERNEL_SHA = 'a4899505a594c3774499ca082894c26ee31b1d3ef6e5a670a6ddf44e97399109'
PANEL_SOURCE = ROOT / 'kernel-reference/simpledrm-panel-probe-01/simpledrm_panel_probe.c'
PANEL_SHA = '4883468025765eebebea9614e4bb980201e2be7f239e6ded4acbae9f810acece'
PROBE_SHA = '4002f79a9b4bd802ec62323151cd3e62946e072d67151686fe263ab78e9fd2fe'
QEMU = '/usr/bin/qemu-system-aarch64'
MACHINE = 'virt-8.2,gic-version=3,dtb-randomness=off,dump-guest-core=off'
MEMORY_MIB = 1024
WIDTH, HEIGHT, STRIDE = 1080, 2400, 4352
FRONTBUFFER = 0x78000000  # QEMU RAM only, unrelated to the phone's physical address map.
FRAME_BYTES = HEIGHT * STRIDE
LIMIT_SECONDS = 65

sys.path.insert(0, str(ROOT / 'reference-uefi/scripts'))
from recovery_image import Entry, pack_newc, parse_newc


def sha(data):
    return hashlib.sha256(data).hexdigest()


def run_tool(argv):
    return subprocess.run(argv, check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=15).stdout


def qemu_base(machine, kernel=KERNEL):
    return [QEMU, '-nodefaults', '-no-user-config', '-machine', machine, '-accel', 'tcg',
            '-cpu', 'cortex-a55', '-smp', '2', '-m', str(MEMORY_MIB), '-display', 'none',
            '-nic', 'none', '-monitor', 'none', '-no-reboot', '-kernel', str(kernel)]


def make_fdt(path, memory_mib=MEMORY_MIB, cpu='cortex-a55', nvme=False, seed_android=False,
             geometry=(WIDTH, HEIGHT, STRIDE)):
    width, height, stride = geometry
    capacity = (height * stride + 4095) & ~4095
    arguments = qemu_base(f'{MACHINE},dumpdtb={path}') + ['-serial', 'none']
    arguments[arguments.index('-m') + 1] = str(memory_mib)
    arguments[arguments.index('-cpu') + 1] = cpu
    if nvme:
        arguments += ['-device', 'nvme,id=br-controller,serial=BloodRoseSystem']
    run_tool(arguments)
    memory = run_tool(['/usr/bin/fdtget', '-t', 'x', str(path), '/memory@40000000', 'reg'])
    if [int(cell, 16) for cell in memory.split()] != [0, 0x40000000, 0, memory_mib << 20]:
        raise ValueError('Unexpected QEMU memory map')
    if not 0x40000000 < FRONTBUFFER < FRONTBUFFER + capacity <= 0x40000000 + (memory_mib << 20):
        raise ValueError('Framebuffer is outside guest RAM')

    def put(node, prop, values=(), typ='x'):
        run_tool(['/usr/bin/fdtput', '-t', typ, str(path), node, prop, *values])

    def create(node):
        run_tool(['/usr/bin/fdtput', '-cp', str(path), node])

    reservation = f'/reserved-memory/panel@{FRONTBUFFER:x}'
    framebuffer = f'/chosen/framebuffer@{FRONTBUFFER:x}'
    create(reservation)
    create(framebuffer)
    for bus in ('/reserved-memory', '/chosen'):
        put(bus, '#address-cells', ('2',))
        put(bus, '#size-cells', ('2',))
        put(bus, 'ranges')
    region = ('0', f'{FRONTBUFFER:x}', '0', f'{capacity:x}')
    put(reservation, 'reg', region)
    put(reservation, 'no-map')
    put(framebuffer, 'compatible', ('simple-framebuffer',), 's')
    put(framebuffer, 'reg', region)
    put(framebuffer, 'width', (str(width),), 'u')
    put(framebuffer, 'height', (str(height),), 'u')
    put(framebuffer, 'stride', (str(stride),), 'u')
    put(framebuffer, 'format', ('a8r8g8b8',), 's')
    if seed_android:
        # QEMU's externally supplied DT starts without its automatically generated seeds.
        # The scratch-only DT gets fresh entropy before each Android boot.
        put('/chosen', 'rng-seed', tuple(f'{byte:02x}' for byte in os.urandom(64)), 'bx')
        put('/chosen', 'kaslr-seed', tuple(f'{byte:02x}' for byte in os.urandom(8)), 'bx')


def scanout_ppm(data, width=WIDTH, height=HEIGHT, stride=STRIDE):
    if len(data) != height * stride:
        raise ValueError(f'Expected {height * stride} captured framebuffer bytes')
    rgb = bytearray(width * height * 3)
    for y in range(height):
        start = stride * y
        row = data[start:start + width * 4]
        rgb_start = width * 3 * y
        rgb_end = rgb_start + width * 3
        for channel, index in enumerate((2, 1, 0)):
            rgb[rgb_start + channel:rgb_end:3] = row[index::4]
    return f'P6\n{width} {height}\n255\n'.encode() + rgb


def make_initrd(path, probe_path=HERE / 'probe', probe_sha=PROBE_SHA, kernel=KERNEL, kernel_sha=KERNEL_SHA):
    probe = probe_path.read_bytes()
    if sha(probe) != probe_sha or sha(PANEL_SOURCE.read_bytes()) != PANEL_SHA or sha(kernel.read_bytes()) != kernel_sha:
        raise ValueError('The diagnostic inputs no longer match their recorded hashes')
    entries = []

    def add(name, mode, data=b'', major=0, minor=0):
        fields = (len(entries) + 1, mode, 0, 0, 2 if stat.S_ISDIR(mode) else 1, 0,
                  len(data), 0, 0, major, minor, len(name) + 1, 0)
        entries.append(Entry(name, fields, data))

    for name in ('dev', 'proc', 'sys'):
        add(name, stat.S_IFDIR | 0o755)
    add('dev/console', stat.S_IFCHR | 0o600, major=5, minor=1)
    add('init', stat.S_IFREG | 0o755, probe)
    raw = pack_newc(entries)
    if parse_newc(raw) != entries:
        raise ValueError('Invalid probe initramfs')
    path.write_bytes(gzip.compress(raw, mtime=0))


def verify_frame(data):
    if len(data) != FRAME_BYTES:
        raise ValueError(f'Expected {FRAME_BYTES} captured framebuffer bytes')

    def expected(x, y):
        if x < 25 or x >= WIDTH - 25 or y < 25 or y >= HEIGHT - 25:
            return 0x8400FF
        diagonal = y * WIDTH // HEIGHT
        if abs(x - diagonal) < 35 or abs(x + diagonal - (WIDTH - 1)) < 35:
            return 0xFFFFFF
        return 0xFF6900 if y < HEIGHT // 2 else 0x00E5E5

    words = memoryview(data).cast('I')
    pitch = STRIDE // 4
    bad = 0
    padding_nonzero = 0
    first_difference = None
    for y in range(HEIGHT):
        start = y * pitch
        padding_nonzero += sum(word != 0 for word in words[start + WIDTH:start + pitch])
        for x, word in enumerate(words[start:start + WIDTH]):
            color = word & 0xffffff
            want = expected(x, y)
            if color != want:
                bad += 1
                if first_difference is None:
                    first_difference = [x, y, f'{color:06x}', f'{want:06x}']
    report = {'width': WIDTH, 'height': HEIGHT, 'stride': STRIDE, 'physical_base': hex(FRONTBUFFER),
              'rgb_different_pixels': bad, 'nonzero_padding_words': padding_nonzero,
              'first_difference': first_difference, 'raw_sha256': sha(data)}
    return report, scanout_ppm(data)


def run_vm(scratch, destination, *, kernel=KERNEL, kernel_sha=KERNEL_SHA,
           probe=HERE / 'probe', probe_sha=PROBE_SHA, takeover=False, recovery_selectors=False):
    sys.path.insert(0, str(ROOT / 'graphics-vm-closure-audit-01/kms-probe-02'))
    from run_qemu import exchange

    path = {name: scratch / name for name in ('board.dtb', 'initramfs.cpio.gz', 'guest.log', 'qemu.log', 'qmp.sock',
                                             'scanout.raw')}
    make_fdt(path['board.dtb'])
    make_initrd(path['initramfs.cpio.gz'], probe, probe_sha, kernel, kernel_sha)
    args = qemu_base(MACHINE, kernel) + ['-S', '-serial', f"file:{path['guest.log']}", '-qmp',
                                f"unix:{path['qmp.sock']},server=on,wait=off", '-dtb', str(path['board.dtb']),
                                '-initrd', str(path['initramfs.cpio.gz']), '-append',
                                'rdinit=/init console=ttyAMA0 printk.time=0 loglevel=4 bloodrose.vm=simpledrm-panel']
    if takeover:
        args[-1] = args[-1].replace('loglevel=4', 'loglevel=7') + ' cph2205.display_takeover=1'
    if recovery_selectors:
        args[-1] += ' cph2205.recovery=1 cph2205.lkfb=1'
    result = {'scope': 'Isolated simpledrm on QEMU; no disks, network, VirtIO GPU or physical endpoint',
              'kernel_sha256': kernel_sha, 'probe_sha256': probe_sha, 'passed': False}
    deadline = time.monotonic() + LIMIT_SECONDS
    try:
        with path['qemu.log'].open('xb') as log, subprocess.Popen(args, stdout=log, stderr=subprocess.STDOUT) as vm:
            try:
                with closing(socket.socket(socket.AF_UNIX)) as connection:
                    connection.settimeout(3)
                    while True:
                        try:
                            connection.connect(str(path['qmp.sock']))
                            break
                        except (FileNotFoundError, ConnectionRefusedError):
                            if vm.poll() is not None or time.monotonic() >= deadline:
                                raise RuntimeError('QMP socket unavailable')
                            time.sleep(0.1)
                    with connection.makefile('rwb') as channel:
                        if 'QMP' not in json.loads(channel.readline(65536)):
                            raise RuntimeError('Invalid QMP greeting')

                        def qmp(name, ident, arguments=None):
                            reply = exchange(channel, name, ident, arguments)
                            if 'return' not in reply:
                                raise RuntimeError(f'{name}: {reply.get("error", reply)}')
                            return reply['return']

                        qmp('qmp_capabilities', 1)
                        if qmp('query-named-block-nodes', 2) != []:
                            raise RuntimeError('Frame probe unexpectedly has a block backend')
                        qmp('cont', 3)
                        while time.monotonic() < deadline:
                            guest = path['guest.log'].read_bytes() if path['guest.log'].exists() else b''
                            if b'"phase":"vm-display-ready"' in guest and 'framebuffer' not in result:
                                qmp('pmemsave', 4, {'val': FRONTBUFFER, 'size': FRAME_BYTES,
                                                   'filename': str(path['scanout.raw'])})
                                report, ppm = verify_frame(path['scanout.raw'].read_bytes())
                                result['framebuffer'] = report
                                (destination / 'scanout.ppm').write_bytes(ppm)
                            if vm.poll() is not None:
                                break
                            time.sleep(0.1)
                        result['guest_shutdown'] = vm.poll() == 0
                        result['probe_and_cleanup'] = b'"phase":"vm-final","passed":true,"cleanup_passed":true' in guest
                        frame = result.get('framebuffer')
                        result['passed'] = (result['guest_shutdown'] and result['probe_and_cleanup'] and
                                            bool(frame) and frame['rgb_different_pixels'] == 0 and
                                            frame['nonzero_padding_words'] == 0)
            finally:
                if vm.poll() is None:
                    vm.terminate()
                    try:
                        vm.wait(timeout=3)
                    except subprocess.TimeoutExpired:
                        vm.kill()
                        vm.wait()
    finally:
        for name in ('board.dtb', 'initramfs.cpio.gz', 'guest.log', 'qemu.log', 'scanout.raw'):
            if path[name].is_file():
                shutil.copyfile(path[name], destination / name)
        (destination / 'verification.json').write_text(json.dumps(result, indent=2) + '\n', encoding='utf-8')
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('name', help='Fresh output name beneath this probe directory')
    name = parser.parse_args().name
    if os.geteuid() == 0 or sys.byteorder != 'little' or not re.fullmatch(r'[a-z][a-z0-9-]{1,48}', name):
        parser.error('Use an unprivileged little-endian WSL user and a fresh alphanumeric output name')
    destination = HERE / name
    destination.mkdir()
    with tempfile.TemporaryDirectory(prefix='bloodrose-simpledrm-') as temporary:
        result = run_vm(Path(temporary), destination)
    print(json.dumps(result, indent=2))
    return 0 if result['passed'] else 1


if __name__ == '__main__':
    sys.exit(main())
