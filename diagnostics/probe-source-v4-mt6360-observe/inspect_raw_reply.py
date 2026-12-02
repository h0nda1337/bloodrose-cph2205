"""Offline strict OPPO-DIAG/1 inspection with explicit host-preflight battery provenance.

Reuses the v1 bounded framing parser without changing its source. Host ColorOS
preflight is accepted for exactly 'unavailable\n', never for a low or malformed
runtime reading. This inspector opens saved local files only, not USB devices.
"""
import argparse
from datetime import datetime, timezone
import hashlib
import importlib.util
import json
from pathlib import Path
import re
import sys

import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from bloodrose_identity import required_identity

SOURCE_DIR = Path(__file__).resolve().parent
LEGACY_PATH = SOURCE_DIR.parent / "probe-source" / "inspect_raw_reply.py"
SPEC = importlib.util.spec_from_file_location("bloodrose_v1_strict_inspector", LEGACY_PATH)
if SPEC is None or SPEC.loader is None:
    raise RuntimeError("Cannot load the unchanged v1 framing parser")
V1 = importlib.util.module_from_spec(SPEC)
_previous_dont_write_bytecode = sys.dont_write_bytecode
try:
    sys.dont_write_bytecode = True
    SPEC.loader.exec_module(V1)
finally:
    sys.dont_write_bytecode = _previous_dont_write_bytecode

MAX_RAW = V1.MAX_RAW
MAX_HOST_PREFLIGHT = 4096
PREFLIGHT_MAGIC = b"BLOODROSE_HOST_PREFLIGHT_V1"
PREFLIGHT_SECTION_NAME = b"--- /host-preflight.txt ---"
PREFLIGHT_SECTION_HEADER = PREFLIGHT_SECTION_NAME + b"\n"
EXPECTED_KEYS = {"model", "serial", "normal_boot_completed", "battery_percent", "observed_utc"}
EXPECTED_MODEL = "CPH2205"
EXPECTED_SERIAL = required_identity(allow_test=True)["serial"]


def read_bounded(path, limit):
    with Path(path).open("rb") as stream:
        data = stream.read(limit + 1)
    if len(data) > limit:
        raise ValueError(f"{path} exceeds the {limit}-byte input bound")
    return data


def no_duplicate_keys(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"Duplicate host-preflight JSON key: {key}")
        result[key] = value
    return result



OBS_MARKER_LINE = b'BLOODROSE_MT6360_SYSFS_V1 scope=readonly native probe-cached observation; no userspace I2C or rail operations'
OBS_PROFILE = 'BLOODROSE_MT6360_OBSERVE_V1'
OBS_NUMERIC = {'child_pid', 'start_monotonic_ms', 'end_monotonic_ms', 'duration_ms',
               'cpu_user_usec', 'cpu_system_usec', 'exit_status', 'signal', 'fork_errno',
               'parent_kill_signal', 'parent_kill_result', 'parent_kill_errno', 'adapter',
               'providers', 'read_transactions', 'valid_ops_mask', 'denied_writes', 'denied_changes',
               'ldo3_nominal_microvolts', 'ldo5_nominal_microvolts'}
