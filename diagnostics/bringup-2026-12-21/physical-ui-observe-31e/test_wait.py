"""Run the unmodified manual supervisor with a disposable dummy guest on WSL."""
from pathlib import Path
import json, subprocess, sys, tempfile
from hashlib import sha256
from source_delta import OBS as OBSERVER, PINS, changed, need
SUP="handoff/supervisor.h"

HERE = Path(__file__).resolve().parent
SRC = HERE.parent/'physical-ui-manual-31d/launcher-01/source'
def run(long):
    files = changed({k:(SRC/k).read_bytes() for k in (*PINS,SUP)})
    for k in (OBSERVER,SUP):
        need(files[k]==(HERE/'launcher-01/source'/k).read_bytes(),'Different launcher')
    control=SRC.parents[1]/'wait_test.c'
    need(sha256(control.read_bytes()).hexdigest()=='baf357158aeba15eeb68672177f0f5fd677a25c03a6b5ed2de9451478dfe96e2','Test body')
    n = 405 if long else 3
    with tempfile.TemporaryDirectory(prefix='br-manual-poll-') as name:
        tmp = Path(name)
        for key in (SUP, OBSERVER):
            (tmp/key).parent.mkdir(parents=True, exist_ok=True)
            (tmp/key).write_bytes(files[key])
        exe = tmp/'poll-test'
        subprocess.run(['gcc','-O2','-std=gnu11','-Wall','-Wextra','-Werror','-Wno-unused-function',
                        '-I',str(tmp),str(control),'-o',str(exe)],check=True)
        run = subprocess.run([str(exe),str(n)],stdout=subprocess.PIPE,timeout=n+25)
        print(run.stdout.decode(), flush=True)
        run.check_returncode()
        obs = json.loads(run.stdout)
        need(obs['requested_s']==n and obs['duration_ms']>=n*1000 and obs['interrupts']==1 and
             obs['child_status']==41 and obs['observer_stopped'] and obs['reaped'],'Unexpected guest')
        obs.update(physical=False, vm=False, linux_namespaces=True, profile="observe-31e", elapsed_beyond_old_limit=n>390,
                   supervisor_sha256=sha256(files[SUP]).hexdigest(),
                   observer_sha256=sha256(files[OBSERVER]).hexdigest(),
                   test_sha256=sha256((control).read_bytes()).hexdigest())
        if long and not (HERE/'wait-405.json').exists():
            with (HERE/'wait-405.json').open('x') as f:
                json.dump(obs,f,indent=2)
                f.write('\n')
if __name__=='__main__':
    need(sys.argv[1:] in ([],['--long']),'Use --long for the full duration test')
    run(len(sys.argv)>1)
