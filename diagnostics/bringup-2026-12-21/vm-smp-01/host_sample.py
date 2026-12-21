"""Passive WSL procfs snapshot. No interaction with any emulator or monitor."""
from pathlib import Path
import json
import os
import re
import time

def snapshot():
    for process in Path("/proc").glob("[0-9]*"):
        try:
            if not (process/"comm").read_text().startswith("qemu-system"):
                continue
            fields=(process/"cmdline").read_bytes().decode().split("\0")
            if not any("bloodrose.vm=" in field for field in fields):
                continue
            selected={key:fields[fields.index(key)+1] if key in fields else None
                      for key in ("-cpu","-smp","-machine","-accel","-m")}
            if selected["-smp"]!="2" or selected["-cpu"]!="cortex-a55" or selected["-m"]!="16384":
                continue
            tasks={}
            for task in (process/"task").iterdir():
                stats=(task/"stat").read_text().rsplit(") ",1)[1].split()
                mask=(task/"status").read_text().split("Cpus_allowed_list:")[-1].splitlines()[0].strip()
                tasks[task.name]=(int(stats[11])+int(stats[12]),mask)
            return process.name,selected,tasks
        except (FileNotFoundError,PermissionError,ProcessLookupError):
            continue

def run():
    cpu=Path("/proc/cpuinfo").read_text().split("\n\n")
    properties=[dict((key.strip(),v.strip()) for key,v in (line.split(":",1)
                for line in section.splitlines() if ":" in line)) for section in cpu if section.strip()]
    result={"architecture":os.uname().machine,"model":properties[0]["model name"],
            "available_logical_processors":len(os.sched_getaffinity(0)),
            "cores_visible":len({(m["physical id"],m["core id"]) for m in properties}),
            "cgroup_cpu_max":Path("/sys/fs/cgroup/cpu.max").read_text().strip(),
            "cgroup_cpu_set":Path("/sys/fs/cgroup/cpuset.cpus.effective").read_text().strip()}
    before=snapshot()
    result["matching_guest_sample"]=False
    if before:
        t=time.monotonic()
        time.sleep(3)
        after=snapshot()
        dt=time.monotonic()-t
        if after and after[:2]==before[:2]:
            clk=os.sysconf("SC_CLK_TCK")
            delta=[{"cpu_s":(v[0]-before[2][k][0])/clk,"allowed":v[1]} for k,v in after[2].items() if k in before[2]]
            result.update(matching_guest_sample=True,guest_flags=before[1],seconds=round(dt,3),
                          observed_threads=sorted(delta,key=lambda v:v["cpu_s"],reverse=True))
    print(json.dumps(result,indent=2))

if __name__=="__main__":
    run()