OBS_RANGES_3 = [(1200000, 0, 9, 10000), (1300000, 10, 16, 0), (1310000, 17, 25, 10000), (1400000, 26, 31, 0), (1500000, 32, 41, 10000), (1600000, 42, 47, 0), (1700000, 48, 57, 10000), (1800000, 58, 64, 0), (1810000, 65, 73, 10000), (1900000, 74, 79, 0), (2000000, 80, 89, 10000), (2100000, 90, 96, 0), (2110000, 97, 105, 10000), (2200000, 106, 112, 0), (2210000, 113, 121, 10000), (2300000, 122, 127, 0), (2700000, 128, 137, 10000), (2800000, 138, 144, 0), (2810000, 145, 153, 10000), (2900000, 154, 160, 0), (2910000, 161, 169, 10000), (3000000, 170, 176, 0), (3010000, 177, 185, 10000), (3100000, 186, 192, 0), (3110000, 193, 201, 10000), (3200000, 202, 207, 0), (3300000, 208, 217, 10000), (3400000, 218, 224, 0), (3410000, 225, 233, 10000), (3500000, 234, 240, 0), (3510000, 241, 249, 10000), (3600000, 250, 255, 0)]
OBS_RANGES_5 = [(2700000, 0, 9, 10000), (2800000, 10, 16, 0), (2810000, 17, 25, 10000), (2900000, 26, 32, 0), (2910000, 33, 41, 10000), (3000000, 42, 48, 0), (3010000, 49, 57, 10000), (3100000, 58, 64, 0), (3110000, 65, 73, 10000), (3200000, 74, 79, 0), (3300000, 80, 89, 10000), (3400000, 90, 96, 0), (3410000, 97, 105, 10000), (3500000, 106, 112, 0), (3510000, 113, 121, 10000), (3600000, 122, 127, 0)]


def child_field_value(label, key, value):
    if label == 'mt6360_observe':
        return int(value) if key in OBS_NUMERIC and re.fullmatch(r'(?:0|-?[1-9][0-9]{0,18})', value) else value
    return int(value) if re.fullmatch(r'-?[0-9]{1,20}', value) else value


def nominal_setting(rail, selector):
    if rail == 5:
        selector &= 0x7f
    for uv, first, last, step in (OBS_RANGES_3 if rail == 3 else OBS_RANGES_5):
        if first <= selector <= last:
            return uv + (selector - first) * step
    return None


