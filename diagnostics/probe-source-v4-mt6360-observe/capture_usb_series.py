"""Bounded private USB capture; fixed READ and BOOTLOADER commands only."""
import argparse
import datetime as dt
import json
import importlib.util
from pathlib import Path
import sys
import time
import serial
from serial.tools import list_ports

import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from bloodrose_identity import required_identity

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'probe-source'))
from receive_diagnostic import matching_port
_crc_spec = importlib.util.spec_from_file_location('bloodrose_crc_strict_capture_inspector', Path(__file__).resolve().parent / 'inspect_raw_reply.py')
_crc_inspector = importlib.util.module_from_spec(_crc_spec)
_crc_spec.loader.exec_module(_crc_inspector)
inspect = _crc_inspector.inspect

parser = argparse.ArgumentParser()
parser.add_argument('--private-dir', type=Path, required=True)
parser.add_argument('--host-preflight', type=Path, required=True)
parser.add_argument('--rounds', type=int, default=3)
parser.add_argument('--interval-seconds', type=int, default=10)
args = parser.parse_args()
required_identity(allow_test=False)  # Reject host fixtures before USB enumeration.
if args.private_dir.exists() or not 1 <= args.rounds <= 3 or not 0 <= args.interval_seconds <= 10:
    parser.error('Fresh capture directory and bounded rounds/interval required')
preflight_raw = args.host_preflight.read_bytes()
preflight = json.loads(preflight_raw.decode('utf-8-sig'))
observed = dt.datetime.strptime(preflight['observed_utc'], '%Y-%m-%dT%H:%M:%SZ').replace(tzinfo=dt.timezone.utc)
age = (dt.datetime.now(dt.timezone.utc) - observed).total_seconds()
if (preflight['model'] != 'CPH2205' or preflight['serial'] != required_identity(allow_test=True)["serial"]
        or preflight['normal_boot_completed'] != 1 or not 20 <= preflight['battery_percent'] <= 100
        or not 0 <= age <= 120):
    raise SystemExit('Host preflight identity, battery or freshness failed')
args.private_dir.mkdir(parents=True)
state = {'host_preflight': preflight, 'runtime_battery_percent': None,
         'phase': 'waiting_for_dedicated_gadget', 'snapshots': []}
def save():
    (args.private_dir / 'capture.json').write_text(json.dumps(state, indent=2), encoding='utf-8')
save()
start = time.monotonic()
try:
    while time.monotonic() - start < 120:
        port = matching_port(list_ports.comports())
        if port:
            break
        time.sleep(0.5)
    else:
        raise RuntimeError('Dedicated diagnostic gadget did not appear')
    with serial.Serial(port.device, 115200, timeout=0.2, write_timeout=5) as connection:
        try:
            connection.set_buffer_size(rx_size=4 * 1024**2, tx_size=65536)
        except (AttributeError, serial.SerialException):
            pass
        connection.reset_input_buffer()
        state['phase'] = 'capturing'
        for index in range(args.rounds):
            data = bytearray()
            raw_path = args.private_dir / f'raw-{index + 1:02d}.bin'
            connection.write(b'READ\n')
            deadline = time.monotonic() + 20
            try:
                while time.monotonic() < deadline and len(data) < 10 * 1024**2:
                    chunk = connection.read(65536)
                    if chunk:
                        data.extend(chunk)
                        if data.endswith(b'OPPO-DIAG/1 END\n'):
                            break
            finally:
                raw_path.write_bytes(data)
            report, payloads = inspect(bytes(data), preflight_raw, raw_path.stat().st_mtime)
            state['snapshots'].append({'raw_file': raw_path.name, 'bytes': len(data),
                'raw_sha256': report['raw_sha256'], 'framing_status': report['status'],
                'observe_child_label_verified': report.get('observe_child_label_verified', False),
                'cached_observation_successful': report.get('mt6360_cached_observation', {}).get('successful_cached_observation', False),
                'seconds_since_capture_start': round(time.monotonic() - start, 3),
                'captured_utc': dt.datetime.now(dt.timezone.utc).isoformat()})
            save()
            if report.get('trailing_bytes') or report['status'] not in (
                    'strict_frame_complete', 'strict_frame_complete_invalid_battery'):
                raise RuntimeError('Snapshot framing incomplete; raw bytes preserved')
            if report.get('runtime_battery_percent') is None:
                if payloads.get('battery.txt') != b'unavailable\n' or not report.get('host_preflight_embedded_match') or not report.get('host_battery_used'):
                    raise RuntimeError('Unavailable battery is not tied to the validated host preflight')
                state['battery_source'] = 'host_coloros_preflight; runtime unavailable'
            else:
                state['runtime_battery_percent'] = report['runtime_battery_percent']
                state['battery_source'] = 'runtime'
            save()
            print(f'Snapshot {index + 1}: {len(data)} bytes, complete framing', flush=True)
            if index + 1 < args.rounds:
                time.sleep(args.interval_seconds)
        state['return_bootloader_bytes_sent'] = connection.write(b'BOOTLOADER\n')
        state['phase'] = 'capture_complete_bootloader_requested'
        save()
    print(json.dumps({'phase': state['phase'], 'snapshots': len(state['snapshots'])}), flush=True)
except BaseException as error:
    state.update(phase='needs_attention', error=str(error))
    save()
    raise
