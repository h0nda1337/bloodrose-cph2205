"""Local-only comparison. The historical fixture cannot authorize a phone trial."""
import argparse
from base64 import b64encode
from hashlib import sha256
import json
from pathlib import Path
import struct, sys
from tempfile import TemporaryDirectory
from unittest.mock import patch
from zlib import crc32

HERE=Path(__file__).resolve().parent
ROOT=HERE.parent
sys.path.insert(0,str(ROOT/'drm-cpu-observer-01'))
from rehearse22 import (fixture,profile_data,capture,prepare_run,Replay,stream,trailer,
                         RAM_KERNELS,read_capture,join,tested_driver)

def check(tmp):
    control,old,old_ram=fixture(tmp,'movie-player',22)
    variant,new,new_ram=fixture(tmp,'movie-pack',22)
    first,h1=profile_data('movie-player')
    second,h2=profile_data('movie-pack')
    assert old['kernel_build']==new['kernel_build']==22
    kernel=ROOT/'kernel-build/kernel22-display-cpu-01'
    assert (kernel/'simpledrm.c').read_bytes()==tested_driver()
    assert control['kernel_sha256']==variant['kernel_sha256']==RAM_KERNELS[22].sha256
    assert control['policy_sha256']==variant['policy_sha256'] and first['display_report']==second['display_report']
    assert old['cmdline_delta']==new['cmdline_delta'] and old['inherited_sections']==new['inherited_sections']
    assert h1.keys()==h2.keys() and [k for k in h1 if h1[k]!=h2[k]]==['graphics','private-graphics']
    assert old_ram.keys()==new_ram.keys() and all(old_ram[k][0]==new_ram[k][0] for k in old_ram)
    changed=sorted(k for k in old_ram if old_ram[k]!=new_ram[k])
    assert changed==['fixtures/self.pin','init']
    a,b=first['pinned_source_sha256'],second['pinned_source_sha256']
    sources=sorted(k for k in a if a[k]!=b[k])
    assert a.keys()==b.keys() and sources==['volume_pins.h']
    assert second['parent_launcher_sha256']==control['compile_receipt_sha256']
    assert second['player_sha256']!=first['player_sha256']
    assert second['composer_sha256']=='ba03900994922c88f792540c201db4a3a85bb1f72eafd5e1ea42aac19d3aca70'
    assert second['graphics_overlay_sha256']!=second['player_overlay_sha256']
    assert all(sha256((HERE/'../recovery-volume-bundle-01/handoff/ram14'/name/'run.json').read_bytes()).hexdigest()==pin
               for name,pin in zip(('candidate-36-cpu-verify','candidate-37-cpu-pack'),second['android_controls'],strict=True))
    assert first['cpu_profiles_sha256']==second['cpu_profiles_sha256']
    # Synthetic transfer only. Never query or open a USB device in this check.
    first_display=b'BRDISPLAY/2 BEGIN kernel=22\nBRDISPLAY/2 STATE outcome=applied-stable\nBRDISPLAY/2 CONTINUE\n'
    phase=stream(128,'full')+trailer(128).replace(b'7000000,2',b'3700000,1')
    ids=[103,*range(1,103),*range(62,87)]
    movie=b'BRMOVIE/1 128 6450000000 '+b' '.join(str(n).encode() for n in ids)+b'\n'
    payload=struct.pack('<IIQ',0x31504342,128,6450000000)
    for i in range(128):
        payload+=struct.pack('<QIIIBB',99_999_000+i*50_000_000,255,1+i%12,900,i%8,0)
    cpu=b'BRCPU/1 128 6450000000 '+b64encode(payload)+f' {crc32(payload):08x}\n'.encode()
    def stage(preflight,volumes,after_staged):
        assert {v.name:v.sha for v in volumes}==h2
        replay=Replay(first_display+phase+movie+cpu)
        after_staged(replay,dict(marker='synthetic movie-pack',staged=True))
        assert not replay.rx.read() and replay.tx.getvalue()==b'BRDISPLAY/2 READY\nBRDISPLAY/2 ACK\n'
        return dict(staged=True)
    folder=tmp/'movie-pack'
    with patch.object(capture,'capture_staged',stage):
        assert prepare_run.collect(folder)==0
    cap=folder/'capture'
    for label,raw in [('cpu',cpu),('movie',movie),('phase',phase)]:
        assert (cap/f'{label}-wire.bin').read_bytes()==raw
    decoded=read_capture(cap)
    frames=json.loads((cap/'movies.json').read_bytes())['rows']
    combined=join(decoded,frames)
    assert len(combined['intervals'])==127 and decoded['valid_samples']==128
    report=json.loads((cap/'run.json').read_bytes())
    assert all(report[v+'_measurable'] for v in ('cpu','movie','phase'))
    assert report['kernel_build']==22 and report['known_movie_samples']==127 and report['volume_sha256']==h2
    return dict(scope='Two offline packages with an archived fixture. No device used. Synthetic transport only.',
                control=control,variant=variant,changed_source=sources,changed_cpio=changed,volumes=h2,
                synthetic_count=128,known_synthetic_movie_frames=127,physical_execution=False)
if __name__=='__main__':
    cli=argparse.ArgumentParser()
    cli.add_argument('--output',type=Path,required=True)
    out=cli.parse_args().output.resolve()
    if not __debug__ or out.parent!=HERE or out.exists():
        cli.error('New local result with assertions enabled required')
    with TemporaryDirectory(dir=HERE) as tmp: result=check(Path(tmp))
    with out.open('x') as f:
        json.dump(result,f,indent=2)
        f.write('\n')
    print('PASS #22: same kernel, policy, modes, protected boot sections. 128 synthetic updates.')

