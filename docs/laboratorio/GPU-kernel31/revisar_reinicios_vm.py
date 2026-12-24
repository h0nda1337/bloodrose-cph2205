"""Read-only analysis of guest service restarts in three saved virtual sessions."""
from pathlib import Path
from hashlib import sha256
import re, json
HERE=Path(__file__).resolve().parent
BASE=HERE.parents[2]/'work/bloodrose/recovery-volume-bundle-01/handoff/ram14/framework-advance-01'

def inspect(n):
    d,=BASE.glob(f'candidate-{n}-*')
    raw=(d/'guest-console.log').read_bytes()
    log=raw.decode('utf-8','replace')
    lines=set(x.strip() for x in log.splitlines() if 'Fatal signal 11' in x and '(system_server)' in x)
    restarts=re.findall(r"starting service 'bootanim'",log)
    starts=set(re.findall(r'System server process ([0-9]+) has been created',log))
    return dict(vm=n,source=sha256(raw).hexdigest(),unique_sigsegv_records=len(lines),
                on_thread_00=any('(Thread<00>)' in x for x in lines),bootanim_starts=len(restarts),
                zygote_distinct_system_servers=len(starts),native_backtrace_found=bool(re.search(r'#00 pc\s+',log)))

if __name__=='__main__':
    for index in [98,107,112]:print(json.dumps(inspect(index)))
