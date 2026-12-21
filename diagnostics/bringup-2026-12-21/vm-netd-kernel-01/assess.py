"""Read VM 35 input snapshots, embedded .rc files, donor APEXes, kernel #14 and offline SELinux. JSON on stdout."""
from hashlib import sha256
import gzip
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from zipfile import ZipFile

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parent.parent
HANDOFF = ROOT / 'recovery-volume-bundle-01/handoff'
LAB = HANDOFF / 'ram14/framework-advance-01'
VM = LAB / 'candidate-35-ram-art'
KERNEL = ROOT / 'kernel-build/kernel14-recovery-ram-01'
KSRC = Path('/opt/bloodrose/build/selinux-xattr-kernel-11/source')
EROFS = ROOT / 'erofs-vndk31-tar-03'
TREE = Path('/opt/bloodrose/erofs-vndk31-01/tree-vndk31')
sys.path[:0] = [str(ROOT/'drm-cadence-01'), str(HANDOFF/'transition'), str(LAB)]
from check_access import query
from audit_transition import POLICY, POLICY_SHA
from prepare_advance import embedded, read, require

BUILD = '87e572ebd5532a5894db065dd9c9f2e035b81b1dd51f9e6f922f7d84ebb8e897'
ART = '0c442b74fcffb1945f3c8c2fbd6c072a492b7ea642a0408305f70cf61a4cb303'
PROVENANCE = '2eef01bef26c4429abf6ae0a060b81e2cbd873d91b26e441d83353ceb8e01dd9'
CONTROL = '575278b153ec5dd94152e2a8c1b74d1bf55e48a69306c90f8b01783f1251c6c9'
FEATURES = """BPF BPF_SYSCALL BPF_JIT BPF_JIT_ALWAYS_ON BPF_EVENTS BPF_LSM DEBUG_INFO_BTF PERF_EVENTS
CGROUPS CGROUP_BPF SOCK_CGROUP_DATA NET_NS NET NET_SCHED NET_CLS_ACT NET_SCH_INGRESS
NET_CLS_BPF NET_ACT_BPF NETFILTER NETFILTER_NETLINK NETFILTER_XTABLES NETFILTER_XT_MATCH_BPF
NETFILTER_XT_MATCH_OWNER NETFILTER_XT_MATCH_QUOTA2 NETFILTER_XT_TARGET_IDLETIMER NETFILTER_XT_TARGET_MARK
NF_CONNTRACK NF_CT_NETLINK NF_NAT IP_NF_IPTABLES IP_NF_FILTER IP_NF_MANGLE IP_NF_NAT IP_NF_RAW
IP6_NF_IPTABLES IP6_NF_FILTER IP6_NF_MANGLE IP6_NF_RAW XFRM_USER XFRM_INTERFACE INET INET_DIAG
INET_DIAG_DESTROY INET_TCP_DIAG INET_UDP_DIAG IPV6 IP_MULTIPLE_TABLES IPV6_MULTIPLE_TABLES
DUMMY TUN ANDROID_BINDER_IPC ANDROID_BINDERFS SECURITY_SELINUX""".split()
SYMBOLS = """__arm64_sys_bpf bpf_prog_load bpf_prog_attach bpf_obj_pin_user cgroup_bpf_prog_attach
bpf_fs_type bpf_init bpf_jit_enable bpf_mt_v1 cgroup_setup_root inet_diag_register ipt_register_table
ip6t_register_table""".split()


def kernel():
    stamp = json.loads(read(KERNEL/'verification.json', BUILD))
    files = stamp["files"]
    for name,entry in files.items():
        data = read(KERNEL/name,entry["sha256"])
        require(len(data) == entry["bytes"], "Kernel size changed")
        if name == "Image":
            require(data.count(b"IKCFG_ST") == data.count(b"IKCFG_ED") == 1, "Missing IKCONFIG")
            embedded_config = gzip.decompress(data.split(b"IKCFG_ST",1)[1].split(b"IKCFG_ED",1)[0])
            require(embedded_config == (KERNEL/"candidate.config").read_bytes(), "Config differs from kernel")
    cfg = embedded_config.decode().splitlines()
    syms = {l.rsplit(' ',1)[-1] for l in (KERNEL/'System.map').read_text().splitlines()}
    require(all(f'CONFIG_{key}=y' in cfg for key in FEATURES) and set(SYMBOLS)<=syms,
            "Kernel inputs differ from review")
    inode = read(KSRC/'kernel/bpf/inode.c','36eb666054adbb8c1bd2065da34d437454ab01645135eb017cd11a58cf479c11')
    cap = read(KSRC/'include/linux/capability.h','81433bf3584cc665ac10336935338cebceff5c09231096172347ebdf95a9f668')
    require(b'sysfs_create_mount_point(fs_kobj, "bpf")' in inode and b'register_filesystem(&bpf_fs_type)' in inode
            and b'return capable(CAP_BPF) || capable(CAP_SYS_ADMIN);' in cap, "Different kernel source")
    extras = [s for s in cfg if re.match(r'^(?:# )?CONFIG_(?:CFG80211|IP6_NF_NAT|NF_TABLES|NETLINK_DIAG)(?:=| )',s)]
    return dict(files=files, source=stamp["source_tree"], built_in=FEATURES, symbols=SYMBOLS,
                other_options=extras, bpffs_mountpoint_created_in_source=True, ikconfig_matched=True)


