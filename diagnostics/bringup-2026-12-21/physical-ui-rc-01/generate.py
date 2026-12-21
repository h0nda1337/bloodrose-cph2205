"""Derive only the embedded RC/prop assets for a RAM-only CPH2205 #22 UI trial."""
from argparse import ArgumentParser
from hashlib import sha256
import json
from pathlib import Path
import re
import sys

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
VM = ROOT/'recovery-volume-bundle-01/handoff/ram14/framework-advance-01/candidate-38-ram-netd'
PHONE = ROOT/'bootanimation-cpu-pipeline-01/launcher-01'
HEADER = 'handoff/bootstrap_assets.generated.h'
OUT = HERE/'bootstrap_assets.generated.h'
RECEIPT = HERE/'assets.json'
PIN_PHONE = '491d4e0fe20f77bd3b285415fc915143549f392bd7e7ad18cdc2061f73104bc3'
PIN_VM = 'fc9c4ac957acfa3fbff399b21289f9bcbdda8be9d284d0d73e88c8c6e05a8686'
PIN_VM_HEADER = '778637b8389a154d9237b8a7fdfcc86fff01a22946b3e1dad2bd2c33d7834cd5'
PIN_POLICY = 'ec2dda32dc75b88ac539b8de52eef6f9d7a4b09c1154cf7c8162422dcb36d7e1'
INIT = 'bloodrose/init.rc'
ZYGOTE = 'bloodrose/zygote.rc'
PROP = 'vendor/build.prop'
CPU = 'vendor/etc/task_profiles.json'
PRODUCT = 'product/etc/build.prop'
COMMON = b'import /bloodrose/hidl.rc\n'
VIRTUAL = b'property:ro.boot.hardware=bloodrose_virt'
PHYSICAL = b'property:ro.boot.init_rc=/bloodrose/init.rc && property:ro.boot.prjname=20295'
START = b'on bloodrose-zygote-start && ' + PHYSICAL + b'\n    start netd\n    start zygote\n    start zygote_secondary\n'
MARKERS = (b'\non property:service.bootanim.exit=1 && property:init.svc.bootanim=stopped && ' + PHYSICAL +
           b'\n    write /dev/kmsg "<7>BLOODROSE_BOOTANIM_EXIT_STOPPED"\n'
           b'\non property:sys.boot_completed=1 && ' + PHYSICAL +
           b'\n    write /dev/kmsg "<7>BLOODROSE_ANDROID_BOOT_COMPLETED"\n')


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def digest(data):
    return sha256(data).hexdigest()


def pinned(path, expected):
    data = path.read_bytes()
    require(digest(data) == expected, 'Unexpected input '+str(path))
    return data


TOOLS = ROOT/'android-cpu-groups-01'
pinned(TOOLS/'profiles.py','22893dae9a6cf80b0d2a0451f0c6e65b6e03f11cf2d720813ea374f1288a9ec5')
sys.path.insert(0, str(TOOLS))
from profiles import decode, encode


def inventory(values):
    return {name:dict(bytes=len(data),sha256=digest(data)) for name,data in values.items()}


def inputs():
    compiled = json.loads(pinned(PHONE/'compile.json', PIN_PHONE))
    vm = json.loads(pinned(VM/'prepared.json', PIN_VM))
    require(compiled['display_report']['kernel_build'] == 22 and compiled['policy_sha256'] == PIN_POLICY,
            'Unexpected physical baseline')
    pinned(ROOT/'drm-cadence-01/policy-01/cadence.policy30', PIN_POLICY)
    require(all(vm[k] is True for k in ['framework_probe','health_hal','full_product','ram_installd',
                                        'ram_asec','ram_rollback','silent_boot_diagnostic']), 'VM profile')
    proof = json.loads(pinned(VM/'netd-check.json','6751ee4be7cd12ef77f19f87722cc24a1d080d90a975337fabe6ee47184d1121'))
    require(proof['target'] == VM.name and proof['prepared_sha256'] == PIN_VM, 'VM proof mismatch')
    pinned(VM/'offline.json', proof['offline_sha256'])
    pins = compiled['pinned_source_sha256']
    entry = 'handoff/ram14/physical_entry.h'
    guards = pinned(PHONE/'source'/entry,pins[entry])
    require(all(x in guards for x in (b'androidboot.prjname=20295',b'androidboot.init_rc=/bloodrose/init.rc',
                                       b'cph2205.recovery=1',b'bloodrose.vm=',b'enforcing=1')),
            'Expected reviewed #22 cmdline checks')
    old = decode(pinned(PHONE/'source'/HEADER, pins[HEADER]))
    guest = decode(pinned(VM/'source'/HEADER, PIN_VM_HEADER))
    require(inventory(guest) == vm['assets'] and set(old) == set(guest) | {CPU, PRODUCT},
            'Embedded asset inventory')
    require({k for k in guest if old[k] != guest[k]} ==
            {INIT,ZYGOTE,'bloodrose/storage.rc',PROP}, 'Unexpected #22 vs VM asset changes')
    return old, guest


