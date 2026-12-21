"""Verify guest inputs, panel output, and the limited scope of HWC records."""
from argparse import ArgumentParser
import json
from pathlib import Path
import sys

from present_times import HERE, analyze
ROOT=HERE.parent
sys.path.insert(0,str(ROOT/'android-cpu-groups-01'))
from profiles import require,sha
from verify_vm import RAM, check, CANDIDATE, TRIAL_SHA, HEADER_PATH

GUEST=RAM/'candidate-31-present-cost'
PIN='581c051e2811628ff2c28358fe1930daff3582cc0c49b39be10b5fb66113270d'
GRAPHICS='bb8e1a4755bef5bfc6576c1d593056f616f7dd1f3d9b344961d92e57a965f8f7'
COMPOSER='ae47f5d588382ffdb670c8c792303c55796f3eb16714e7d9785cfbee2d46540d'


def offline():
    def data(path,expected=None):
        body=path.read_bytes()
        require(expected is None or sha(body)==expected,'Changed receipt '+str(path))
        return json.loads(body)
    old=data(CANDIDATE/'prepared.json',TRIAL_SHA)
    new=data(GUEST/'prepared.json',PIN)
    overlay=ROOT/'drm-cadence-01/graphics-present-01'
    proof=data(overlay/'verification.json',new['graphics_overlay']['receipt_sha256'])
    build=data(HERE/'artifacts-01/build.json','f38cca2344ec2791bd2bd746d8e6b9347d25b7b602da822507584c01ebc14216')
    require(sha((HERE/'artifacts-01'/build['binary']).read_bytes())==build['candidate_sha256']==COMPOSER
            and sha((overlay/'cf14-17088453-simpledrm-vendor.erofs.img').read_bytes())==GRAPHICS
            and proof['composer_sha256']==COMPOSER and proof['graphics_sha256']==GRAPHICS
            and proof['fsck_verified'] and proof['comparison']['verified'],'Different diagnostic compositor')
    keys={'volumes','bundle_bytes','bundle_sha256','elf_sha256','elf_bytes','graphics_overlay'}
    require(old.keys()==new.keys() and all(new[k]==old[k] for k in old if k not in keys)
            and old['volumes'].keys()==new['volumes'].keys()
            and [k for k in new['volumes'] if old['volumes'][k]!=new['volumes'][k]]==['graphics']
            and new['volumes']['graphics']['sha256']==GRAPHICS
            and new['graphics_overlay']['composer_sha256']==COMPOSER
            and (GUEST/HEADER_PATH).read_bytes()==(CANDIDATE/HEADER_PATH).read_bytes()
            and data(GUEST/'archive.json')['policy_sha256']==data(CANDIDATE/'archive.json')['policy_sha256'],
            'Unrelated guest changes')
    return dict(original_control=TRIAL_SHA,prepared=PIN,graphics=GRAPHICS,composer=COMPOSER,
                changed_volume='graphics',android_assets_identical=True)


def verify(short=False):
    metadata=offline()
    _,ref,base=check(CANDIDATE,TRIAL_SHA)
    guest=GUEST if short else RAM/'candidate-31b-present-cost-ten'
    _,rgb,trial=check(guest,PIN,short_run=short)
    expected=list(base['exact_frame_sha256'].items())[:3 if short else 10]
    require(ref['zip_sha256']==rgb['zip_sha256'] and
            expected==list(trial['exact_frame_sha256'].items()),'Output changed')
    log=(guest/'guest-console.log').read_bytes()
    require(sha(log)==trial['console_sha256'],'Log changed')
    timing=analyze(log.decode('utf-8','replace').splitlines())
    return dict(scope='VM-only. Checks exact frames independent of timing correlation.',
                mode='short-3' if short else 'full-10',metadata=metadata,screen=trial,measurement=timing)


if __name__=='__main__':
    cli=ArgumentParser()
    cli.add_argument('--offline',action='store_true')
    cli.add_argument('--short',action='store_true',help='Audit only the three-frame original #31')
    cli.add_argument('--output',type=Path)
    args=cli.parse_args()
    if args.offline:
        print(json.dumps(offline()))
    elif args.output:
        result=verify(args.short)
        with args.output.open('x') as f:
            json.dump(result,f,indent=2)
            f.write('\n')
        print('Matched RGB frames',len(result['screen']['exact_frame_sha256']))
        print(json.dumps({k:v for k,v in result['measurement'].items() if k not in ('scope','rows')}))
    else:
        cli.error('Use --offline or select a fresh output')
