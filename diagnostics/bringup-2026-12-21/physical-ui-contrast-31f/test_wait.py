"""Run the unmodified manual supervisor with a disposable dummy guest on WSL."""
from pathlib import Path
import json, subprocess, sys, tempfile
from hashlib import sha256
OBSERVER='handoff/ram14/observer.h'
def need(ok,msg):
    if not ok: raise ValueError(msg)
SUP="handoff/supervisor.h"

HERE = Path(__file__).resolve().parent
SRC = HERE/'launcher-01/source'
def run(long):
    pins={'handoff/supervisor.h':'16cd7ed354d8f167f4ea941cd9961ebe6a44d9ab740f28762b01c683e9905e51',
          OBSERVER:'ef8a6d52731cdb68c82419d2db88a2d8292485e55361b79d0d9ce113444a01a0'}
    files={k:(SRC/k).read_bytes() for k in pins}
    need(all(sha256(files[k]).hexdigest()==pins[k] for k in pins),'Different launcher')
    source=(HERE.parent/'physical-ui-manual-31d/wait_test.c').read_bytes()
    need(sha256(source).hexdigest()=='baf357158aeba15eeb68672177f0f5fd677a25c03a6b5ed2de9451478dfe96e2','Test body')
    # Only allow this duration for the dummy child in the lab. No clocks in the supervisor.
    old=b'strcmp(argv[1], "405")'
    need(source.count(old)==1,'Ambiguous harness')
    source=source.replace(old,b'strcmp(argv[1], "720")')
    n = 720 if long else 3
    with tempfile.TemporaryDirectory(prefix='br-manual-poll-') as name:
        tmp = Path(name)
        for key in (SUP, OBSERVER):
            (tmp/key).parent.mkdir(parents=True, exist_ok=True)
            (tmp/key).write_bytes(files[key])
        control=tmp/'manual-test.c'
        control.write_bytes(source)
        exe = tmp/'poll-test'
        subprocess.run(['gcc','-O2','-std=gnu11','-Wall','-Wextra','-Werror','-Wno-unused-function',
                        '-I',str(tmp),str(control),'-o',str(exe)],check=True)
        run = subprocess.run([str(exe),str(n)],stdout=subprocess.PIPE,timeout=n+25)
        print(run.stdout.decode(), flush=True)
        run.check_returncode()
        obs = json.loads(run.stdout)
        need(obs['requested_s']==n and obs['duration_ms']>=n*1000 and obs['interrupts']==1 and
             obs['child_status']==41 and obs['observer_stopped'] and obs['reaped'],'Unexpected guest')
        obs.update(physical=False, vm=False, linux_namespaces=True, profile="contrast-31f", elapsed_beyond_old_limit=n>390,
                   beyond_telemetry_and_ten_minutes=n>600, harness_only_change="allow child to run 720 s",
                   supervisor_sha256=sha256(files[SUP]).hexdigest(),
                   observer_sha256=sha256(files[OBSERVER]).hexdigest(),
                   test_sha256=sha256((control).read_bytes()).hexdigest())
        if long and not (HERE/'wait-720.json').exists():
            with (HERE/'wait-720.json').open('x') as f:
                json.dump(obs,f,indent=2)
                f.write('\n')
if __name__=='__main__':
    need(sys.argv[1:] in ([],['--long']),'Use --long for the full duration test')
    run(len(sys.argv)>1)
