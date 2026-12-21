"""Offline audit of a separately prepared #41 folder. No QMP or process access."""
import argparse
import ast
import json
from pathlib import Path
from build_dt import BASE, FRAME, P, require, SEAL, pinned
from study import TARGET, KERNEL, cpu_proof, review


def verify_observer(source):
    tree=ast.parse(source)
    funcs={node.name:node for node in tree.body if isinstance(node,ast.FunctionDef)}
    obs=funcs["observe"]
    assignments=[node for node in ast.walk(obs) if isinstance(node,ast.Name)
                 and isinstance(node.ctx,ast.Store) and node.id=="start"]
    require(len(assignments)==1,"observe() writes the monotonic start more than once")
    require("start = time.monotonic()" in ast.unparse(obs) and "time.monotonic() < start + 1440" in ast.unparse(obs),
            "Observation bound changed")
    seed=ast.unparse(funcs["seeded_dtb"])
    require(TARGET in seed and "runtime-four.dtb" in seed and "shutil.copyfile(topology, dt)" in seed and
            "'rng-seed', 64" in seed and "'kaslr-seed', 8" in seed, "DT identity or seeding differs")
    run=ast.unparse(funcs["run"])
    tokens=["'-cpu', 'cortex-a55', '-smp', '4,sockets=1,cores=4,threads=1'","'-nodefaults', '-nic', 'none'",
            "monitor.execute('query-block')","monitor.execute('query-named-block-nodes')",
            "monitor.execute('query-memory-size-summary')","monitor.execute('query-cpus-fast')",
            "cpu['cpu-index']", "cpu['thread-id']","monitor.execute('cont')"]
    positions=[run.index(token) for token in tokens]
    require(sorted(positions)==positions,"SMP monitor ordering changed")
    require("'-S'" in run and "'-dtb', str(dt)" in run and "memory.get('base-memory')" in run and
            "list(range(4))" in run and "len({cpu['thread-id'] for cpu in processors}) != 4" in run,
            "Incomplete QMP guard")
    require("channel.settimeout(100)" in ast.unparse(funcs["negotiate_monitor"]) and
            "time.monotonic() + 35" in ast.unparse(funcs["wait_monitor"]) and
            "channel.settimeout(8)" in ast.unparse(funcs["wait_monitor"]), "QMP negotiation changed")
    return True


def inspect(folder,pin,complete=False):
    directory=FRAME/folder
    require(directory.parent==FRAME and directory.resolve()==directory and directory.is_dir(),"Unknown path")
    rec=json.loads(pinned(directory/"smp-check.json",pin))
    old=review()
    require(rec["parent_sha256"]==SEAL and rec["active_topology"]==TARGET and rec["runtime_panel"]==BASE and
            rec["guest_initrd_sha256"]==old["initrd_sha256_from_receipts"] and
            rec["guest_policy_sha256"]==old["policy_sha256"] and rec["vcpus"]==4 and rec["ram_bytes"]==16<<30 and
            not rec["disks"] and not rec["network_adapters"] and not rec["physical_execution"],"SMP seal")
    base=json.loads(pinned(directory/"audio-check.json",SEAL))
    for k,digest in base["files"].items():
        pinned(directory/k,digest)
    pinned(directory/"runtime-init",json.loads((directory/"prepared.json").read_bytes())["elf_sha256"])
    pinned(directory/"runtime-panel.dtb",BASE)
    pinned(directory/"runtime-four.dtb",TARGET)
    verify_observer(pinned(directory/"run_smp.py.snapshot",rec["monitor_sha256"]))
    report={"smp_check":pin,"active_static_dt":TARGET,"unchanged_guest_metadata":True,
            "single_monotonic_start":True,"no_guest_started_by_this_script":True}
    if complete:
        run=json.loads((directory/"run.json").read_bytes())
        require(run["kernel_sha256"]==KERNEL and run["initrd_sha256"]==base["initrd"] and
                run["block_inventory_checked_before_cpu_start"] and run["attached_block_drives"]==0 and
                run["initrd_ram_range_confirmed"]==old["initrd_range"] and
                run["framebuffer_range"]==old["framebuffer_range"] and run["initrd_loader_segments"]==base["parts"],
                "Unexpected guest identity, RAM or storage")
        logged=json.loads((directory/"cpus.json").read_bytes())
        require(logged["cpus"]==4 and logged["halted_at_check"] and logged["block_nodes"]==0,"QMP signal")
        console=pinned(directory/"guest-console.log",run["console_sha256"]).decode(errors="replace")
        report.update(console_sha256=run["console_sha256"],linux=cpu_proof(console,4),
                      guest_times=run.get("guest_time_seconds"),qemu_exit=run.get("qemu_exit_code"),
                      internal_errors=run.get("internal_errors"))
    return report


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("--folder",default="candidate-41b-ram-smp")
    p.add_argument("--seal",required=True)
    p.add_argument("--completed",action="store_true")
    args=p.parse_args()
    print(json.dumps(inspect(args.folder,args.seal,args.completed),indent=2))
