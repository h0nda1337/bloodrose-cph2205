"""Read-only WSL check of the VM 35 netd failure and stock dependencies."""
import ctypes as c
from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from zipfile import ZipFile

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parents[1]
VM = ROOT / 'recovery-volume-bundle-01/handoff/ram14/framework-advance-01/candidate-35-ram-art'
EROFS = ROOT / 'erofs-vndk31-tar-03'
TREE = Path('/opt/bloodrose/erofs-vndk31-01/tree-vndk31/system')
KERNEL = ROOT / 'kernel-build/kernel14-recovery-ram-01'
sys.path[:0] = [str(ROOT/'android-cpu-groups-01'), str(ROOT/'recovery-volume-bundle-01/handoff/transition')]
from profiles import decode
from audit_transition import POLICY, POLICY_SHA, AccessDecision, bind


def require(ok, message):
    if not ok:
        raise RuntimeError(message)


def pinned(path, digest):
    data = path.read_bytes()
    require(sha256(data).hexdigest() == digest, str(path))
    return data


def policy_checks():
    """Query the file only. Never read or change the host's active policy."""
    pinned(POLICY, POLICY_SHA)
    lib, libc = c.CDLL('libsepol.so.2'), c.CDLL('libc.so.6')
    load = bind(lib, 'sepol_set_policydb_from_file', [c.c_void_p], c.c_int)
    fp = bind(libc, 'fopen', [c.c_char_p, c.c_char_p], c.c_void_p)(bytes(POLICY), b'rb')
    require(fp, 'Missing policy')
    try:
        require(load(fp) == 0, 'Invalid policy')
    finally:
        bind(libc, 'fclose', [c.c_void_p], c.c_int)(fp)
    ctx = bind(lib, 'sepol_context_to_sid', [c.c_char_p, c.c_size_t, c.POINTER(c.c_uint32)], c.c_int)
    cls = bind(lib, 'sepol_string_to_security_class', [c.c_char_p, c.POINTER(c.c_uint16)], c.c_int)
    bit = bind(lib, 'sepol_string_to_av_perm', [c.c_uint16, c.c_char_p, c.POINTER(c.c_uint32)], c.c_int)
    calc = bind(lib, 'sepol_compute_av', [c.c_uint32, c.c_uint32, c.c_uint16, c.c_uint32,
                                         c.POINTER(AccessDecision)], c.c_int)

    def sid(domain, role='r'):
        val, name = c.c_uint32(), f'u:{role}:{domain}:s0'.encode()
        require(ctx(name, len(name) + 1, c.byref(val)) == 0 and val.value, domain)
        return val.value

    probes = [
        'init bpfloader process transition', 'init netd process transition',
        'bpfloader bpfloader_exec file entrypoint', 'netd netd_exec file entrypoint',
        'init fs_bpf filesystem mount', 'init sysfs dir mounton',
        'bpfloader bpf_progs_loaded_prop property_service set', 'netd bpf_progs_loaded_prop file read',
        'netd net_data_file file create', 'netd cgroup_v2 dir open',
        'netd netd_service service_manager add', 'netd dnsresolver_service service_manager add',
        'netd system_net_netd_service service_manager add', 'system_server netd_service service_manager find',
        'system_server netd binder call',
    ]
    for probe in probes:
        src, dst, kind, perm = probe.split()
        role = 'r' if kind in ('process', 'binder') else 'object_r'
        typ, mask, answer = c.c_uint16(), c.c_uint32(), AccessDecision()
        require(cls(kind.encode(), c.byref(typ)) == 0 and bit(typ, perm.encode(), c.byref(mask)) == 0
                and calc(sid(src), sid(dst, role), typ, mask, c.byref(answer)) == 0
                and answer.allowed & mask.value, probe)
    return len(probes)


def inspect_apex(data, files):
    with ZipFile(BytesIO(data)) as z:
        payload = z.read('apex_payload.img')
    fd = os.memfd_create('read-only-apex-audit')
    try:
        require(os.write(fd, payload) == len(payload), 'Incomplete APEX')
        for path, digest in files.items():
            blob = subprocess.check_output(['debugfs', '-R', 'cat '+path, '/proc/self/fd/'+str(fd)],
                                           pass_fds=(fd,), stderr=subprocess.PIPE)
            require(sha256(blob).hexdigest() == digest, path)
            if path.endswith('updatable.so'):
                for marker in (b'bpf.progs_loaded', b'/sys/fs/cgroup', b'/sys/fs/bpf/netd_shared/'):
                    require(marker in blob, str(marker))
    finally:
        os.close(fd)


