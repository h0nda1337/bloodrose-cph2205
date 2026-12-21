"""Exercise packaging and receiver using the old offline fixture and an in-memory trace."""
from datetime import datetime
from base64 import b64encode
import json
from hashlib import sha256
from pathlib import Path
import struct
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch
from zlib import crc32

HERE=Path(__file__).resolve().parent
ROOT=HERE.parent
sys.path.insert(0,str(ROOT/'drm-cpu-observer-01'))
from rehearse22 import (capture,prepare_run,fixture,stream,trailer,Replay,RAM_KERNELS)
from rehearse_opaque import (AndroidV2,inflate_ramdisk,parse_newc,read_pinned,PREFLIGHT,PREFLIGHT_SHA)
sys.path.insert(0,str(ROOT/'physical-ui-capacity-01'))
from ui_volumes import load_pins,bundle_digest

def check(tmp,name='ui-preview'):
    ctrl,old,oldram=fixture(tmp,'movie-sched',22)
    launcher,ch,manifest,mh,policy=prepare_run.profile(name)
    volumes=load_pins(manifest,mh,launcher/'compile.json',ch)
    compiled=json.loads(read_pinned(launcher/'compile.json',ch))
    folder=tmp/name
    folder.mkdir()
    raw=read_pinned(PREFLIGHT,PREFLIGHT_SHA)
    (folder/'preflight.json').write_bytes(raw)
    variant=prepare_run.pack(folder,name,utc=datetime.fromisoformat(json.loads(raw)['observed_utc']))
    build=json.loads(read_pinned(folder/'package/build.json',variant['build_sha256']))
    sections=AndroidV2(read_pinned(folder/'package/recovery.img',variant['candidate_sha256'])).components
    entries=parse_newc(inflate_ramdisk(sections['ramdisk']))
    newram={e.name:(e.fields[1],sha256(e.data).hexdigest()) for e in entries}
    assert old['kernel_build']==build['kernel_build']==22
    assert ctrl['kernel_sha256']==variant['kernel_sha256']==RAM_KERNELS[22].sha256
    assert build['stock_avb_properties_verified'] and build['dt_preserved'] and build['ramdisk_round_trip']
    assert build['init_sha256']==compiled['elf_sha256']==newram['init'][1]
    assert newram['fixtures/policy.bin'][1]==policy==ctrl['policy_sha256']==variant['policy_sha256']
    assert build['cmdline_delta']==old['cmdline_delta'] and build['inherited_sections']==old['inherited_sections']
    assert oldram.keys()==newram.keys() and all(oldram[k][0]==newram[k][0] for k in oldram)
    changed=sorted(k for k in oldram if oldram[k]!=newram[k])
    assert changed==['fixtures/self.pin','init']
    assert compiled['parent_launcher_sha256']==ctrl['compile_receipt_sha256']
    assert volumes[2].name=='product' and volumes[2].size==1788878848
    assert bundle_digest(volumes)==compiled['provisional_bundle_sha256']
    phase=stream(128,'full')+trailer(128).replace(b'7000000,2',b'3700000,1')
    movie=b'BRMOVIE/1 128 6450000000 '+b' '.join(str(n).encode() for n in [103,*range(1,103),*range(62,87)])+b'\n'
    body=struct.pack('<IIQ',0x31504342,128,6450000000)
    for i in range(128):
        body+=struct.pack('<QIIIBB',99_999_000+i*50_000_000,255,1+i%12,900,i%8,1 if i==9 else 0)
    cpu=b'BRCPU/1 128 6450000000 '+b64encode(body)+f' {crc32(body):08x}\n'.encode()
    intro=b'BRDISPLAY/2 BEGIN kernel=22\nBRDISPLAY/2 STATE outcome=applied-stable\nBRDISPLAY/2 CONTINUE\n'
    def stage(preflight,selected,after_staged):
        assert tuple(selected)==volumes
        replay=Replay(intro+phase+movie+cpu)
        after_staged(replay,dict(marker='synthetic UI trace',staged=True))
        assert not replay.rx.read() and replay.tx.getvalue()==b'BRDISPLAY/2 READY\nBRDISPLAY/2 ACK\n'
        return dict(staged=True)
    with patch.object(capture,'capture_staged',stage):
        assert prepare_run.collect(folder)==0
    summary=json.loads((folder/'capture/run.json').read_bytes())
    assert summary['volume_sha256']=={v.name:v.sha for v in volumes}
    return dict(scope='Offline rehearsal only. No device or UI evidence. Images discarded.',
        control=ctrl,variant=variant,changed_ramdisk=changed,volumes=summary['volume_sha256'],
        bundle_bytes=sum(v.size for v in volumes),simulated_trace=True,physical_execution=False)

if __name__=='__main__':
    if not __debug__: raise RuntimeError('Assertions required')
    import argparse
    cli=argparse.ArgumentParser(description=__doc__)
    mode=cli.add_mutually_exclusive_group()
    mode.add_argument('--heap', action='store_true')
    mode.add_argument('--mirror', action='store_true')
    mode.add_argument('--env', action='store_true')
    mode.add_argument('--radio', action='store_true')
    mode.add_argument('--location', action='store_true')
    mode.add_argument('--user0', action='store_true')
    args=cli.parse_args()
    suffix=next(('-'+k for k,flag in vars(args).items() if flag),'')
    with TemporaryDirectory(dir=HERE) as tmp:
        result=check(Path(tmp),'ui'+suffix if suffix else 'ui-preview')
    with (HERE/('rehearsal'+suffix+'.json')).open('x') as f:
        json.dump(result,f,indent=2)
        f.write('\n')
    print('Offline package and receiver verified')
