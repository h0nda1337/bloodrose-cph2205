"""Run the unmodified manual supervisor with a disposable dummy guest on WSL."""
from pathlib import Path
import json, subprocess, sys, tempfile
from hashlib import sha256
from manual_mode import PINS, OBSERVER, SUP, manual_sources, need

HERE = Path(__file__).resolve().parent
SRC = HERE.parent/'physical-ui-route-31c/launcher-01/source'
def run(long):
    files = manual_sources({k:(SRC/k).read_bytes() for k in (*PINS, OBSERVER)})
    n = 405 if long else 3
    with tempfile.TemporaryDirectory(prefix='br-manual-poll-') as name:
        tmp = Path(name)
        for key in (SUP, OBSERVER):
            (tmp/key).parent.mkdir(parents=True, exist_ok=True)
            (tmp/key).write_bytes(files[key])
        exe = tmp/'poll-test'
        subprocess.run(['gcc','-O2','-std=gnu11','-Wall','-Wextra','-Werror','-Wno-unused-function',
                        '-I',str(tmp),str(HERE/'wait_test.c'),'-o',str(exe)],check=True)
        run = subprocess.run([str(exe),str(n)],stdout=subprocess.PIPE,timeout=n+25)
        print(run.stdout.decode(), flush=True)
        run.check_returncode()
        obs = json.loads(run.stdout)
        need(obs['requested_s']==n and obs['duration_ms']>=n*1000 and obs['interrupts']==1 and
             obs['child_status']==41 and obs['observer_stopped'] and obs['reaped'],'Unexpected guest')
        obs.update(physical=False, vm=False, linux_namespaces=True, elapsed_beyond_old_limit=n>390,
                   supervisor_sha256=sha256(files[SUP]).hexdigest(),
                   observer_sha256=sha256(files[OBSERVER]).hexdigest(),
                   test_sha256=sha256((HERE/'wait_test.c').read_bytes()).hexdigest())
        if long and not (HERE/'wait-405.json').exists():
            with (HERE/'wait-405.json').open('x') as f:
                json.dump(obs,f,indent=2)
                f.write('\n')
if __name__=='__main__':
    need(sys.argv[1:] in ([],['--long']),'Use --long for the full duration test')
    run(len(sys.argv)>1)