def donor():
    report = json.loads(pinned(EROFS/'rebuild-report.json',
                               '04f58fcea46f53bf44d4e88cc0f836884d0276ac2335159cb50614177e9ca9a1'))
    inventory = json.loads(pinned(EROFS/'candidate-inventory.json',
                                  '3a7c63d0e134d52273ff7659006c8a630921904ae28df8ed7933f74ce40f3885'))
    pins = pinned(VM/'source/volume_pins.h', '7d16d67f60a65419c6481a23e63bbcca70f88168c3ce6a37d8f32cac2f3cdc14')
    require(inventory['complete'] and report['candidate_sha256'].encode() in pins, 'Volume mismatch')
    entries = inventory['entries']

    def read(name):
        return pinned(TREE/name, entries['system/'+name]['sha256'])

    for exe in ('netd', 'bpfloader'):
        elf = read('bin/'+exe)
        rc = read('etc/init/'+exe+'.rc')
        require(elf[18:20] == b'\xb7\0' and f'service {exe} /system/bin/{exe}'.encode() in rc
                and b'\n    updatable' in rc, exe)
        require(entries['system/bin/'+exe]['selinux'] == f'u:object_r:{exe}_exec:s0', exe+' context')
    require(b'reboot_on_failure reboot,bpfloader-failed' in read('etc/init/bpfloader.rc'), 'Stock failure action')
    for name in ('iptables-restore', 'ip6tables-restore'):
        require(entries['system/bin/'+name]['target'] == 'iptables', name)
    read('bin/iptables')
    require(json.loads(read('etc/cgroups.json'))['Cgroups2']['Path'] == '/sys/fs/cgroup', 'cgroup2')
    init = read('etc/init/hw/init.rc')
    require(b'mount bpf bpf /sys/fs/bpf nodev noexec nosuid' in init and
            b'mkdir /data/misc/net 0750 root shell' in init and
            init.index(b'trigger load_bpf_programs') < init.index(b'trigger zygote-start') and
            init.count(b'start netd\n    start zygote\n    start zygote_secondary') == 3, 'Stock boot order')
    require(b'onrestart restart netd' in read('etc/init/hw/init.zygote64.rc'), 'Restart hook')
    inspect_apex(read('apex/com.google.android.resolv.apex'), {
        '/lib64/libnetd_resolv.so': '9a8a47b392e65167b6c2a00681191465239e3859f30d93c4d2e27be9d68ea08c'})
    inspect_apex(read('apex/com.google.android.tethering.apex'), {
        '/lib64/libnetd_updatable.so': '2b65c4f4f7a25d19c73bcfa861492958e7a95b8e91ed0adbe3c1ed748a394a73',
        '/etc/bpf/netd_shared/netd.o': 'b17fd7ae1e6d498519926ce36a8d3dede475cb458337825a5055ed8e2e7012fc'})


def guest():
    receipt = json.loads(pinned(VM/'prepared.json', '2f2b498b711706fb324fa0750c11cdf024308459c61e3fb06f9c9acd6c8c2940'))
    require(json.loads((VM/'archive.json').read_bytes())['policy_sha256'] == POLICY_SHA, 'Policy pin')
    header = pinned(VM/'source/handoff/bootstrap_assets.generated.h',
                    'd46a7e69b7053906468a90de5c2c1ccb4f678048746e47d0a79adce38bcccc51')
    assets = decode(header)
    for name, data in assets.items():
        require(receipt['assets'][name]['sha256'] == sha256(data).hexdigest(), name)
    rc = b'\n'.join(v for k, v in assets.items() if k.endswith('.rc'))
    require(not re.search(rb'netd|bpfloader|/sys/fs/bpf|/data/misc/net\b', rc), 'Changed bootstrap')
    require(b'wait_for_prop odsign.verification.done 1\n    start zygote\n    start zygote_secondary'
            in assets['bloodrose/zygote.rc'], 'Unrecognized start block')
    pinned(KERNEL/'Image', '65491815bb01cd97ce6ed94148831a5fc8b96d673a23e3a897285b9d89fd0ab4')
    config = pinned(KERNEL/'candidate.config', '724f56e7356618243131b452838ac23d96eebfb2e31f4cf2ec00a3f9ef27c15f')
    for feature in 'BPF_SYSCALL BPF_JIT CGROUP_BPF NET_CLS_BPF NET_ACT_BPF NETFILTER_XT_MATCH_BPF IP_NF_IPTABLES IP6_NF_IPTABLES'.split():
        require(f'CONFIG_{feature}=y'.encode() in config.splitlines(), feature)


def evidence():
    path = VM/'guest-console.log'
    if not path.is_file():
        path = Path(json.loads((VM/'live-paths.json').read_bytes())['linux_console_path'])
        require(re.fullmatch(r'/tmp/br-ram14-runtime-[a-z0-9_-]+/guest-console.log', str(path))
                and path.resolve() == path, 'Unexpected live log path')
    lines = path.read_text(errors='replace').splitlines()
    matches = {}
    for needle in ("action=SetupCgroups (<Builtin Action>:0)", 'Successfully mounted package /system/apex/com.google.android.resolv.apex',
                   'Successfully mounted package /system/apex/com.google.android.tethering.apex', "starting service 'logd'",
                   "starting service 'zygote'", 'WATCHDOG KILLING SYSTEM PROCESS', 'android.net.util.NetdService.get(',
                   'NetworkManagementService.connectNativeNetdService(', 'service netd not found'):
        matches[needle] = next(i for i, line in enumerate(lines, 1) if needle in line)
    require(list(matches.values()) == sorted(matches.values()), 'Unexpected event order for #35')
    return matches


if __name__ == '__main__':
    guest()
    donor()
    print(json.dumps(dict(scope='VM35 only, offline checks', allowed_policy_vectors=policy_checks(),
                          log_lines=evidence()), indent=2))
