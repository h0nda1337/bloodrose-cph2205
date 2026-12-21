"""Use measured fingerprint brackets for shared intro images. Accept no duplicated or unmatched events."""
from argparse import ArgumentParser
import json
from pathlib import Path
from statistics import median
import sys

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent.parent/'bootanimation-cpu-pipeline-01/fast-verify'))
import start_times as producer
from start_times import ref, require
from guest_pack import OLD, OLD_PIN, NEW, CHECK, COMPOSER
NEW_PIN='287a0aa90880cf2a26aa94d31111be8c49d94501483d50894d3ddc8c959c6b64'

def profile(parsed):
    rows={}
    for row in parsed['rows']:
        name=row['movie']
        if not name or not name.startswith('part0/'):
            continue
        require(name not in rows and name==f"part0/poweron_{row['content_id']:02}.png" and
                0<=row['content_id']<=60 and row['decision']==5,'Not a unique intro RGB conversion')
        t=row['timestamps_ns']
        require(t['exterior_begin']<=t['digest_begin']<=t['scale_begin']<=t['scale_end']<=t['commit_end'] and
                row['durations_ns']['fingerprint']==t['scale_begin']-t['digest_begin'],'Timing brackets differ')
        rows[name]=dict(attempt=row['attempt'],fingerprint=row['durations_ns']['fingerprint'],
                        scale=row['durations_ns']['scale'],copy=row['durations_ns']['copy'],
                        presentation_to_flush=row['subdivision_ns']['presentation_to_flush'],
                        hash_to_scale_window=t['scale_end']-t['digest_begin'])
    return rows

def measure(guest,pin):
    evidence=producer.sample(guest,pin,producer.FAST_ELF)
    data=json.loads((guest/'prepared.json').read_bytes())
    parsed=ref.present_times.analyze((guest/'guest-console.log').read_bytes().decode(errors='replace').splitlines())
    return evidence,data,profile(parsed)

def paired(before,after):
    shared=sorted(before.keys() & after.keys())
    result={}
    for key in ('fingerprint','scale','copy','presentation_to_flush','hash_to_scale_window'):
        a,b=([v[name][key] for name in shared] for v in [before,after])
        require(all(type(n)==int and n>=0 for n in a+b),'Missing stage')
        result[key]=dict(before_median_ns=median(a) if shared else None,after_median_ns=median(b) if shared else None,
                         faster=sum(y<x for x,y in zip(a,b)),pairs=len(shared))
    return dict(common=shared,only_before=sorted(before.keys()-after.keys()),
                only_after=sorted(after.keys()-before.keys()),stages=result,before=before,after=after)

def run():
    a,old,left=measure(OLD,OLD_PIN)
    b,new,right=measure(NEW,NEW_PIN)
    require(old['assets']==new['assets'] and old['dt']==new['dt'] and
            set(old['volumes'])==set(new['volumes']) and
            {k for k in old['volumes'] if old['volumes'][k]!=new['volumes'][k]}=={'graphics'} and
            new['graphics_overlay']['composer_sha256']==COMPOSER,'Expected a compositor-only change')
    for key in ('kernel_sha256','geometry','memory_bytes','policy_sha256','movie'):
        require(a['common_inputs'][key]==b['common_inputs'][key],'Changed '+key)
    return dict(scope='QEMU 36 and 37, one trial each. Fingerprint includes complete RGB conversion and SHA256. '
                      'Shared unique HWC labels only. Not a rate for the device or a benchmark of one instruction.',
                baseline=a,candidate=b,comparison=paired(left,right))

if __name__=='__main__':
    cli=ArgumentParser(description=__doc__)
    cli.add_argument('--output',type=Path,required=True)
    args=cli.parse_args()
    require(args.output.resolve().parent==HERE and args.output.suffix=='.json','New local report required')
    result=run()
    with args.output.open('x') as out:
        json.dump(result,out,indent=2)
        out.write('\n')
    print(result['comparison']['stages'])

