"""Prepare a diskless #31 with the exact #28 init assets and the new diagnostic HWC."""
from argparse import ArgumentParser
import json
from pathlib import Path
import sys
from unittest.mock import patch

HERE=Path(__file__).resolve().parent
ROOT=HERE.parent
RAM=ROOT/'recovery-volume-bundle-01/handoff/ram14'
sys.path[:0]=[str(RAM),str(ROOT/'android-cpu-groups-01')]
from profiles import decode, require, sha
from verify_vm import CANDIDATE as CONTROL, TRIAL_SHA, HEADER_PATH
import prepare_candidate as base


def build(out):
    require(out.parent==RAM and out.name.startswith('candidate-31-present-') and not out.exists(),
            'Expected an unused guest 31 directory')
    old=(CONTROL/'prepared.json').read_bytes()
    require(sha(old)==TRIAL_SHA, 'Control receipt changed')
    control=json.loads(old)
    snapshot=(CONTROL/HEADER_PATH).read_bytes()
    require(sha(snapshot)=='96fefeee303437701777c589431c605bdc6819728d763b4aea18be35700adf40',
            'Changed runtime assets')
    headers=decode(snapshot)
    require(control['assets']=={name:dict(sha256=sha(raw),bytes=len(raw)) for name,raw in headers.items()},
            'Unexpected #28 asset hashes')
    def generate(target, *flags):
        require(not any(flags),'Expected the image-only test flags')
        with target.open('xb') as f:
            f.write(snapshot)
        return control['assets']
    overlay=base.CADENCE_PRESENT_RECEIPT
    graphic,hwc,report=base.CADENCE_PROFILES[overlay]
    require(base.digest(overlay)==report, 'Changed graphics receipt')
    bundle=json.loads(overlay.read_bytes())
    manifest=json.loads((overlay.parent/'manifest.json').read_bytes())
    hwbuild=json.loads((HERE/'artifacts-01/build.json').read_bytes())
    require(bundle['composer_sha256']==hwbuild['candidate_sha256']==hwc
            and base.digest(HERE/'artifacts-01'/hwbuild['binary'])==hwc,
            'Unexpected HWC or local build')
    with patch.object(base,'generate_assets',generate):
        base.prepare(out, backing_rootfs=True, memory_mib=9216,profile=control['profile'],
                     overlay=overlay,overlay_sha=graphic,composer_sha=hwc,callback_writer=True)
    fresh=json.loads((out/'prepared.json').read_bytes())
    delta=sorted(k for k in fresh.keys()|control.keys() if fresh.get(k)!=control.get(k))
    require(set(delta)<={'graphics_overlay','elf_sha256','elf_bytes','volumes','bundle_sha256','bundle_bytes'}
            and control['volumes'].keys()==fresh['volumes'].keys()
            and [v for v in fresh['volumes'] if fresh['volumes'][v]!=control['volumes'][v]]==['graphics']
            and fresh['volumes']['graphics']==dict(sha256=graphic,bytes=bundle['graphics_bytes'])
            and fresh['bundle_sha256']==bundle['bundle_sha256']==manifest['bundle_sha256']
            and fresh['bundle_bytes']==manifest['bundle_bytes']
            and base.digest(out/'runtime-panel.dtb')==control['dt']['sha256']
            and (out/HEADER_PATH).read_bytes()==snapshot, 'Unrelated differences in RAM guest')
    result=dict(vm_only=True, control_sha256=TRIAL_SHA, prepared_sha256=base.digest(out/'prepared.json'),
                graphics_sha256=graphic, composer_sha256=hwc, changed_fields=delta,
                changed_volume='graphics',same_cpu_and_log_observers=True)
    with (out/'present-prepared.json').open('x') as fp:
        json.dump(result,fp,indent=2)
        fp.write('\n')
    print(json.dumps(result))


if __name__=='__main__':
    cli=ArgumentParser()
    cli.add_argument('--output',required=True,type=Path)
    build(cli.parse_args().output.resolve())