def guest():
    seal = json.loads(read(VM/'art-check.json',ART))
    prepared = json.loads(read(VM/'prepared.json',seal['prepared_sha256']))
    archive = json.loads(read(VM/'archive.json','2720757dbe7e82110f68d159df9ae0ca355f51909a6c8fbd5d62d8479c2da4d2'))
    require(seal['physical'] is False and seal['target']==VM.name and prepared['framework_probe'] and
            archive['policy_sha256']==POLICY_SHA==seal['same_policy_sha256'] and
            archive['bundle_sha256']==prepared['bundle_sha256']==seal['same_bundle_sha256'] and
            archive['initrd_sha256']==seal['initrd_sha256'], 'Unexpected VM')
    read(POLICY, POLICY_SHA)
    elf = read(VM/'runtime-init',prepared['elf_sha256'])
    init = {}
    for name in prepared["assets"]:
        if not name.endswith('.rc'): continue
        data = embedded(VM,name,prepared)
        require(data in elf, "Missing rc asset "+name)
        init[name] = data.decode()
    actions = {k:[f"{i}: {s.strip()}" for i,s in enumerate(text.splitlines(),1) if
               re.match(r"^\s*(?:start |exec_start |trigger |import |mount bpf |mkdir /data/misc/net )",s)]
               for k,text in init.items()}
    omissions = ["netd.rc","bpfloader.rc","start netd","exec_start bpfloader","load_bpf_programs",
                 "/sys/fs/bpf","/data/misc/net "]
    require(all(token not in "\n".join(init.values()) for token in omissions) and
            "start zygote" in init["bloodrose/zygote.rc"], "Changed Android service selection")
    sources = {k:read(VM/'source'/k,pin) for k,pin in prepared["sources_sha256"].items() if k.startswith("handoff/")}
    require(b"/sys/fs/bpf" not in b"".join(sources.values()) and
            b"protections | MS_RDONLY" in sources["handoff/bootstrap.h"],"Unexpected bootstrap")
    return prepared,dict(seal=seal,rc_launch_lines=actions,not_in_embedded_rc=omissions)


def extract(apex, paths):
    # Linux memfd only. debugfs reads immutable ext4 files without mounts or an Android executable.
    fd = os.memfd_create("local-android-apex",os.MFD_CLOEXEC)
    try:
        with ZipFile(apex) as archive, archive.open("apex_payload.img") as f:
            while block := f.read(262144):
                require(os.write(fd,block)==len(block), "Short write to memory")
        result = {}
        for path in paths:
            blob = subprocess.check_output(["debugfs","-R","cat /"+path,"/proc/self/fd/"+str(fd)],
                                           pass_fds=(fd,),stderr=subprocess.DEVNULL)
            require(blob.startswith(b"\x7fELF"),"APEX ELF not found: "+path)
            result[path] = blob
        return result
    finally:
        os.close(fd)