def physical_actions(guest_init):
    """Keep VM service starts. Omit the four VM-only shell polling/crash observers."""
    prefix, shared = guest_init.split(COMMON)
    for start,end in [(b'    start bloodrose-volume-state\n',b'import /system/etc/init/lmkd.rc\n'),
                      (b'    start bloodrose-installer-state\n',b'import /vendor/etc/init/android.hardware.health-service.example.rc\n')]:
        require(prefix.count(start) == prefix.count(end) == 1, 'Unexpected diagnostic boundaries')
        before,tail = prefix.split(start)
        excluded,after = tail.split(end)
        require(all(line.startswith((b'    ', b'service bloodrose-', b'on property:init.svc.zygote=restarting'))
                    for line in excluded.splitlines() if line), 'Non-observer in excluded block')
        prefix = before + b'\n' + end + after
    prefix, last = prefix.split(b'    start bloodrose-health-state\n')
    require(last.count(b'\nservice ') == 1 and b'\nservice bloodrose-health-state ' in last and
            b'/system/bin/sh' not in prefix and prefix.count(VIRTUAL) == 3, 'Unexpected Health observer')
    prefix = b'\n'.join(line for line in prefix.splitlines() if not line.startswith(b'#')) + b'\n\n'
    return prefix.replace(VIRTUAL,PHYSICAL), shared


def derive(old, guest):
    cpu, shared = old[INIT].split(COMMON)
    actions, suffix = physical_actions(guest[INIT])
    require(shared == suffix and guest[ZYGOTE].count(VIRTUAL)==3, 'Changed shared RC or VM conditions')
    require(guest[PROP].startswith(old[PROP]), 'Vendor defaults changed')
    props = guest[PROP].split(b'\n',1)[1]
    result = {k:v for k,v in old.items() if k != PRODUCT}
    result[INIT] = cpu + actions + COMMON + shared + MARKERS
    result[ZYGOTE] = guest[ZYGOTE].replace(VIRTUAL,PHYSICAL)
    result[PROP] = b'# Temporary Android 14 vendor in RAM on the CPH2205 recovery test.\n' + props
    validate(old, guest, result)
    return result


def validate(old, guest, result):
    require(list(result) == [k for k in old if k!=PRODUCT] and list(result)[0]==INIT and
            {k for k in result if result[k]!=old[k]} == {INIT,ZYGOTE,PROP},
            'Only three assets may change and the synthetic product property must be absent')
    cpu, shared = old[INIT].split(COMMON)
    init, zygote = result[INIT],result[ZYGOTE]
    require(init.startswith(cpu) and init.endswith(COMMON + shared + MARKERS), 'CPU, graphics or marker change')
    require(result[PROP].split(b'\n',1)[1] == guest[PROP].split(b'\n',1)[1] and
            result[PROP].endswith(b'ro.zygote=zygote64_32\npm.dexopt.first-boot=skip\n'), 'Unexpected properties')
    require(zygote == guest[ZYGOTE].replace(VIRTUAL, PHYSICAL) and zygote.count(START)==1 and
            b'    wait_for_prop odsign.verification.done 1\n    mkdir /data/misc/net 0750 root shell\n'
            b'    trigger load_bpf_programs\n    trigger bloodrose-zygote-start\n' in zygote,
            'Altered BPF / netd / zygote order')
    require(init.count(PHYSICAL)==5 and zygote.count(PHYSICAL)==3 and
            not any(b'bloodrose_virt' in v or b'bloodrose.vm=' in v for v in result.values()),
            'Expected recovery gates and no virtual identity')
    require(b'on property:servicemanager.ready=true && '+PHYSICAL in init and
            b'on property:apexd.status=ready && '+PHYSICAL in init and
            b'on early-init && '+PHYSICAL in init, 'Incorrect physical action gates')
    prefix = init[len(cpu):].split(COMMON)[0]
    require(all(prefix.count(b'    start '+s+b'\n') == 1 for s in
                (b'vold',b'storaged',b'lmkd',b'installd',b'vendor.health-default')), 'Missing service')
    require(b'/system/bin/sh' not in prefix and
            [l for l in prefix.splitlines() if l.startswith(b'    mount ')]==
            [b'    mount none /data/data /data/user/0 bind'], 'Unexpected diagnostic or mount')
    for key,value in result.items():
        if key.endswith('.rc'):
            require(not re.search(rb'(?m)^\s*(?:mount_all|class_start|insmod|swapon_all|setenforce|'
                                  rb'setprop\s+(?:ro\.boot\.|sys\.boot_completed|service\.bootanim\.exit|sys\.powerctl))'
                                  rb'|/dev/block/|/by-name/|/userdata\b|/persist/', value), 'Unsafe action in '+key)
    expected,_ = physical_actions(guest[INIT])
    require(prefix==expected,'Unexpected donor prelude')


