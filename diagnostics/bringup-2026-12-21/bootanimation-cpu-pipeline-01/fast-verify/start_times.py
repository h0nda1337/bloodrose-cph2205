"""A paired CPU player comparison on QEMU. Keep logcat time separate from CLOCK_MONOTONIC."""
import argparse
from datetime import datetime
import json
from pathlib import Path
import sys

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent))
import compare as ref
from compare import GUEST, CHECK, RAM, require, digest, verify_cpu
from statistics import median

CANDIDATE=RAM/'candidate-36-cpu-verify'
FAST_ELF='349162c4b8d467c0ef7880a88bc3ec8dc24f54c5e0179352d9673076acd94735'
RUN33='1555f2ab9d14fd09466f0f2d6252988ed76cb4b79bc377f8378aa233019a056e'

def log_deltas(log):
    rows=log.splitlines()
    trace=verify_cpu.nested_runtime(log)
    require(trace['passed'] and len(trace['windows'])==1 and len(trace['start_lines'])==1,
            'Missing unique producer trace')
    def moment(n):
        line=verify_cpu.KERNEL_SUFFIX.split(rows[n-1],1)[0].rstrip()
        m=verify_cpu.PLAYER.fullmatch(line)
        require(m and [m[2]]==trace['android_brplayer_pids'] and m[2]==m[3],'Wrong main-thread log')
        return datetime.strptime('2000-'+m[1],'%Y-%m-%d %H:%M:%S.%f')
    def ms(b,a):
        require(b>=a,'Log clock moved backwards')
        return round((b-a).total_seconds()*1000,3)
    start=moment(trace['start_lines'][0])
    window=moment(trace['windows'][0]['line'])
    event=next((v for v in trace['events'] if v['n']==0),None)
    result=dict(service_start_to_window_ms=ms(window,start),window_to_post0_log_ms=None,
                service_start_to_post0_log_ms=None,first_post_ns=None,observed_posts=trace['post_count'])
    if event:
        done=moment(event['line'])
        decode,ready,due,begin,end=event['ns']
        require(event['id']==0 and due==0 and decode<=ready<=begin<=end,'Mixed first post')
        result.update(window_to_post0_log_ms=ms(done,window),service_start_to_post0_log_ms=ms(done,start),
                      first_post_ns=dict(decode=ready-decode,wait_to_post=begin-ready,post=end-begin,
                      decode_start_to_post_end=end-decode))
    return result

def sample(path,pin,elf):
    proof=path/'cpu-guest-check.json'
    require(digest(proof)==pin,'Unrecognized guest seal')
    evidence=json.loads(proof.read_bytes())
    run,txt=ref.read_run(path)
    rgb=run['rgb_verification']
    require(evidence['bootanimation_sha256']==elf==rgb['cpu_producer']['elf_sha256'] and
            all(run[k]==evidence[k] for k in ['prepared_sha256','offline_sha256','initrd_sha256']) and
            rgb['correlated_exact_count']>=10 and
            json.loads(json.dumps(verify_cpu.nested_runtime(txt)))==rgb['nested_pid_namespace_runtime'],
            'Unexpected CPU player')
    rows=ref.present_times.analyze(txt.splitlines())['rows']
    return dict(run_sha256=digest(path/'run.json'),console_sha256=run['console_sha256'],
                timing=log_deltas(txt),decoded=ref.summarize(rows),
                captures=[r['id'] for r in rgb['correlated_exact_frames']],
                common_inputs={k:run[k] for k in ['kernel_sha256','geometry','memory_bytes','graphics_overlay']} |
                dict(policy_sha256=evidence['policy_sha256'],movie=rgb['zip_sha256']))

def compare(pin=None):
    require(digest(GUEST/'run.json')==RUN33,'Control changed')
    a=sample(GUEST,CHECK,ref.NATIVE)
    result=dict(scope='Guest process log times only. Window to first post includes map, hash, thread setup, '
                      'decode, post and logging. No isolation of hash time, no panel timing. '
                      'Monotonic durations are only subtracted within each event.',control=a)
    if pin:
        b=sample(CANDIDATE,pin,FAST_ELF)
        require(a['common_inputs']==b['common_inputs'],'Other guest inputs changed')
        result['candidate']=b
        for key in ('window_to_post0_log_ms','service_start_to_post0_log_ms'):
            old,new=a['timing'][key],b['timing'][key]
            result['delta_'+key]=new-old if None not in (old,new) else None
        left,right=(v['decoded']['unique_intro_intervals'] for v in [a,b])
        matches=sorted(left.keys() & right.keys())
        result['same_intervals']=[dict(ending_at=k,before_ns=left[k],after_ns=right[k]) for k in matches]
        result['matched_medians_ns']=[median(d[k] for k in matches) for d in (left,right)] if matches else None
    return result

if __name__=='__main__':
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument('--seal')
    cli.add_argument('--output',type=Path)
    args=cli.parse_args()
    results=compare(args.seal)
    if args.output:
        require(args.output.resolve().parent==HERE and args.output.suffix=='.json','Local JSON required')
        with args.output.open('x') as stream:
            json.dump(results,stream,indent=2)
            stream.write('\n')
    print(json.dumps({k:v.get('timing',v) if isinstance(v,dict) else v for k,v in results.items()}))