def observe_outcome(child, marker_verified=False):
    fields, errors = child.get('fields', {}), list(child.get('errors', []))
    def check(ok, reason):
        if not ok:
            errors.append(reason)
    check(marker_verified is True, 'Missing/duplicate native marker or wrong fourth-child label')
    check(type(fields.get('exit_status')) is int and fields['exit_status'] == 0, 'Observation child did not exit0')
    check(not any(key in fields for key in ('signal', 'skipped', 'fork_errno', 'status_unavailable')),
          'Observation child skipped, signaled, failed to fork or had unavailable status')
    check(fields.get('parent_kill_attempted') == 'no', 'Observation child killed or kill status missing')
    for key, wanted in [('profile', OBS_PROFILE), ('pmu_id', '0x53'), ('sample', 'probe-cached'),
                        ('irq', 'none'), ('auto_init', 'none'), ('input_supplies', 'unmanaged'), ('complete', 'yes')]:
        check(fields.get(key) == wanted, 'Wrong observation ' + key)
    for key, wanted in [('providers', 2), ('read_transactions', 5), ('valid_ops_mask', 0),
                        ('denied_writes', 0), ('denied_changes', 0)]:
        check(type(fields.get(key)) is int and fields[key] == wanted, 'Wrong observation ' + key)
    adapter = fields.get('adapter')
    check(type(adapter) is int and 0 <= adapter <= 255, 'Invalid observation adapter')
    raw = {}
    for key, length in [('ldo_04_07', 8), ('ldo_09', 2), ('ldo_0b', 2), ('ldo_0f', 2)]:
        value = fields.get(key)
        valid = isinstance(value, str) and re.fullmatch('[0-9a-f]{%d}' % length, value) is not None
        check(valid, 'Invalid canonical cached hex ' + key)
        if valid:
            raw[key] = bytes.fromhex(value)
    rails = []
    for rail in (3, 5):
        prefix = 'ldo%d_' % rail
        name = fields.get(prefix + 'class')
        check(isinstance(name, str) and re.fullmatch(r'regulator\.(?:0|[1-9][0-9]{0,8})', name) is not None,
              'Invalid regulator class name for LDO%d' % rail)
        nominal = fields.get(prefix + 'nominal_microvolts')
        expected_uv = None
        ctrl = None
        if rail == 3 and 'ldo_09' in raw:
            expected_uv = nominal_setting(rail, raw['ldo_09'][0])
        if rail == 5 and 'ldo_0f' in raw:
            expected_uv = nominal_setting(rail, raw['ldo_0f'][0])
        if rail == 3 and 'ldo_04_07' in raw:
            ctrl = raw['ldo_04_07'][1]
        if rail == 5 and 'ldo_0b' in raw:
            ctrl = raw['ldo_0b'][0]
        expected_state = None if ctrl is None else ('enabled' if ctrl & 4 else 'disabled')
        check(type(nominal) is int and expected_uv is not None and nominal == expected_uv,
              'Cached nominal setting differs from OEM selector for LDO%d' % rail)
        check(expected_state is not None and fields.get(prefix + 'state') == expected_state,
              'Cached class state differs from PG bit2 for LDO%d' % rail)
        rails.append({'ldo': rail, 'class': name, 'nominal_setting_microvolts': nominal,
                      'host_decoded_setting_microvolts': expected_uv, 'state': fields.get(prefix + 'state'),
                      'host_decoded_PG_state': expected_state,
                      'cached_software_enable_request': None if ctrl is None else bool(ctrl & 0x40),
                      'cached_actual_mode_bits': None if ctrl is None else ctrl & 3})
    check(fields.get('ldo3_class') != fields.get('ldo5_class'), 'Duplicate regulator class identity')
    metrics = {'child_pid', 'start_monotonic_ms', 'end_monotonic_ms', 'duration_ms', 'parent_kill_attempted',
               'rusage_available', 'cpu_user_usec', 'cpu_system_usec', 'exit_status'}
    allowed = metrics | {'adapter', 'profile', 'pmu_id', 'ldo_04_07', 'ldo_09', 'ldo_0b', 'ldo_0f',
                         'sample', 'providers', 'irq', 'read_transactions', 'valid_ops_mask', 'auto_init',
                         'input_supplies', 'denied_writes', 'denied_changes', 'complete'}
    allowed |= {'ldo%d_%s' % (rail, field) for rail in (3, 5)
                for field in ('class', 'nominal_microvolts', 'state')}
    check(not (set(fields) - allowed), 'Unknown or extra native-observation field')
    return {'successful_cached_observation': not errors, 'adapter_number': adapter,
            'profile': fields.get('profile'), 'cached_pmu_device_info': fields.get('pmu_id'),
            'native_probe_read_transactions': fields.get('read_transactions'),
            'userspace_I2C_transactions_performed_by_helper': 0,
            'rails': rails, 'errors': errors,
            'scope': 'Native probe-cached nominal settings and PG state; no fresh CRC read, electrical voltage, rail control, IRQ or SD validation'}


