"""Build #31d offline, retaining #31c kernel, Android volumes and staging guards."""
from pathlib import Path
from hashlib import sha256
from unittest.mock import patch
import sys

HERE = Path(__file__).resolve().parent
CTRL = HERE.parent/'physical-ui-route-31c'
OUT = HERE/'launcher-01'
CONTROL_RECEIPT = '4cc5e6e6db0dfb8051c77f70204febf9618082c71b54b5cc348d04c63da74f10'
CONTROL_ELF = '737ccb0b66385ffd204b781c318b0c9196950ae77ba0670e7afeedc879cab75f'
SOURCE_SHA = '53a072c69f1a59a486038d27331cc80147cd83115c11d44200979e7d769f63e9'

def pin(f,h):
    if f.resolve(strict=True) != f or sha256(f.read_bytes()).hexdigest() != h:
        raise ValueError('Changed '+str(f))
pin(CTRL/'build_ui31.py','0e933792ac6280e4400f41e5844c1d33448ae144e628eb8bf7604fd6b96e76a9')
pin(HERE/'manual_mode.py',SOURCE_SHA)
import manual_mode as manual
sys.path.insert(0,str(CTRL))
import build_ui31 as base

normal_report = base.report_for
normal_check = base.check_elf

def manual_report(ctrl, src, raw):
    return normal_report(ctrl,src,raw) | dict(
        scope='CPH2205 #31d manual observation, no duration limit after staging',
        immediate_parent_sha256=CONTROL_RECEIPT, immediate_parent_binary_sha256=CONTROL_ELF,
        manual_source_sha256=SOURCE_SHA, manual_exit=True, observation_deadline_s=None,
        staging_limit_s=240, handoff_guard_s=40, runtime_exit_returns_to_coloros=True,
        return_after_telemetry=False, host_requested_reset=False,
        manual_changed_sources=sorted(manual.PINS))

def manual_check(elf,ctrl,volumes):
    raw=normal_check(elf,ctrl,volumes)
    manual.need(all(tok in raw for tok in (manual.MARK,b'physical-staging',b'physical-post-transfer-guard',
                b'physical-runtime-returned',b'physical-ram-batch-rejected',b'physical-preflight-or-disk-inventory'))
                and not any(tok in raw for tok in (b'physical-observation-deadline',b'physical-supervisor-clock')),
                'Inconsistent runtime mode')
    return raw

def inputs():
    original = base.inputs()
    manual.need(base.OUT==CTRL/'launcher-01' and base.verify(base.OUT, original)==
                (CONTROL_RECEIPT,CONTROL_ELF,2293432), 'Changed #31c')
    modified = manual.manual_sources(original[-1])
    manual.need({k for k,v in modified.items() if v != original[-1][k]}==set(manual.PINS), 'Source scope')
    return (*original[:-1],modified)

def main():
    manual.need(sys.argv[1:] in ([],['--verify']), 'Only --verify or build')
    data = inputs()
    with patch.multiple(base, OUT=OUT, HERE=HERE, inputs=lambda:data, report_for=manual_report, check_elf=manual_check):
        result = base.verify(OUT,data) if len(sys.argv)>1 else base.build()
    print('compile',result[0],'ELF',result[1],'bytes',result[2],flush=True)
if __name__=='__main__':
    main()