def system(prepared):
    provenance = json.loads(read(EROFS/'provenance.json', PROVENANCE))
    pin, = [entry["sha256"] for entry in provenance["exported_evidence"] if entry["name"]=="candidate-inventory.json"]
    inventory = json.loads(read(EROFS/"candidate-inventory.json",pin))
    require(not inventory["errors"] and provenance['candidate_sha256']==prepared["volumes"]["system"]["sha256"],
            "Unknown system inventory")
    entries, seen = inventory["entries"], {}
    def donor(key):
        name = "system/"+key
        entry = entries[name]
        path = TREE/name
        require(entry["type"]=="regular" and path.resolve()==path, "Not a donor file: "+key)
        seen[key] = entry["sha256"]
        read(path,entry["sha256"])
        return path

    rc = {}
    terms = r'^(?:on (?:load_bpf_programs|zygote-start)|service (?:bpfloader|netd)|\s*(?:socket |onrestart |' \
            r'reboot_on_failure |mount bpf |mkdir /data/misc/net |trigger (?:load_bpf_programs|zygote-start)|' \
            r'start (?:netd|zygote)|exec_start bpfloader|capabilities |updatable|rlimit memlock))'
    for file in ("etc/init/hw/init.rc","etc/init/netd.rc","etc/init/bpfloader.rc","etc/init/hw/init.zygote64.rc"):
        rc[file] = [f"{i}: {line.strip()}" for i,line in enumerate(donor(file).read_text().splitlines(),1)
                    if re.match(terms,line)]
    require(json.loads(donor("etc/cgroups.json").read_text())["Cgroups2"]["Path"]=="/sys/fs/cgroup",
            "Unknown cgroup v2 root")
    deps = {}
    for binary in ("bpfloader","btfloader","netd","iptables"):
        path = donor("bin/"+binary)
        desc = subprocess.check_output(["aarch64-linux-gnu-readelf","-dW",path],text=True)
        needed = re.findall(r"Shared library: \[(.*?)\]",desc)
        require(needed and len(needed)==len(set(needed)), "Missing dynamic libraries")
        libs = {}
        for lib in needed:
            if lib in ("libnetd_updatable.so","libnetd_resolv.so"): continue
            key = "lib64/"+lib
            entry = entries["system/"+key]
            if entry["type"]=="symlink":
                require(lib in ("libc.so","libm.so","libdl.so") and
                        entry["target"]==os.readlink(TREE/"system"/key)=="/apex/com.android.runtime/lib64/bionic/"+lib,
                        "Unexpected bionic location")
            else: donor(key)
            libs[lib] = entry.get("target","/system/"+key)
        deps[binary] = dict(needed=needed,system_and_bionic=libs)
    modules = {}
    artifacts = {}
    for name,paths in (("resolv",["lib64/libnetd_resolv.so"]),
                       ("tethering",["lib64/libnetd_updatable.so","etc/bpf/netd_shared/netd.o"]),
                       ("runtime",["lib64/bionic/"+x for x in ("libc.so","libm.so","libdl.so")])):
        prefix = "com.android." if name=="runtime" else "com.google.android."
        items = extract(donor("apex/"+prefix+name+".apex"),paths)
        modules[name] = {p:sha256(b).hexdigest() for p,b in items.items()}
        artifacts.update(items)
    up = artifacts["lib64/libnetd_updatable.so"]
    netd = artifacts["etc/bpf/netd_shared/netd.o"]
    require({"libnetd_updatable.so","libnetd_resolv.so"} <= set(deps["netd"]["needed"])
            and b"Waited %ds for bpf.progs_loaded, still waiting..." in up and b"/sys/fs/cgroup\0" in up
            and all(key in netd for key in [b"cgroupskb/ingress/stats",b"cgroupskb/egress/stats",
                                            b"skfilter/allowlist/xtbpf",b"skfilter/denylist/xtbpf",
                                            b"cgroupsock/inet/create"]), "BPF requirements changed")
    paths = sorted(set(s.decode() for s in re.findall(rb'/sys/fs/bpf/netd_shared/[a-zA-Z_0-9]+',up)))
    require(len(paths)>=12, "Unknown netd BPF object set")
    loader = donor("bin/bpfloader")
    code = loader.read_bytes()
    instructions = subprocess.check_output(["aarch64-linux-gnu-objdump","-d","--start-address=0x10dac",
                                           "--stop-address=0x10dd8",loader],text=True)
    require(code[0x1769:].split(b"\0",1)[0] == b"bpf.progs_loaded" and code[0x15ff:0x1601]==b"1\0" and
            all(x in instructions for x in ("#0x769","#0x5ff","10dd4:","11SetProperty"))
            and b"/apex/com.android.tethering/etc/bpf/netd_shared/\0" in code,"Loader action differs")
    for file in ("etc/selinux/plat_property_contexts","etc/selinux/plat_service_contexts","bin/ip","bin/dnsmasq"):
        donor(file)
    for bin in ("iptables-restore","ip6tables-restore","ip6tables"):
        require(entries["system/bin/"+bin]["target"]=="iptables","Unknown iptables implementation")
    return dict(system_receipt_sha256=pin,donor_files=seen,rc_actions=rc,direct_dependencies=deps,apex_files=modules,
                netd_shared_paths=paths,loader_sets="bpf.progs_loaded=1",
                platform_bpf=sorted(k for k in entries if k.startswith("system/etc/bpf/") and k.endswith(".o")))


