"""Offline replay of the #31c AWK filter on VM #93. Never contacts a phone."""
import json
import re
from hashlib import sha256
from pathlib import Path
from test_route import check

HERE = Path(__file__).resolve().parent
VM_LOG = HERE.parent / "recovery-volume-bundle-01/handoff/ram14/framework-advance-01/candidate-93-ram-window-route-smp" / "guest-console.log"
LOG_SHA = "204fc9d601cde99caeb30f1d062575a430b23e8e0e106a8e7bc37dc0ca33ba8e"


def replay(text):
    lines = text.splitlines()
    entries = [line for line in lines if 'WelcomeActivity' in line and 'inputConfig=' in line]
    windows = [line for line in entries if 'ActivityRecordInputSink' not in line and 'Letterbox_' not in line]
    sinks = [line for line in entries if 'ActivityRecordInputSink' in line]
    original = check(text)
    without_sink = check('\n'.join(line for line in lines if 'ActivityRecordInputSink' not in line))
    app_only = check('\n'.join(windows))
    sink_only = check('\n'.join(sinks))
    if not (len(sinks) == 1 and 'NO_INPUT_CHANNEL' in sinks[0]
            and windows and all('inputConfig=0x0,' in row for row in windows)
            and {'focus_welcome', 'welcome_touchable_region', 'dispatch_enabled'} <= without_sink
            and 'welcome_blocked' not in app_only and 'welcome_blocked' in sink_only
            and original == without_sink | {'welcome_blocked'} and 'welcome_blocked' not in without_sink):
        raise ValueError('VM #93 does not reproduce the expected auxiliary sink attribution')
    return dict(app_windows=len(windows), auxiliary_sinks=len(sinks),
                original=sorted(original), without_input_sink=sorted(without_sink),
                blocked_by_app_window='welcome_blocked' in app_only)


def verify():
    raw = VM_LOG.read_bytes()
    if sha256(raw).hexdigest() != LOG_SHA:
        raise ValueError('Unexpected VM console')
    parts = re.findall(r'BR_VM_INPUT_REPORT(.*?)BR_VM_INPUT_END', raw.decode(errors='replace'), re.S)
    reports = [replay(txt) for txt in parts]
    if [item['app_windows'] for item in reports] != [1, 2]:
        raise ValueError('Expected welcome and chooser reports')
    for flag in ('NOT_TOUCHABLE', 'NOT_VISIBLE', 'DROP_INPUT', 'PAUSE_DISPATCHING', 'NO_INPUT_CHANNEL'):
        if 'welcome_blocked' not in check("  1: name='WelcomeActivity', inputConfig=" + flag + '\n'):
            raise ValueError('Missed application flag ' + flag)
    return dict(vm_only=True, log_sha256=LOG_SHA, reports=reports, blocking_controls=5)


if __name__ == '__main__':
    result = verify()
    out = HERE / 'route-flags-vm93.json'
    if out.exists():
        if json.loads(out.read_bytes()) != result:
            raise ValueError('Saved result differs')
    else:
        with out.open('x', encoding='utf8') as f:
            json.dump(result, f, indent=2)
            f.write('\n')
    print(result)
