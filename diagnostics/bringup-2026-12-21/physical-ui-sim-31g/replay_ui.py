"""Replay discrete offline VM log observations with the status reader in the #31g ELF."""
from pathlib import Path
from hashlib import sha256
import subprocess,sys,json,re
HERE=Path(__file__).resolve().parent
LAB=HERE.parent/'ranchu-ui-fill-01'
sys.path.insert(0,str(LAB))
import replay_flags as replay
from replay_flags import require,checked,report,flags

def run(n):
    require(n in (102,104,105,106,107,108,109,110,111,112))
    profile=json.loads(checked(HERE/'launcher-01/compile.json','52f832b6aadb9904d6f08f731c5fab5b82112af9c84976adaa34efaa79b9c9fa'))
    elf=checked(HERE/'launcher-01/provisional-physical-init',profile['elf_sha256'])
    require(elf.count(flags.program().encode())==1 and elf.count(flags.service())==1 and
            profile['observation_deadline_s'] is None and not profile['host_requested_reset'])
    summary=json.loads((LAB/f'events-{n}.json').read_bytes())
    d=replay.VM/summary['candidate']
    require(d.parent==replay.VM and d.name.startswith(f'candidate-{n}-ram-') and d.resolve()==d)
    doc=json.loads(checked(d/'framework-events.json',summary['evidence']))
    log=checked(d/'guest-console.log',doc['console_sha256'])
    samples=[]
    unmatched=[]
    for i,line in enumerate(log.splitlines(),1):
        if not (b'topResumedActivity=' in line or line.startswith(b'  mWakefulness=')):continue
        obs=subprocess.check_output(['awk',flags.program()],input=line+b'\n',timeout=4)
        require(re.fullmatch(rb'[01]{28}\n',obs))
        bits=0x80000000|int(obs.decode().strip()[::-1],2)
        found=sorted(k for k,v in report.sample(bits).items() if v)
        if not found:
            unmatched.append(i)
            continue
        if b'.activity.MotoSimCardGraphicActivity' in line:require(found==['resumed_wizard'])
        samples.append(dict(line=i,flags=found))
    events=replay.replay(n)
    require(events['trace']==doc['console_sha256'])
    if n==105:
        require(any(b'MotoSimCardGraphicActivity' in log.splitlines()[row['line']-1] and
                  row['flags']==['resumed_wizard'] for row in samples))
    return dict(vm=n,physical=False,elf_sha256=profile['elf_sha256'],events_across_entire_run=events,
        separate_activity_and_power_samples=samples,unclassified_lines=unmatched,
        scope='Independent saved VM lines, not a simultaneous snapshot. No inference about phone state or omitted events.')

if __name__=='__main__':
    require(len(sys.argv)>1)
    for number in sys.argv[1:]:
        n=int(number)
        result=run(n)
        data=(json.dumps(result,indent=2)+'\n').encode()
        f=HERE/f'replay-{n}.json'
        if f.exists():require(f.read_bytes()==data)
        else:
            with f.open('xb') as stream:stream.write(data)
        print(n,sha256(data).hexdigest(),result['events_across_entire_run']['flags'],len(result['separate_activity_and_power_samples']),
              'unmatched',len(result['unclassified_lines']))
