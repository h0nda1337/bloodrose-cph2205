"""Host sender for the diagnostic recovery volume batch."""

import argparse
from contextlib import ExitStack
import importlib.util
import json
from pathlib import Path
import re
import sys
import time

from volumes import ROOT, VOLUMES, bundle_digest, validate_stream


COMMAND = b'EROVOLUMES\n'
RESULT = re.compile(rb'BRVOL/1 RESULT ok=([01]) stage=([a-z]+) errno=(\d+) verified=(\d+) '
                    rb'mounted=(\d+) cleanup=([01])\n')


def read_line(connection, deadline):
    line = bytearray()
    while time.monotonic() < deadline and len(line) < 192:
        value = connection.read(1)
        line.extend(value)
        if value == b'\n':
            return bytes(line)
    raise TimeoutError('USB batch exceeded the response deadline or the line limit')


def write_exact(connection, data, deadline):
    data = memoryview(data)
    while data:
        if time.monotonic() >= deadline:
            raise TimeoutError('USB batch upload exceeded the deadline')
        sent = connection.write(data)
        if not sent or sent > len(data):
            raise OSError('USB batch write did not make valid progress')
        data = data[sent:]


def send_batch(connection, volumes, inputs, seconds=200):
    """Upload already checked inputs to a single selected transport."""
    digest = bundle_digest(volumes)
    start = time.monotonic()
    end = start + seconds
    total_size = sum(v.size for v in volumes)

    def require_line(expected, deadline):
        actual = read_line(connection, deadline)
        if actual != expected:
            raise RuntimeError(f'Unexpected recovery response: {actual!r}')

    write_exact(connection, COMMAND, end)
    require_line(f'BRVOL/1 READY {digest} {len(volumes)} {total_size}\n'.encode(), min(end, start + 8))
    for index, (volume, stream) in enumerate(zip(volumes, inputs, strict=True)):
        require_line(f'BRVOL/1 WANT {index} {volume.name} {volume.size} {volume.sha}\n'.encode(), end)
        remaining = volume.size
        while remaining:
            chunk = stream.read(min(remaining, 128 * 1024))
            if not chunk:
                raise IOError(f'{volume.name}: checked input ended during upload')
            write_exact(connection, chunk, end)
            remaining -= len(chunk)
    write_exact(connection, f'BRVOL/1 COMMIT {digest}\n'.encode(), end)
    raw = read_line(connection, end)
    reply = RESULT.fullmatch(raw)
    if not reply:
        raise RuntimeError(f'Invalid recovery batch status: {raw!r}')
    status = {
        'result_line': raw.decode().strip(), 'wire_digest': digest, 'host_ms': round((time.monotonic() - start) * 1000),
        'verified': int(reply[4]), 'mounted': int(reply[5]), 'cleanup': reply[6] == b'1',
    }
    passed = reply[1] == b'1' and reply[2] == b'completed' and reply[3] == b'0' and status['cleanup']
    status['passed'] = passed and status['verified'] == status['mounted'] == len(volumes)
    return status


def open_checked(stack, volumes):
    inputs = []
    for volume in volumes:
        stream = stack.enter_context(volume.path.open('rb'))
        validate_stream(volume, stream)
        inputs.append(stream)
    return inputs


def capture(preflight, evidence):
    import serial
    from serial.tools import list_ports

    sys.dont_write_bytecode = True
    sys.path.insert(0, str(ROOT / 'probe-source'))
    from receive_diagnostic import matching_port

    inspector_file = ROOT / 'probe-source-v4-kernel9-hmi04/inspect_raw_reply.py'
    spec = importlib.util.spec_from_file_location('bundle_preflight', inspector_file)
    inspector = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(inspector)
    inspector.validate_host_preflight(preflight.read_bytes())
    with ExitStack() as stack:
        inputs = open_checked(stack, VOLUMES)
        waiting_until = time.monotonic() + 95
        while time.monotonic() < waiting_until:
            port = matching_port(list_ports.comports())
            if port:
                break
            time.sleep(0.5)
        else:
            raise TimeoutError('The dedicated diagnostic gadget did not appear')
        with serial.Serial(port.device, 115200, timeout=0.15, write_timeout=3) as connection:
            connection.reset_input_buffer()
            status = send_batch(connection, VOLUMES, inputs)
    with evidence.open('x', encoding='utf-8') as record:
        json.dump(status, record, indent=2)
        record.write('\n')
    print(status['result_line'])
    return status['passed']


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--host-preflight', type=Path, required=True)
    parser.add_argument('--evidence', type=Path, required=True)
    args = parser.parse_args()
    if args.evidence.exists() or not args.evidence.resolve().is_relative_to(ROOT):
        parser.error('Use a fresh evidence file inside BloodRose')
    raise SystemExit(0 if capture(args.host_preflight, args.evidence) else 1)


if __name__ == '__main__':
    main()
