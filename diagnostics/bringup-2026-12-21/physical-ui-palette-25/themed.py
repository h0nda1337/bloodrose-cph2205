"""Use only the selected CPH2205 #25 preview for the two sealed BloodRose RROs."""
from pathlib import Path
import argparse
import json
import sys
from types import SimpleNamespace

HERE=Path(__file__).resolve().parent
ROOT=HERE.parent
BASE=ROOT/'physical-ui-candidate-25'
sys.path.insert(0,str(BASE))
from hashlib import sha256

def need(ok, problem):
    if not ok:
        raise ValueError(problem)

need(sha256((BASE/'trial25.py').read_bytes()).hexdigest()=='1defdd21d908e6a853783dfc4d9312fb3b9dc59afc5ce686012fbbdeaa3b83d0','Unexpected trial code')
need(sha256((HERE/'build_ui.py').read_bytes()).hexdigest()=='49be053152f03a847a5c49ff0a60264bdd147f6f379c94e02cf339481b93928b','Unexpected build code')
import trial25 as host
import build_ui as assets
kit=host.kit
review_parent=host.review
clone=kit.isolated
COMPILE='d71a5d9c70906d08c6e51fc3ccbed6ae3bda6998b411f0510a3d02bba390dae9'
MANIFEST='2bdf15d039dda7236a245c274b3573a4f6fc2dc4a4e6619bc655701f1f824631'
ELF='eb591ad28317fee31f64b0c16dfb02cfe90caa1963cbb07f3470d49041a13aff'
BUNDLE='503e688c2a3586640fa0593688e679e6517a309bb6edac38438d1668683a4384'
SIZE=3195609088


def validate_delta(report, raw, volumes):
    folder,parent,baseline=kit.launcher(25,kit.COMPILE25,kit.MANIFEST25)
    old,gpu=assets.inputs()
    need(folder==assets.PARENT and old==parent and parent['elf_sha256']==report['control_elf_sha256']
         and report['parent_launcher_sha256']==report['control_launcher_sha256']==kit.COMPILE25
         and report['rro_sha256']==assets.RRO_SHA and report['graphics_evidence_sha256']==assets.GPU_SHA
         and report['data_tmpfs_mib']==768 and report['software_keymint'] and not report['accounts_allowed'],
         'Unexpected parent or RAM scope')
    for key in ('display_report','kernel_sha256','policy_sha256','composer_sha256','ui_flags',
                'assets_evidence_sha256','ram_adapter_sha256','kernel_receipt_sha256','cmdline_required'):
        need(report[key]==parent[key], 'Unexpected hardware change: '+key)
    pins=report['pinned_source_sha256']
    before=parent['pinned_source_sha256']
    changed={k for k in pins if pins[k]!=before[k]}
    need(pins.keys()==before.keys() and changed=={'volume_pins.h',assets.TRANSITION},'Source delta')
    trans=assets.change_transition(kit.read(folder/'source'/assets.TRANSITION,before[assets.TRANSITION]))
    need(assets.digest(trans)==pins[assets.TRANSITION] and assets.NEW in raw and assets.LIMIT not in raw and
         b'vendor/overlay' in raw and b'service uncrypt' not in raw and b'service setup-bcb' not in raw,
         'Unexpected tmpfs or recovery profile')
    need([v.name for v,w in zip(volumes,baseline,strict=True) if v!=w]==['graphics'] and
         volumes[3].path==assets.GPU/gpu['image'] and volumes[3].sha==gpu['image_sha256']
         and sum(v.size for v in volumes)==gpu['bundle_bytes']==SIZE
         and kit.volumes.bundle_digest(volumes)==report['provisional_bundle_sha256']==gpu['bundle_sha256']==BUNDLE,
         'Unexpected volume pins')


# Isolate the reviewed profile without adding a device, kernel or partition.
profile=SimpleNamespace(**vars(kit))
profile.LAUNCHER=assets.OUT
profile.COMPILE25=COMPILE
profile.MANIFEST25=MANIFEST
profile.ELF25=ELF
profile.launcher=clone(kit.launcher,LAUNCHER=profile.LAUNCHER,COMPILE25=COMPILE,
                       MANIFEST25=MANIFEST,ELF25=ELF,check_candidate=validate_delta)
verify_image=clone(host.verify_image,kit=profile)
package=clone(host.package,kit=profile,verify_image=verify_image)


def review():
    # First reproduce the checks of the physical parent including both rehearsal receipts.
    _,_,control=review_parent()
    folder,compiled,selected=profile.launcher(25,COMPILE,MANIFEST)
    need(kit.volumes.prepare_volumes(selected[3].path,selected[3].sha)==selected,'Changed graphics image')
    return folder,compiled,control


def dependencies():
    previous=host.dependencies()
    bound=dict(r=profile,BUNDLE_BYTES=SIZE,BUNDLE_SHA=BUNDLE)
    inspect=clone(previous._validated25, **bound,
        profile25=clone(previous.profile25,**bound),
        _check_summary=clone(previous._check_summary,**bound),
        _check_image=clone(previous._check_image,**bound))
    return SimpleNamespace(
        validate25=clone(previous.validate25, _validated25=inspect),
        collect25=clone(previous.collect25, _validated25=inspect,
                        _record=clone(previous._record, **bound), **bound))


def live():
    run=clone(host.run_trial, dependencies=dependencies,review=review,package=package)
    return run()


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--confirmed-cph2205-preview',action='store_true')
    if parser.parse_args().confirmed_cph2205_preview:
        raise SystemExit(live())
    dependencies()
    review()
    print('Local preview inputs verified. No USB commands.')

