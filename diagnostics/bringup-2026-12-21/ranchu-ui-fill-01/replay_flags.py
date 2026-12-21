"""Replay real VM event lines through the exact #31f flags. Does not operate on a phone."""
from pathlib import Path
from hashlib import sha256
import sys, re, json, subprocess
ROOT=Path(__file__).resolve().parent
PROFILE=ROOT.parent/'physical-ui-contrast-31f'
TOOLS=ROOT.parent/'physical-ui-observe-31e'
VM=ROOT.parent/'recovery-volume-bundle-01/handoff/ram14/framework-advance-01'
def require(value):
    if not value:
        raise ValueError('Changed offline evidence')
def checked(file,h):
    b=file.read_bytes()
    require(sha256(b).hexdigest()==h)
    return b
checked(TOOLS/'screen_flags.py','bfbaa90daa4e15f668e00a26e4c75cc78235e889a376bcce2e091146e2400d77')
checked(TOOLS/'screen_report.py','257fbc19cec2635f71df7aaba3e3daa0f6931a3e8a2d5935109532d68260135a')
sys.path.insert(0,str(TOOLS))
import screen_flags as flags
import screen_report as report
def replay(n):
    e=json.loads((ROOT/f'events-{n}.json').read_bytes())
    d=VM/e['candidate']
    require(d.parent==VM and d.name.startswith(f'candidate-{n}-ram-'))
    doc=json.loads(checked(d/'framework-events.json',e['evidence']))
    data=checked(d/'guest-console.log',doc['console_sha256'])
    msgs=[s for s in data.splitlines() if re.search(rb'\bam_(?:anr|crash)\s*:',s)]
    bits=subprocess.check_output(['awk',flags.program()],input=b'BLOG\n'+b'\n'.join(msgs),timeout=6)
    require(re.fullmatch(rb'[01]{28}\n',bits))
    mask=0x80000000 | int(bits.decode().strip()[::-1],2)
    sample=report.sample(mask)
    matches=sorted(k for k,v in sample.items() if v)
    require(set(matches)<=set(['launcher_failure','systemui_failure','wizard_failure']))
    return dict(trace=doc['console_sha256'],event_count=len(msgs),flags=matches)
if __name__=='__main__':
    profile=json.loads(checked(PROFILE/'verification.json','9c984aeb055eff2b75dea4a18985376a58e9fe5c009601609e83433a63c10bcf'))
    binary=checked(PROFILE/'launcher-01/provisional-physical-init',profile['elf_sha256'])
    require(binary.count(flags.program().encode())==1)
    for n in map(int,sys.argv[1:]):
        result=dict(replay(n),elf=profile['elf_sha256'],physical=False,
              note='Only the am_anr and am_crash lines seen in the VM console. Missing flags do not rule out a failure. This is not a simultaneous phone sample.')
        if n in (102,103,104):
            require(result['flags']=={102:['launcher_failure','systemui_failure'],103:['systemui_failure'],104:[]}[n])
        raw=(json.dumps(result,indent=2)+'\n').encode()
        p=ROOT/f'replay-{n}.json'
        if p.exists():require(p.read_bytes()==raw)
        else:
            with p.open('xb') as fd:fd.write(raw)
        print(n,result['event_count'],result['flags'])
