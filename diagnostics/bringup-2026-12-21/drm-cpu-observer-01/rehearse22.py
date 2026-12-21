"""Offline check of the #22 package, movie labels, scheduler data and receiver."""
from argparse import ArgumentParser
from base64 import b64encode
from hashlib import sha256
import json
from pathlib import Path
import struct
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch
from zlib import crc32

HERE=Path(__file__).resolve().parent
ROOT=HERE.parent
sys.path[:0]=[str(ROOT/'drm-opaque-copy-01'),str(ROOT/'kernel-build/kernel22-display-cpu-01')]
from rehearse_opaque import fixture, profile_data, capture, prepare_run, Replay, stream, trailer, RAM_KERNELS
from render_kernel import tested_driver
from cpu_receive import read_capture
from physical22 import join


def trial(temporary):
    target=ROOT/'kernel-build/kernel22-display-cpu-01'
    receipt=(target/'verification.json').read_bytes()
    assert sha256(receipt).hexdigest()=='eceee8dfe86532ae66008796fb69ac00d2ccdf2e43408b29d50c75a52f90f1fd'
    for name,item in json.loads(receipt)['files'].items():
        assert sha256((target/name).read_bytes()).hexdigest()==item['sha256']
    assert (target/'simpledrm.c').read_bytes()==tested_driver()
    image=(target/'Image').read_bytes()
    assert sha256(image).hexdigest()==RAM_KERNELS[22].sha256 and b'#22 SMP ' in image
    a, before, old=fixture(temporary,'movie-cpu',21)
    b, after, new=fixture(temporary,'movie-sched',22)
    p,hashes=profile_data('movie-cpu')
    q,check=profile_data('movie-sched')
    assert a['volume_manifest_sha256']==b['volume_manifest_sha256'] and hashes==check
    assert a['policy_sha256']==b['policy_sha256'] and before['cmdline_delta']==after['cmdline_delta']
    assert before['inherited_sections']==after['inherited_sections']
    assert old.keys()==new.keys() and all(old[k][0]==new[k][0] for k in new)
    assert sorted(k for k in old if old[k]!=new[k])==['fixtures/self.pin','init']
    left,right=p['pinned_source_sha256'],q['pinned_source_sha256']
    assert left.keys()==right.keys()
    changes=sorted(k for k in left if left[k]!=right[k])
    assert changes==['handoff/ram14/'+s for s in ('observer.h','physical_entry.h','physical_handoff16.h')]
    assert q['cpu_setup_sha256']==p['cpu_setup_sha256'] and q['cpu_profiles_sha256']==p['cpu_profiles_sha256']
    phase=stream(128,'full')+trailer(128).replace(b'7000000,2',b'3700000,1')
    movie=b'BRMOVIE/1 128 6450000000 '+b' '.join(str(n).encode() for n in [103,*range(1,103),*range(62,87)])+b'\n'
    raw=struct.pack('<IIQ',0x31504342,128,6450000000)
    for i in range(128):
        raw+=struct.pack('<QIIIBB',99_999_000+i*50_000_000,255,1+i%12,900,i%8,1 if i==9 else 0)
    cpu=b'BRCPU/1 128 6450000000 '+b64encode(raw)+f' {crc32(raw):08x}\n'.encode()
    prefix=b'BRDISPLAY/2 BEGIN kernel=22\nBRDISPLAY/2 STATE outcome=applied-stable\nBRDISPLAY/2 CONTINUE\n'
    folder=temporary/'movie-sched'
    def stage(preflight,volumes,after_staged):
        assert {v.name:v.sha for v in volumes}==hashes
        replay=Replay(prefix+phase+movie+cpu)
        after_staged(replay,dict(marker='simulated #22',staged=True))
        assert not replay.rx.read() and replay.tx.getvalue()==b'BRDISPLAY/2 READY\nBRDISPLAY/2 ACK\n'
        return dict(staged=True)
    with patch.object(capture,'capture_staged',stage):
        assert prepare_run.collect(folder)==0
    cap=folder/'capture'
    for kind,wire in [('cpu',cpu),('movie',movie),('phase',phase)]:
        assert (cap/f'{kind}-wire.bin').read_bytes()==wire
    decoded=read_capture(cap)
    assert len(decoded['rows'])==128 and decoded['rows'][9]['sample'] is None
    assert decoded['valid_samples']==127 and decoded['rows'][10]['sample']['core']==2
    frames=json.loads((cap/'movies.json').read_bytes())['rows']
    combined=join(decoded,frames)
    assert combined['intervals'][8]['sample'] is None and combined['intervals'][9]['sample']['core']==2
    assert combined['scheduler']['introduced']['usable']==59
    assert combined['scheduler']['all_updates']['online_masks']=={'0xff':127}
    try:
        join(decoded,frames[1:])
    except ValueError:
        pass
    else:
        raise AssertionError('Misaligned frames accepted')
    report=json.loads((cap/'run.json').read_bytes())
    assert all(report[v+'_measurable'] for v in ('cpu','movie','phase'))
    assert report['kernel_build']==22 and report['valid_cpu_samples']==127
    assert report['known_movie_samples']==127 and report['volume_sha256']==hashes
    return dict(physical_execution=False,fixture_21=a,fixture_22=b,changed_launcher_sources=changes,
        kernel_build_receipt=sha256(receipt).hexdigest(), synthetic_updates=128,
        synthetic_usable_samples=127, excluded_synthetic_row=9, unchanged_volumes=hashes)


if __name__=='__main__':
    cli=ArgumentParser()
    cli.add_argument('--output',required=True,type=Path)
    out=cli.parse_args().output.resolve()
    if not __debug__ or out.parent!=HERE or out.exists():
        cli.error('Use enabled assertions and a new local filename')
    with TemporaryDirectory(dir=HERE) as tmp:
        result=trial(Path(tmp))
    with out.open('x') as f:
        json.dump(result,f,indent=2)
        f.write('\n')
    print('PASS two offline packages, 128 updates, 127 valid synthetic CPU samples')