def policy():
    rules=[
     ("init", "object_r:sysfs", "dir", "mounton"),
     ("init", "object_r:fs_bpf", "filesystem", "mount"),
     ("init","r:bpfloader","process","transition"),
     ("init","r:netd","process","transition"),
     ("bpfloader","r:bpfloader","capability","sys_admin net_admin chown"),
     ("bpfloader","r:bpfloader","bpf","map_create prog_load map_read map_write prog_run"),
     ("bpfloader","object_r:fs_bpf","dir","search add_name write"),
     ("bpfloader","object_r:fs_bpf_netd_shared","dir","search add_name write create"),
     ("bpfloader","object_r:bpf_progs_loaded_prop","property_service","set"),
     ("netd","object_r:bpf_progs_loaded_prop","file","read open"),
     ("netd","r:netd","capability","net_admin net_raw"),
     ("netd","r:bpfloader","bpf","map_read map_write prog_run"),
     ("netd","object_r:fs_bpf_netd_shared","dir","search"),
     ("netd","object_r:fs_bpf_netd_shared","file","read write"),
     ("netd","object_r:netd_service","service_manager","add"),
     ("system_server","object_r:netd_service","service_manager","find"),
     ("shell","object_r:bpf_progs_loaded_prop","file","read open"),
     ("shell","object_r:netd_service","service_manager","find"),
     ("shell","object_r:fs_bpf_netd_shared","dir","search read open")]
    rules += [("netd","object_r:cgroup_v2","dir","search open read"),
              ("netd","object_r:dnsresolver_service","service_manager","add"),
              ("init","object_r:bpf_progs_loaded_prop","file","read open"),
              ("shell","object_r:init_service_status_private_prop","file","read open"),
              ("shell","r:servicemanager","service_manager","list")]
    return dict(policy_sha256=POLICY_SHA,individual_queries=query(POLICY,rules))


def logs(folder,prepared,kernel_info,run_pin=None):
    path = folder/"run.json"
    if not path.is_file():
        return dict(completed_receipt_available=False)
    record = path.read_bytes()
    run = json.loads(record)
    require((not run_pin or sha256(record).hexdigest()==run_pin) and run["attached_block_drives"]==0 and
            run["block_inventory_checked_before_cpu_start"] is True and run["prepared_sha256"]==prepared and
            run["kernel_sha256"]==kernel_info["files"]["Image"]["sha256"],"Unknown VM execution")
    lines = read(folder/"guest-console.log",run["console_sha256"]).decode(errors="replace").splitlines()
    patterns = dict(kernel_warning="Permission bpf in class capability2 not defined",
                    tethering_mounted=r"Successfully mounted package .*tethering.apex on /apex/com.android.tethering",
                    resolver_mounted=r"Successfully mounted package .*resolv.apex on /apex/com.android.resolv",
                    bpfloader_start="started service 'bpfloader' has pid ", netd_start="started service 'netd' has pid ",
                    netd_exec="sched_process_exec: filename=/system/bin/netd ",
                    bpfloader_exec="sched_process_exec: filename=/system/bin/bpfloader ",
                    netd_wait=r"(?i)wait.*(?:service|for).*\bnetd\b",
                    init_zygote="started service 'zygote' has pid ")
    groups = {k:[i for i,line in enumerate(lines,1) if re.search(regex,line)] for k,regex in patterns.items()}
    return dict(completed_receipt_available=True,run_sha256=sha256(record).hexdigest(),console_sha256=run['console_sha256'],
                event_lines=groups,netd_wait_samples=[lines[i-1][:175] for i in groups["netd_wait"][:2]])


if __name__=="__main__":
    prepared, launch = guest()
    k = kernel()
    seal = launch["seal"]
    summary = dict(scope="Offline VM prerequisites only. No guest start, netd readiness or connectivity claim.",
                   kernel=k,guest=launch,system=system(prepared),policy=policy(),
                   vm34=logs(LAB/"candidate-34-ram-long","4fd0731eed95d7f6df4a7ad19e9bdab42a86cb43721edfb878d178d2ecf24a38",k,CONTROL),
                   vm35=logs(VM,seal["prepared_sha256"],k))
    print(json.dumps(summary,indent=2))
