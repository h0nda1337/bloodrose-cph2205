"""Independent, sealed analysis of VM #39/#40 and the four-core static DT. Offline only."""
import gzip
import json
import re
from pathlib import Path
from build_dt import (HERE, ROOT, P, Q, BASE, SEAL, RAM, PANEL, PANEL_SHA, NAME, pinned,
                      require, reference, tree, verify_delta, verify_board, cell, sha)

K = ROOT / "kernel-build/kernel14-recovery-ram-01"
KERNEL = "65491815bb01cd97ce6ed94148831a5fc8b96d673a23e3a897285b9d89fd0ab4"
RUNNER = "d2efe9cf3d6d13d22488bee13de44cb05cc8c1ba8cec91b9cdcd73ff3789554f"
TARGET = "8bca8d478059e5797ac1119454acf20af2172625f3e979a4dd1dca5fb30145e0"
CHECK = "87f89588c9fadebc1465bf8b042483dcb129871ac64a924113c708a401168335"
CONFIG = "724f56e7356618243131b452838ac23d96eebfb2e31f4cf2ec00a3f9ef27c15f"
RUN39 = "f42df55aef5cf8eef16f771175c0615623c65b24b1dc382ea26866172d7672e3"


def lineage():
    start, attrs = tree(pinned(PANEL,PANEL_SHA))
    src=reference()
    before, attrs2=tree(src)
    require(attrs==attrs2,"Unexpected original DT header or reservation changes")
    verify_board(before,2)
    changed=sorted(k for k in set(before)|set(start) if before.get(k)!=start.get(k))
    expected={"/reserved-memory/panel@"+x for x in ("78000000","180000000")} | {
             "/chosen/framebuffer@"+x for x in ("78000000","180000000")} | {"/memory@40000000"}
    require(set(changed)==expected,"Non-RAM/panel alteration of board")
    for node in ("/reserved-memory/panel@", "/chosen/framebuffer@"):
        require(start[node+"78000000"]|{"reg":cell(1,0x80000000,0,0x9f6000)} == before[node+"180000000"],
                "Unexpected panel relocation")
    panel=pinned(PANEL.parent.parent/"panel_vm.py","15c78b569cdc7ca3f72285cd2e64e48dc85e14b6a93a9d360cbf54805dea7581")
    prep=pinned(RAM/"prepare_candidate.py","77e4ad29acc100bab3d99cd3c370680cc124488b9144a67bdb3c2715e5c4e973")
    require(b"'-cpu', 'cortex-a55', '-smp', '2'" in panel and b"dumpdtb={path}" in panel and
            b"shutil.copyfile(PANEL, destination)" in prep and b"def prepare_fdt" in prep,"Unknown panel generator")
    target=pinned(HERE/NAME,TARGET)
    check=json.loads(pinned(HERE/"dt-check.json",CHECK))
    require(verify_delta(src,target,4)==check["added_nodes_hex"] and check["sha256"]==TARGET and
            check["source_identical_after_removing_new_nodes"],"Wrong SMP result")
    return changed


def verify_kernel():
    raw=pinned(K/"Image",KERNEL)
    config=pinned(K/"candidate.config",CONFIG)
    i=raw.index(b"IKCFG_ST")+8
    require(gzip.decompress(raw[i:raw.index(b"IKCFG_ED",i)])==config, "IKCONFIG mismatch")
    needed={"SMP":"y","NR_CPUS":"32","ARM_PSCI_FW":"y","ARM_GIC_V3":"y","SCHED_MC":"y"}
    for key,value in needed.items():
        require(f"CONFIG_{key}={value}".encode() in config.splitlines(),"Missing "+key)
    return needed


def cpu_proof(console,n):
    require(f"smp: Brought up 1 node, {n} CPUs" in console and
            f"SMP: Total of {n} processors activated." in console, "Incomplete Linux SMP")
    secondary=[(int(i),int(mpidr,16)) for i,mpidr in
               re.findall(r"CPU(\d+): Booted secondary processor 0x([0-9a-f]+) ",console)]
    redistributors=[(int(i),int(idx),int(addr,16)) for i,idx,addr in
               re.findall(r"GICv3: CPU(\d+): found redistributor (\d+) region 0:0x([0-9a-f]+)",console)]
    require(sorted(secondary)==[(i,i) for i in range(1,n)],"Wrong Linux MPIDR activation")
    require(sorted(redistributors)==[(i,i,0x80a0000+0x20000*i) for i in range(n)],"Wrong GIC topology")
    return {"linux_cpus":n,"secondaries":sorted(secondary),"redistributors":sorted(redistributors)}


def require_qmp(results,n):
    require(isinstance(results,list) and len(results)==n,"Unexpected number of vCPUs")
    require(all(type(row.get("cpu-index")) is int and type(row.get("thread-id")) is int and
                row["thread-id"]>0 for row in results),"Malformed QMP processor")
    require(sorted(row["cpu-index"] for row in results)==list(range(n)) and
            len({row["thread-id"] for row in results})==n,"Unexpected CPU indexes or shared TCG workers")


