"""Offline build of #31e. Verify the entire #31d before changing the diagnostic."""
import sys, json, subprocess
from pathlib import Path
from unittest.mock import patch
from hashlib import sha256
HERE=Path(__file__).resolve().parent
OUT=HERE/'launcher-01'
MANUAL=HERE.parent/'physical-ui-manual-31d'
OLD_SHA='344541cffd260873298570ceb56679cfc35d0e66afbcb1a02a95af7c420c1ae0'
OLD_ELF='9596ad79e7f79da488511ade16919eb01090d4d48b856a22f2c9cc5be41c03c2'
FLAGS='bfbaa90daa4e15f668e00a26e4c75cc78235e889a376bcce2e091146e2400d77'
WAIT='8f98e920dda1eb7094381cc797fc7ff0b27914b44dc7ef90c493009f037e6171'
DELTA='a701c9a35404830a6b74830235b26d3b67413bcc25814431374361aff1afdf36'

def pin(f,s):
    if f.resolve(strict=True)!=f or sha256(f.read_bytes()).hexdigest()!=s:
        raise ValueError('Changed file '+str(f))
for name,s in [('screen_flags.py',FLAGS),('source_delta.py',DELTA),('screen_wait.h',WAIT)]:
    pin(HERE/name,s)
pin(MANUAL/'build_manual.py','3f245bc74937e4c170a52886a8f8304d9b48cf3df7cfa4573ffc4db0b209084a')
import screen_flags as flags
import source_delta as delta
sys.path.insert(1,str(MANUAL))
import build_manual as parent
from build_manual import base,manual
from source_delta import need,digest

def inputs():
    data=parent.inputs()
    with patch.multiple(base, OUT=parent.OUT, HERE=parent.HERE, inputs=lambda:data,
                        report_for=parent.manual_report, check_elf=parent.manual_check):
        need(base.verify(parent.OUT,data)==(OLD_SHA,OLD_ELF,2287536),'Unexpected #31d')
    return (*data[:-1],delta.changed(data[-1]))

def check_elf(elf,ctrl,volumes):
    raw=elf.read_bytes()
    meta=subprocess.check_output(['readelf','-Whl',elf],text=True)
    need(raw[:6]==b'\x7fELF\x02\x01' and len(raw)<4194304 and 'AArch64' in meta and
         'DYNAMIC' not in meta and 'INTERP' not in meta and base.prev.WITNESS in raw and
         base.parent.NEW in raw and manual.MARK in raw and flags.service() in raw and
         not any(s in raw for s in (b'physical-observation-deadline',b'physical-supervisor-clock',b'cmd input ',
                b'service uncrypt',b'service setup-bcb',b'cmd battery ',b'BRDISPLAY/2 BEGIN kernel=29',
                b'BRINPUT/1',b'br-input-report',ctrl['policy_sha256'].encode())), 'Observer ELF')
    need(all(t.encode() in raw for t in ['physical-staging','physical-post-transfer-guard',
              'physical-runtime-returned','physical-ram-batch-rejected','physical-preflight-or-disk-inventory',
              'BRDISPLAY/2 BEGIN kernel=31\n','ft3518=','BRINPUT/2 unavailable\n','BRTCH/2 unavailable\n',
              'BRCAD/1 BEGIN','vendor/usr','vendor/overlay','physical-target-rejected','client32.so','client64.so',
              'system/lib/libgui.so','system/lib64/libgui.so','start zygote','start ueventd','/br-volatile/user',
              base.POLICY_SHA,base.BUNDLE,*(v.sha for v in volumes)]),'Missing witnesses')
    return raw

def report_for(ctrl,src,raw):
    control=parent.manual_report(ctrl,src,raw)
    return control | dict(scope='CPH2205 #31e. Manual observation, two non-interactive Android window samples.',
        immediate_parent_sha256=OLD_SHA, immediate_parent_binary_sha256=OLD_ELF,
        diagnostic_changed_sources=sorted(delta.PINS),flags_sha256=FLAGS,screen_wait_sha256=WAIT,
        screen_delta_sha256=DELTA, input_report_source_sha256=digest(delta.record()),
        display_report=control['display_report']|dict(input_protocol='BRINPUT/2'),
        second_sample='after setup_complete or bounded fallback',
        diagnostic_max_after_barrier_ms=360000, captures_coordinates=False,
        captures_screenshots=False, host_to_guest_command_channel=False)

def main():
    need(sys.argv[1:] in ([],['--verify']), 'Only build or --verify')
    data=inputs()
    with patch.multiple(base, OUT=OUT, HERE=HERE, inputs=lambda:data, report_for=report_for,check_elf=check_elf):
        result=base.verify(OUT,data) if len(sys.argv)>1 else base.build()
    print('compile',result[0],'ELF',result[1],'bytes',result[2],flush=True)
if __name__=='__main__':
    main()