def validate_host_preflight(raw_json):
    if len(raw_json) > MAX_HOST_PREFLIGHT:
        raise ValueError("Host-preflight JSON exceeds its 4096-byte bound")
    try:
        data = json.loads(raw_json.decode("utf-8"), object_pairs_hook=no_duplicate_keys)
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise ValueError(f"Invalid UTF-8 host-preflight JSON: {error}") from error
    if type(data) is not dict or set(data) != EXPECTED_KEYS:
        raise ValueError("Host-preflight JSON must have exactly the five documented keys")
    if type(data["model"]) is not str or data["model"] != EXPECTED_MODEL:
        raise ValueError("Host-preflight model does not match CPH2205")
    if type(data["serial"]) is not str or data["serial"] != EXPECTED_SERIAL:
        raise ValueError("Host-preflight serial does not match the expected Oppo")
    if type(data["normal_boot_completed"]) is not int or data["normal_boot_completed"] != 1:
        raise ValueError("Host-preflight normal_boot_completed must be integer 1")
    level = data["battery_percent"]
    if type(level) is not int or not 20 <= level <= 100:
        raise ValueError("Host-preflight battery_percent must be an integer in 20..100")
    observed = data["observed_utc"]
    if type(observed) is not str or re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z", observed) is None:
        raise ValueError("Host-preflight observed_utc must use YYYY-MM-DDTHH:MM:SSZ")
    try:
        when = datetime.strptime(observed, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    except ValueError as error:
        raise ValueError("Host-preflight observed_utc is not a valid UTC calendar time") from error
    canonical = (
        "BLOODROSE_HOST_PREFLIGHT_V1\n"
        f"model={data['model']}\n"
        f"serial={data['serial']}\n"
        "normal_boot_completed=1\n"
        f"battery_percent={level}\n"
        f"observed_utc={observed}\n"
    ).encode("ascii")
    return data, canonical, when


def embedded_host_preflight(received_report, canonical):
    """Locate the one exact block emitted by append_kernel_evidence().

    The collector writes a source heading, the canonical file bytes, then uname
    and other runtime evidence. The host block is not a report suffix.
    """
    if received_report.count(PREFLIGHT_SECTION_NAME) != 1:
        return None, "Missing or duplicate host-preflight source heading"
    if received_report.count(PREFLIGHT_MAGIC) != 1:
        return None, "Missing or duplicate host-preflight version marker"
    section_start = received_report.find(PREFLIGHT_SECTION_HEADER)
    if section_start < 0 or (section_start and received_report[section_start - 1:section_start] != b"\n"):
        return None, "Host-preflight source heading lacks its exact LF line boundary"
    block_start = section_start + len(PREFLIGHT_SECTION_HEADER)
    block_end = block_start + len(canonical)
    if received_report[block_start:block_end] != canonical:
        return None, "Embedded host-preflight bytes do not match the supplied JSON canonical text"
    after = received_report[block_end:]
    if not after:
        boundary = "report_end"
    elif re.match(rb"(?:uname=[^\r\n]*|urandom_character_device=(?:yes|no)|urandom_stat_errno=[0-9]{1,10})\n", after):
        # These are the fixed collector fields immediately after the file.
        boundary = "next_runtime_field"
    elif re.match(rb"\n?--- /[^\r\n]{1,128} ---\n", after):
        boundary = "next_runtime_section"
    else:
        return None, "Canonical host-preflight block lacks a recognized runtime/end boundary"
    return {"section_start_offset": section_start,
            "block_start_offset": block_start,
            "block_end_offset_exclusive": block_end,
            "end_boundary": boundary}, None


def inspect_frame(raw, host_preflight_json=None, raw_mtime=None):
    report, salvage = V1.inspect(raw)
    report.pop("battery_percent", None)  # Avoid an ambiguous mixed-source field.
    report.update(
        schema_version=4,
        parser="bloodrose_v4_host_preflight_and_child_metrics",
        inspection_scope="Offline framing and received-evidence validation only; no successful boot or physical phone identity claim",
        runtime_battery_percent=None,
        runtime_battery_status="not_received",
        host_battery_percent=None,
        host_battery_source=None,
        host_battery_observed_utc=None,
        battery_source=None,
        host_battery_used=False,
        host_preflight_supplied=host_preflight_json is not None,
        host_preflight_embedded_match=False,
        offline_age_enforced=False,
    )

    def evidence_failure(reason, **details):
        report.update(status="strict_frame_complete_invalid_battery",
                      failure={"reason": reason, **details})
        return report, salvage

    if report["status"] not in ("strict_frame_complete", "strict_frame_complete_invalid_battery"):
        return report, salvage
    # The v1 exact-boundary parser exposes a suffix for diagnostics. A v3
    # complete capture accepts a single complete response without extra bytes.
    if report.get("trailing_bytes", 0):
        report.update(status="failed", failure={"reason": "Unexpected bytes after the strict END boundary",
                                                "offset": report["consumed_bytes"],
                                                "trailing_bytes": report["trailing_bytes"]})
        return report, salvage

    host = None
    canonical = None
    observed_when = None
    if host_preflight_json is not None:
        report["host_preflight_input_sha256"] = hashlib.sha256(host_preflight_json).hexdigest()
        try:
            host, canonical, observed_when = validate_host_preflight(host_preflight_json)
        except ValueError as error:
            report["host_preflight_validation_error"] = str(error)
        else:
            report.update(host_battery_percent=host["battery_percent"],
                          host_battery_source="host_coloros_preflight",
                          host_battery_observed_utc=host["observed_utc"],
                          host_preflight_identity={"model": host["model"], "serial": host["serial"],
                                                   "normal_boot_completed": host["normal_boot_completed"]},
                          host_preflight_canonical_sha256=hashlib.sha256(canonical).hexdigest())

    received_report = salvage["bloodrose.txt"]
    report["received_bloodrose_report_bytes"] = len(received_report)
    if canonical is not None:
        block, error = embedded_host_preflight(received_report, canonical)
        report["host_preflight_embedded_match"] = block is not None
        if block is not None:
            # Retain evidence both before and after the embedded host block.
            kernel_report = (received_report[:block["section_start_offset"]]
                             + received_report[block["block_end_offset_exclusive"]:])
            report.update(host_preflight_embedded_block=block,
                          received_kernel_report_bytes=len(kernel_report),
                          received_kernel_report_sha256=hashlib.sha256(kernel_report).hexdigest(),
                          received_kernel_report_excludes="Host-preflight source heading and canonical host block only")
        else:
            report["host_preflight_embedded_error"] = error
    if raw_mtime is not None:
        mtime = datetime.fromtimestamp(raw_mtime, tz=timezone.utc)
        report["capture_file_mtime_utc"] = mtime.isoformat().replace("+00:00", "Z")
        report["capture_file_mtime_basis"] = "Host filesystem metadata; not a runtime capture clock or freshness proof"
        if observed_when is not None:
            report["capture_mtime_minus_host_preflight_seconds"] = (mtime - observed_when).total_seconds()

    battery = salvage["battery.txt"]
    report["battery_hex"] = battery.hex()
    if battery == b"unavailable\n":
        report["runtime_battery_status"] = "unavailable"
        if host is None:
            return evidence_failure("Unavailable runtime battery requires a valid actual --host-preflight JSON",
                                    host_preflight_validation_error=report.get("host_preflight_validation_error"))
        if not report["host_preflight_embedded_match"]:
            return evidence_failure("Unavailable runtime battery lacks the unique byte-exact host-preflight block at its source section boundary",
                                    embedded_error=report.get("host_preflight_embedded_error"))
        report.update(status="strict_frame_complete", battery_source="host_coloros_preflight",
                      host_battery_used=True)
        return report, salvage

    # Canonical runtime output is a decimal capacity followed by exactly one LF.
    # An existing host preflight never overrides a low/malformed runtime value.
    if re.fullmatch(rb"(?:[2-9][0-9]|100)\n", battery) is None:
        report["runtime_battery_status"] = "invalid"
        if re.fullmatch(rb"[0-9]{1,3}\n", battery):
            report["runtime_battery_percent"] = int(battery[:-1])
        return evidence_failure("Runtime battery is malformed or outside the accepted 20..100 range")
    report.update(status="strict_frame_complete", runtime_battery_status="available",
                  runtime_battery_percent=int(battery[:-1]), battery_source="runtime_recovery")
    # Explicitly supplied evidence must belong to this capture, even when its
    # battery is available. It is retained separately and never called runtime.
    if host_preflight_json is not None:
        if host is None:
            return evidence_failure("Supplied host-preflight JSON is invalid")
        if not report["host_preflight_embedded_match"]:
            return evidence_failure("Supplied host preflight does not match the received canonical source block",
                                    embedded_error=report.get("host_preflight_embedded_error"))
    return report, salvage


def inspect(raw, host_preflight_json=None, raw_mtime=None, build_manifest_json=None):
    report, salvage = inspect_frame(raw, host_preflight_json, raw_mtime)
    if report['status'] != 'strict_frame_complete':
        return report, salvage
    evidence = salvage['bloodrose.txt']
    report['v4_instrumentation_received'] = evidence.startswith(b'BloodRose RAM probe 4\n')
    if report['v4_instrumentation_received']:
        children = {}
        for label in ('linker_help', 'toybox_uname', 'bpf_probe', 'mt6360_observe'):
            fields, errors = {}, []
            for key, value in re.findall(rb'(?m)^' + label.encode() + rb'_([a-z][a-z0-9_]*)=([^\r\n]*)$', evidence):
                key, value = key.decode('ascii'), value.decode('ascii', 'backslashreplace')
                if key in fields:
                    errors.append('Duplicate child field: ' + key)
                fields[key] = child_field_value(label, key, value)
            if 'skipped' not in fields and 'fork_errno' not in fields:
                for key in ('child_pid', 'start_monotonic_ms', 'end_monotonic_ms', 'duration_ms',
                            'parent_kill_attempted', 'rusage_available'):
                    if key not in fields:
                        errors.append('Missing child field: ' + key)
                for key in ('child_pid', 'start_monotonic_ms', 'end_monotonic_ms', 'duration_ms'):
                    if not isinstance(fields.get(key), int) or fields[key] < (2 if key == 'child_pid' else 0):
                        errors.append('Invalid child numeric field: ' + key)
                for key in ('parent_kill_attempted', 'rusage_available'):
                    if fields.get(key) not in ('yes', 'no'):
                        errors.append('Invalid child flag: ' + key)
                if fields.get('rusage_available') == 'yes':
                    for key in ('cpu_user_usec', 'cpu_system_usec'):
                        if not isinstance(fields.get(key), int) or fields[key] < 0:
                            errors.append('Invalid CPU usage: ' + key)
                if all(isinstance(fields.get(key), int) for key in
                       ('start_monotonic_ms', 'end_monotonic_ms', 'duration_ms')):
                    if fields['duration_ms'] != fields['end_monotonic_ms'] - fields['start_monotonic_ms']:
                        errors.append('Child duration does not match monotonic interval')
                if fields.get('parent_kill_attempted') == 'yes':
                    for key in ('parent_kill_signal', 'parent_kill_result', 'parent_kill_errno'):
                        if not isinstance(fields.get(key), int):
                            errors.append('Missing parent kill outcome: ' + key)
            children[label] = {'fields': fields, 'errors': errors}
        report['child_execution'] = children
        report['observe_child_label_verified'] = bool(re.search(rb'(?m)^mt6360_observe_', evidence)) and not re.search(rb'(?m)^(?:i2c_crc|i2c_identity)_', evidence)
        report['observe_helper_marker_verified'] = len(re.findall(rb'(?m)^' + re.escape(OBS_MARKER_LINE) + rb'$', evidence)) == 1
        report['mt6360_cached_observation'] = observe_outcome(children['mt6360_observe'], marker_verified=report['observe_helper_marker_verified'] and report['observe_child_label_verified'])
        if not report['observe_child_label_verified']:
            report['status'] = 'strict_frame_complete_wrong_observe_child_label'
        report['child_instrumentation_valid'] = not any(child['errors'] for child in children.values())
        report['child_instrumentation_scope'] = 'PID1-observed timing and reaped-child CPU accounting; no signal cause attribution'
    report['kernel_manifest_supplied'] = build_manifest_json is not None
    report['physical_kernel_image_hash_verified'] = False
    if build_manifest_json is not None:
        try:
            manifest = json.loads(build_manifest_json.decode('utf-8'), object_pairs_hook=no_duplicate_keys)
            kernel = manifest['new_kernel']
            if manifest.get('schema_version') != 4 or kernel.get('builder_verification_accepted') is not True:
                raise ValueError('Expected a V4 package manifest with accepted new-kernel verification')
            reported = re.search(rb'(?m)^uname=Linux ([^ \r\n]+) ', evidence)
            release = reported[1].decode('ascii') if reported else None
            expected_banner = kernel['linux_banner']
            if not isinstance(expected_banner, str) or len(expected_banner) > 2048 or not expected_banner.endswith('\n'):
                raise ValueError('Expected a bounded complete Linux build banner')
            banner = re.search(rb'(?m)^--- /proc/version ---\n(Linux version [^\r\n]{1,2048}\n)(?=\n--- /proc/filesystems ---\n)', evidence)
            reported_banner = banner[1].decode('ascii') if banner and evidence.count(b'--- /proc/version ---\n') == 1 else None
            report.update(package_manifest_sha256=hashlib.sha256(build_manifest_json).hexdigest(),
                          expected_kernel_image_sha256=kernel['sha256'],
                          expected_kernel_release=kernel['release'], reported_kernel_release=release,
                          kernel_release_matches_manifest=release == kernel['release'],
                          expected_linux_banner=expected_banner, reported_linux_banner=reported_banner,
                          linux_banner_matches_manifest=reported_banner == expected_banner)
            if not report['kernel_release_matches_manifest']:
                report.update(status='strict_frame_complete_wrong_kernel_release')
            elif not report['linux_banner_matches_manifest']:
                report.update(status='strict_frame_complete_wrong_kernel_banner')
        except (ValueError, KeyError, TypeError, UnicodeDecodeError) as error:
            report.update(status='strict_frame_complete_invalid_kernel_manifest', kernel_manifest_error=str(error))
    return report, salvage


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("raw_reply", nargs="?", type=Path)
    parser.add_argument("--raw", dest="raw_option", type=Path)
    parser.add_argument("--private-dir", type=Path, required=True)
    parser.add_argument("--host-preflight", type=Path,
                        help="Actual host ColorOS preflight JSON; required to accept unavailable runtime battery")
    parser.add_argument('--build-manifest', type=Path,
                        help='Optional V4 build.json for expected rebuilt-kernel release/provenance association')
    args = parser.parse_args()
    if (args.raw_reply is None) == (args.raw_option is None):
        parser.error("Supply exactly one raw reply, either positional or with --raw")
    raw_path = args.raw_reply if args.raw_reply is not None else args.raw_option
    destination = args.private_dir.resolve()
    if destination.exists() or destination.is_relative_to(SOURCE_DIR) or destination.is_relative_to(LEGACY_PATH.parent):
        parser.error("Choose a fresh private directory outside probe-source and probe-source-v4")
    try:
        raw = read_bounded(raw_path, MAX_RAW)
        host_json = read_bounded(args.host_preflight, MAX_HOST_PREFLIGHT) if args.host_preflight else None
        raw_mtime = raw_path.stat().st_mtime
        package_json = read_bounded(args.build_manifest, 2 * 1024**2) if args.build_manifest else None
        report, salvage = inspect(raw, host_json, raw_mtime, package_json)
    except (OSError, ValueError) as error:
        parser.error(str(error))
    report["raw_source"] = str(raw_path.resolve())
    if args.host_preflight:
        report["host_preflight_input_source"] = str(args.host_preflight.resolve())
    if args.build_manifest:
        report['package_manifest_source'] = str(args.build_manifest.resolve())
    destination.mkdir(parents=True)
    for name, data in salvage.items():
        (destination / name).write_bytes(data)
    if host_json is not None:
        (destination / "host-preflight-input.json").write_bytes(host_json)
        try:
            _, canonical, _ = validate_host_preflight(host_json)
        except ValueError:
            pass
        else:
            (destination / "host-preflight.txt").write_bytes(canonical)
    (destination / "inspection.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=2))
    return 0 if report["status"] == "strict_frame_complete" else 1


if __name__ == "__main__":
    raise SystemExit(main())