def review():
    changes=lineage()
    kernel=verify_kernel()
    repeat=json.loads(pinned(Q/"repeat.json","7e64066be5f40cbc30a4fc67d6cf436408546bfa5f71d77082352e347e96f60f"))
    require(repeat["seal"]==SEAL and repeat["original"]==P.name and
            repeat["guest_changes"]==repeat["monitor_changes"]==[],"#40 is not a repeat")
    for folder in (P,Q):
        seal=json.loads(pinned(folder/"audio-check.json",SEAL))
        assets={k:pinned(folder/k,v) for k,v in seal["files"].items()}
        archive=json.loads(assets["archive.json"])
        prep=json.loads(assets["prepared.json"])
        offline=json.loads(assets["offline.json"])
        pinned(folder/"runtime-init",prep["elf_sha256"])
        require(prep["bundle_sha256"]==archive["bundle_sha256"] and
                prep["bundle_bytes"]==archive["bundle_bytes"]==3194830848 and
                prep["elf_sha256"]==archive["runtime_elf_sha256"] and
                archive["initrd_sha256"]==offline["initrd_sha256"]==seal["initrd"] and
                archive["policy_sha256"]==seal["policy"] and offline["immutable_image_count"]==5 and
                offline["dt"]["memory"]==[0x40000000,0x440000000] and
                offline["dt"]["framebuffer"]==[0x180000000,0x1809f6000] and
                offline["dt"]["geometry"]==[1080,2400,4352],"Unexpected sealed bounds")
        guest=pinned(folder/"source/handoff/ram14/guest_ram14.c",
                     prep["sources_sha256"]["handoff/ram14/guest_ram14.c"])
        recv=pinned(folder/"source/ram_volumes.h",prep["receiver_sha256"])
        runner=assets["run_candidate_34.py.snapshot"]
        require(sha(runner)==RUNNER and b"'-cpu', 'cortex-a55', '-smp', '2'" in runner and
                b"time.monotonic() < start + 1440" in runner and
                b"'-nodefaults', '-nic', 'none'" in runner and b"memory.get('base-memory')" in runner and
                b"monitor.execute('query-block')" in runner and b"monitor.execute('query-named-block-nodes')" in runner and
                b"deadline.tv_sec += 1080;" in guest and b".end = volume_now() + 300000" in guest and
                b"hash_update(&actual" in recv,"Runner, memory, disk or deadline mismatch")
    pos=0x60000000
    for part in seal["parts"]:
        require(part["start"]==pos and 0<part["bytes"]<=1024**3,"Gap or overlap")
        pos+=part["bytes"]
    require(pos==0x60000000+archive["initrd_bytes"]<0x180000000,"initrd ends outside expected range")
    run=json.loads(pinned(P/"run.json",RUN39))
    require(run["initrd_ram_range_confirmed"]==[0x60000000,pos] and
            run["kernel_sha256"]==KERNEL and run["initrd_sha256"]==seal["initrd"] and
            run["block_inventory_checked_before_cpu_start"] and run["attached_block_drives"]==0,"#39 mismatch")
    console=pinned(P/"guest-console.log",run["console_sha256"]).decode(errors="replace")
    require(json.loads(pinned(P/"user-pause.json","af98b88916ee06d6769059715083c923ae645f97f05355e1be6cb5f4634578a3"))["manual_stop"],
            "Unacknowledged pause")
    host=json.loads(pinned(HERE/"host.json","8ebec932ec39dda015b8a0e60e6e312e7cf9de96d4e16eee8afa644dc97e8365"))
    return {"base_panel_sha256":PANEL_SHA,"changes_from_panel_to_39":changes,"dt39_and_40_sha256":BASE,
            "dt4_sha256":TARGET,"kernel14_sha256":KERNEL,"kernel_config":kernel,"monitor39_and_40_sha256":RUNNER,
            "initrd_sha256_from_receipts":seal["initrd"],"policy_sha256":seal["policy"],
            "initrd_range":[0x60000000,pos],"ram_range":offline["dt"]["memory"],
            "framebuffer_range":offline["dt"]["framebuffer"],"geometry":offline["dt"]["geometry"],
            "deadlines_seconds":{"staging_guest":300,"observation_guest":1080,"observation_host":1440},
            "previous_39_manual_stop":True,"previous_39_early_boot_seconds":run["guest_time_seconds"],
            "previous_39_cpu_evidence":cpu_proof(console,2),
            "previous_39_cpuset_warning_count":console.count("failed to open /dev/cpuset/foreground/tasks"),
            "wsl_snapshot_during_40":host,"static_only":True,"new_vm_started":False}


if __name__=="__main__":
    print(json.dumps(review(),indent=2))