def check_imports(values):
    # Compare system imports with the pinned EROFS inventory. The HALs are
    # external volume dependencies, not assets embedded in the generated RC.
    inventory_path = ROOT/'erofs-vndk31-tar-03/candidate-inventory.json'
    rows = json.loads(pinned(inventory_path,'3a7c63d0e134d52273ff7659006c8a630921904ae28df8ed7933f74ce40f3885'))['entries']
    pending, visited, vendor, system = [INIT], set(), set(), set()
    while pending:
        key = pending.pop()
        require(key not in visited, 'Unexpected duplicate local RC import '+key)
        visited.add(key)
        for name in re.findall(r'^import /([^\s]+)$', values[key].decode('ascii'), re.M):
            if name.startswith('bloodrose/'):
                pending.append(name)
            elif name.startswith('system/'):
                pinned(ROOT/'donor-metadata/system_a/system_a'/name,rows[name]['sha256'])
                system.add(name)
            elif name.startswith('vendor/'):
                vendor.add(name)
            else:
                raise ValueError('Unexpected import '+name)
    require(visited == {k for k in values if k.endswith('.rc')} and len(system)==16 and
            vendor == {'vendor/etc/init/'+n+'.rc' for n in ['allocator','hwc3','android.hardware.health-service.example']},
            'Unexpected init dependency list')
    return dict(local_rc=len(visited), direct_system_imports=sorted(system), required_vendor_imports=sorted(vendor))


def build():
    old,guest = inputs()
    result = derive(old,guest)
    header = encode(result)
    require(decode(header)==result and encode(decode(header))==header, 'Header round trip')
    report = dict(scope='Only embedded RC, properties and profiles. No launcher, recovery or device verification.',
                  phone_compile_sha256=PIN_PHONE, vm_prepared_sha256=PIN_VM, vm_header_sha256=PIN_VM_HEADER,
                  physical_policy_sha256=PIN_POLICY, header_sha256=digest(header), header_bytes=len(header),
                  assets=inventory(result), imports=check_imports(result),
                  changed=[INIT,ZYGOTE,PROP], removed=[PRODUCT], physical_condition=PHYSICAL.decode(),
                  required_external=['Read-only full product with etc/build.prop and media/bootanimation.zip',
                                     'Vendor graphics, framework overlay, Health service and matching VINTF',
                                     'RAM-only fstab selected by the physical environment',
                                     'Existing #22 namespace, disk inventory, timeout and enforcing guards'],
                  evidence_limits='Debug kmsg markers are not transmitted by BRCPU/1 and do not establish visible UI.')
    return header,(json.dumps(report,indent=2)+'\n').encode('ascii')


if __name__=='__main__':
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('--write',action='store_true',help='Create assets only in the generator directory')
    args=parser.parse_args()
    header,receipt = build()
    for path,data in ((OUT,header),(RECEIPT,receipt)):
        if args.write and not path.exists():
            with path.open('xb') as f:
                f.write(data)
        require(not path.is_symlink() and path.read_bytes()==data, 'Missing or different output '+path.name)
    print(json.dumps(dict(header_sha256=digest(header),receipt_sha256=digest(receipt),assets=len(decode(header)))))
