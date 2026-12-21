"""Offline SDK emulator KeyMint audit against the recorded BloodRose #34 guest."""
from argparse import ArgumentParser
from contextlib import contextmanager
import ctypes as c
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from tempfile import TemporaryDirectory
from xml.etree import ElementTree as ET
from zipfile import ZipFile

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
SDK = ROOT/'software-hwc-cuttlefish-01/sdk34-vendor.raw'
SDK_SHA = 'f7490e75e6c382d43a663a378dac346eb4ed84ae7aab351a4171c7c46edc8ea7'
SYS = Path('/opt/bloodrose/erofs-vndk31-01/tree-vndk31/system')
VM = ROOT/'recovery-volume-bundle-01/handoff/ram14/framework-advance-01/candidate-34-ram-long'
OVERLAY = ROOT/'vm-storage-config-01/overlay/cf14-17088453-simpledrm-vendor.erofs.img'
SERVICE = 'android.hardware.security.keymint-service'
EXE = '/bin/hw/'+SERVICE
PRIVATE = 'libkeymint.so'
API = 'android.hardware.security.keymint-V3-ndk.so'
POLICY_PIN = '1046a2188797dacf31fa786dad2cd2f84aff9d6d5f95946729e060af713c27be'
sys.path[:0] = [str(ROOT/'android-cpu-groups-01'),str(ROOT/'recovery-volume-bundle-01/handoff/transition')]
from profiles import decode
from audit_transition import POLICY, AccessDecision, bind


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def sha(data):
    return sha256(data).hexdigest()


def pinned(path, pin):
    b = path.read_bytes()
    require(sha(b)==pin, 'Unexpected input '+str(path))
    return b


def run(argv, fds=()):
    return subprocess.check_output(argv, pass_fds=fds, stderr=subprocess.PIPE,
        env=dict(os.environ, LC_ALL='C', JAVA_TOOL_OPTIONS='-XX:+PerfDisableSharedMem'))


@contextmanager
def memory(data):
    fd = os.memfd_create('static_inspection')
    try:
        require(os.write(fd,data)==len(data), 'Short memory copy')
        yield fd, f'/proc/self/fd/{fd}'
    finally:
        os.close(fd)


def read_sdk(path, action='cat'):
    return run(['debugfs','-R',action+' '+path,SDK])


def xattr(name):
    val = re.search(rb'security.selinux \(\d+\) = "(u:object_r:[a-zA-Z0-9_]+:s0)',read_sdk(name,'ea_list'))
    require(val is not None, 'Missing label for '+name)
    return val[1].decode()


@contextmanager
def apex(name,pin):
    path = SYS/'apex'/name
    pinned(path,pin)
    with ZipFile(path) as z, memory(z.read('apex_payload.img')) as (fd,dev):
        yield lambda path: run(['debugfs','-R','cat '+path,dev],(fd,))


def android_constants():
    path = SYS/'framework/framework.jar'
    pinned(path,'89c92434e189f16a290ed5c1e836a1cce06645eb83c3aa3870500b027635a61e')
    with ZipFile(path) as z:
        dex = z.read('classes2.dex')
    require(sha(dex)=='d8b855caa979f1699e11979dfc180e54f5a9227f008b5f3dc15c723d51821a07','Changed DEX')
    package = 'android/hardware/security/keymint/'
    with memory(dex) as (fd,file), TemporaryDirectory(dir=HERE) as td:
        run(['baksmali','disassemble','-j','1','--classes','L'+package+'SecurityLevel;,L'+package+
             'KeyMintHardwareInfo;','-o',td,file],(fd,))
        fields = (Path(td)/package/'SecurityLevel.smali').read_text()
        info = (Path(td)/package/'KeyMintHardwareInfo.smali').read_text()
    values = {k:int(v,16) for k,v in re.findall(r'([A-Z_]+):I = 0x([0-9a-f]+)',fields)}
    require(values['SOFTWARE']==0 and values['TRUSTED_ENVIRONMENT']==1 and values['STRONGBOX']==2,
            'Unexpected framework constants')
    writer = info.split(' writeToParcel(',1)[1].split('.end method',1)[0]
    require(0 < writer.index('->versionNumber:I') < writer.index('->securityLevel:I')
            < writer.index('->keyMintName:'), 'Different KeyMintHardwareInfo field order')
    return values


def host_elf(binary, *args):
    with memory(binary) as (fd,file):
        return run([*args,file],(fd,)).decode()


def inspect_elf(binary):
    require(binary[:6]==b'\x7fELF\x02\x01' and binary[16:20]==b'\x03\x00\xb7\x00','Expected AArch64 ET_DYN')
    lines = host_elf(binary,'readelf','-Wld','--dyn-syms')
    needed = re.findall(r'Shared library: \[([^]]+)\]',lines)
    exported, imported = set(), set()
    for line in lines.splitlines():
        # Bionic has STT_GNU_IFUNC exports. Host readelf splits the type into three fields.
        fields = line.replace('<OS specific>: 10','IFUNC').split()
        if len(fields)<8 or not fields[0].endswith(':') or fields[4] not in ('GLOBAL','WEAK'):
            continue
        if fields[6]=='UND':
            if fields[4]=='GLOBAL':
                imported.add(fields[7])
        elif fields[5] in ('DEFAULT','PROTECTED'):
            sym = fields[7]
            exported.add(sym.replace('@@','@'))
            if '@@' in sym:
                exported.add(sym.split('@@')[0])
    return needed, exported, imported


def inspect_paths(exe, lib, ndk):
    """Check the reviewed argument, constructor, output and parcel path on the pinned build."""
    def code(data):
        lines = host_elf(data,'aarch64-linux-gnu-objdump','-Cd','--no-show-raw-insn')
        return {int(m[1],16):' '.join(m[2].split('//')[0].split()) for m in
                re.finditer(r'(?m)^\s*([0-9a-f]+):\s+([^\n]+)',lines)}
    def check(inst, marks):
        for address, token in marks.items():
            require(token in inst[address], 'Changed reviewed instruction: '+hex(address))
    service, device, api = map(code,(exe,lib,ndk))
    check(service,{0x10b10:'sub x0, x29, #0x1c',0x10b18:'stur wzr, [x29, #-28]',
                   0x10b1c:'bl 10c30',0x10c54:'mov x20, x0',0x10c70:'ldr w1, [x20]',
                   0x10c78:'AndroidKeyMintDevice::AndroidKeyMintDevice',
                   0x10fd4:'AndroidSecureClock::AndroidSecureClock',
                   0x11330:'AndroidSharedSecret::AndroidSharedSecret',
                   0x1168c:'AndroidRemotelyProvisionedComponentDevice::AndroidRemotelyProvisionedComponentDevice'})
    check(device,{0x173a8:'mov w20, w1',0x173b0:'mov x19, x0',0x17404:'mov w2, w20',
                  0x17408:'PureSoftKeymasterContext::PureSoftKeymasterContext',
                  0x175f0:'str w20, [x19, #96]',0x178c8:'mov w8, #0x3',0x178d0:'str w8, [x1]',
                  0x178d4:'ldr w8, [x0, #96]',0x178dc:'str w8, [x1, #4]',
                  0x178e0:'adrp x1, 8000',0x178e4:'add x1, x1, #0xf97',
                  0x178f0:'adrp x1, 9000',0x178f4:'add x1, x1, #0x156'})
    check(api,{0x1ab4c:'mov w9, #0x3',0x1ab54:'str w9, [x1]',
               0x1f330:'ldr w1, [x21]',0x1f338:'AParcel_writeInt32',
               0x1f340:'ldr w1, [x21, #4]',0x1f348:'AParcel_writeInt32'})
    count = sum('AServiceManager_addService@plt' in s and s.startswith('bl ') for s in service.values())
    names = [lib[i:].split(b'\0',1)[0].decode() for i in (0x8f97,0x9156)]
    require(count==4 and names==['FakeKeyMintDevice','Google'],'Unexpected registration or name')
    return dict(donor_level_constants=android_constants(), static_level=0, static_level_name='SOFTWARE',
                implementation='PureSoftKeymasterContext', static_device_name=names[0], static_author=names[1],
                static_hardware_info_version=3, linked_keymint_interface_version=3,
                service_registration_calls=count, runtime_getHardwareInfo_observed=False)


def sdk_libraries(exe, installed):
    files = {line.split()[-1] for line in read_sdk('/lib64','ls -l').decode().splitlines() if '.so' in line}
    blobs, inventory, boundary, exports, imports = {}, {}, set(), set(), {}
    todo = [EXE]
    while todo:
        name = todo.pop()
        if name in blobs or name in boundary:
            continue
        if name!=EXE and name not in files:
            boundary.add(name)
            continue
        path = EXE if name==EXE else '/lib64/'+name
        data = exe if name==EXE else read_sdk(path)
        blobs[name] = data
        deps, provided, imports[name] = inspect_elf(data)
        exports.update(provided)
        todo.extend(deps)
        info = dict(sha256=sha(data),bytes=len(data),label=xattr(path),needed=deps)
        if name!=EXE:
            system = SYS/'lib64'/name
            info.update(in_guest_vendor=name in installed, same_name_system_sha256=sha(system.read_bytes())
                        if system.is_file() and not system.is_symlink() else None)
        inventory[name] = info
    other = {}
    with apex('com.android.vndk.current.apex','c0681a053bee227cf1214c18c467b11eb345ff109b41a350950b08c0cee6f279') as v, \
         apex('com.android.runtime.apex','4abd6a21c77aacaa5c1b29406328af6a08717ab05d68ac2665357670d4653d1b') as rt:
        public = set(v('/etc/llndk.libraries.34.txt').decode().splitlines())
        vndk = set((v('/etc/vndkcore.libraries.34.txt')+b'\n'+v('/etc/vndksp.libraries.34.txt')).decode().splitlines())
        private = set(v('/etc/vndkprivate.libraries.34.txt').decode().splitlines())
        for name in sorted(boundary):
            require(name not in private and name in public | vndk,'Unexpected namespace boundary '+name)
            if name in public:
                if name in ('libc.so','libdl.so','libm.so'):
                    data, source = rt('/lib64/bionic/'+name), 'Runtime APEX, LLNDK'
                else:
                    data, source = (SYS/'lib64'/name).read_bytes(), 'system, LLNDK'
            else:
                data, source = v('/lib64/'+name), 'VNDK 34 APEX'
            exports.update(inspect_elf(data)[1])
            other[name] = dict(source=source,sha256=sha(data))
    missing = {k:sorted(v-exports) for k,v in imports.items() if v-exports}
    evidence = inspect_paths(exe,blobs[PRIVATE],blobs[API])
    return dict(sdk=inventory, boundary_names=other, missing_strong_imports_in_union=missing,
                evidence=evidence, dynamic_link_tested=False)


def static_policy():
    pinned(POLICY,POLICY_PIN)
    lib, libc = c.CDLL('libsepol.so.2'), c.CDLL('libc.so.6')
    load = bind(lib,'sepol_set_policydb_from_file',[c.c_void_p],c.c_int)
    fp = bind(libc,'fopen',[c.c_char_p,c.c_char_p],c.c_void_p)(bytes(POLICY),b'rb')
    require(fp,'Offline policy missing')
    try:
        require(load(fp)==0,'Failed to parse offline policy')
    finally:
        bind(libc,'fclose',[c.c_void_p],c.c_int)(fp)
    ctx = bind(lib,'sepol_context_to_sid',[c.c_char_p,c.c_size_t,c.POINTER(c.c_uint32)],c.c_int)
    cls = bind(lib,'sepol_string_to_security_class',[c.c_char_p,c.POINTER(c.c_uint16)],c.c_int)
    bit = bind(lib,'sepol_string_to_av_perm',[c.c_uint16,c.c_char_p,c.POINTER(c.c_uint32)],c.c_int)
    calc = bind(lib,'sepol_compute_av',[c.c_uint32,c.c_uint32,c.c_uint16,c.c_uint32,
                                      c.POINTER(AccessDecision)],c.c_int)
    def sid(name):
        val = c.c_uint32()
        require(ctx(name,len(name)+1,c.byref(val))==0 and val.value, 'Unknown context')
        return val.value
    hal = 'hal_keymint_default'
    labels = ['hal_keymint_service','hal_remotelyprovisionedcomponent_service',
              'hal_secureclock_service','hal_sharedsecret_service']
    tests = [('init',hal,'process','transition'), (hal,hal+'_exec','file','entrypoint'),
             ('keystore',hal,'binder','call')]
    for label in labels:
        tests.extend([(hal,label,'service_manager','add'),('keystore',label,'service_manager','find')])
    result = {}
    for src,dst,kind,perm in tests:
        typ, mask, answer = c.c_uint16(), c.c_uint32(), AccessDecision()
        source = sid(f'u:r:{src}:s0'.encode())
        role = 'r' if kind in ('process','binder') else 'object_r'
        target = sid(f'u:{role}:{dst}:s0'.encode())
        require(cls(kind.encode(),c.byref(typ))==0 and bit(typ,perm.encode(),c.byref(mask))==0 and
                calc(source,target,typ,mask,c.byref(answer))==0,'Cannot resolve access vector')
        result[f'{src} {dst}:{kind} {perm}'] = bool(mask.value & answer.allowed)
    return dict(policy_sha256=POLICY_PIN, individual_allow_checks=result)


def service_files():
    contexts = pinned(SYS/'etc/selinux/plat_service_contexts',
        '56905d7213e7e0941b94d9fab39412da2344c02c09d5a47829033b3084ae46a2').decode()
    rows = {}
    for family in ('keymint','secureclock','sharedsecret'):
        path = '/etc/vintf/manifest/android.hardware.security.'+family+'-service.xml'
        data = read_sdk(path)
        services = []
        for hal in ET.fromstring(data).findall('hal'):
            require(hal.get('format')=='aidl','Unexpected HAL transport')
            service = hal.findtext('name')+'.'+hal.findtext('fqname')
            lab, = [s.split()[1] for s in contexts.splitlines() if s.startswith(service+' ')]
            services.append(dict(service=service, declared_version=hal.findtext('version'), donor_label=lab))
        rows[path] = dict(sha256=sha(data), label=xattr(path), services=services)
    rc = '/etc/init/'+SERVICE+'.rc'
    lines = [s.strip() for s in read_sdk(rc).decode().splitlines() if s.strip()]
    require(lines == ['service vendor.keymint-default /vendor'+EXE,'class early_hal','user nobody'],
            'Different SDK launch configuration')
    rows[rc] = dict(sha256=sha(read_sdk(rc)),label=xattr(rc),service='vendor.keymint-default',
                    service_class='early_hal',user='nobody')
    return rows


def guest():
    guest = json.loads(pinned(VM/'prepared.json','4fd0731eed95d7f6df4a7ad19e9bdab42a86cb43721edfb878d178d2ecf24a38'))
    overlay = guest['volumes']['graphics']['sha256']
    pinned(OVERLAY,overlay)
    header = pinned(VM/'source/handoff/bootstrap_assets.generated.h',
        '947ca3c9d3ebbd9e86c734ce4ebaf2aa23175b802b524a86e31ef8c0799f3372')
    assets = decode(header)
    require(b'ro.vndk.version=34\n' in assets['vendor/build.prop'],'VNDK selector differs')
    rc = assets['bloodrose/zygote.rc'].decode().splitlines()
    require(rc[31].strip()=='start keystore2' and rc[38]=='on property:odsign.verification.success=0'
            and rc[40].strip()=='stop keystore2','Changed Keystore lifecycle')
    def listing(path):
        s = run(['dump.erofs','--ls','--path='+path,OVERLAY]).decode()
        return sorted(re.findall(r'(?m)^\s*\d+\s+1\s+(\S+)$',s))
    installed = listing('/lib64')
    contents = {k:listing(k) for k in ('/bin/hw','/etc/init','/etc/vintf/manifest')}
    require(installed and all(contents.values()) and SERVICE not in contents['/bin/hw'],'Changed VM vendor set')
    context = assets['vendor/etc/selinux/vendor_file_contexts'].decode()
    expected = [s.split()[1] for s in context.splitlines() if s.startswith('/') and
                re.fullmatch(s.split()[0],'/vendor'+EXE)]
    require(expected==[xattr(EXE)],'Unexpected guest label')
    log = pinned(VM/'guest-console.log','60435093b4ea86cee9c497e7ae7a8c5cb1bb97114e6fea80b47fe25f4b5079e7')
    hits = {key:[i for i,s in enumerate(log.splitlines(),1) if key.encode() in s] for key in
            ('Cannot connect to Keymint','Trying to get Legacy wrapper','HARDWARE_TYPE_UNAVAILABLE',
             'processing action (odsign.verification.success=0)','stage=runtime-observation-deadline')}
    return dict(guest_vendor_sha256=overlay, guest_vendor_entries=contents, guest_vndk=34,
                expected_exec_label=expected[0], log_lines=hits,
                embedded_rc_mentions_early_hal=any(b'early_hal' in v for k,v in assets.items() if k.endswith('.rc')),
                stop_keystore_on_odsign_failure=True), installed


def main():
    require('microsoft' in os.uname().release.lower() and os.nice(0)>=15,'Use low priority local WSL')
    pinned(SDK,SDK_SHA)
    fingerprint, = [l.split('=',1)[1] for l in read_sdk('/build.prop').decode().splitlines()
                    if l.startswith('ro.vendor.build.fingerprint=')]
    exe = read_sdk(EXE)
    require(sha(exe)=='af99107e0ad220ab78b955fe761a882837b74e47820a072cfc6bdc5a55d00d3d',
            'Unexpected emulator service')
    info = host_elf(exe,'readelf','-Whl')
    require('Position-Independent Executable' in info and 'AArch64' in info and
            'Requesting program interpreter: /system/bin/linker64]' in info,'Unexpected interpreter')
    before, installed = guest()
    report = sdk_libraries(exe,installed)
    return dict(scope='Static SDK inspection and existing #34 evidence only. No Android ELF execution, '
                'emulation, hardware probe, key operations or image construction.',
                sdk_sha256=SDK_SHA, sdk_fingerprint=fingerprint, executable=EXE,
                abi='ELF64 AArch64 little endian PIE, /system/bin/linker64',
                guest=before, services=service_files(), policy=static_policy(), **report)


if __name__=='__main__':
    cli = ArgumentParser()
    cli.add_argument('--output',type=Path)
    out = cli.parse_args().output
    contents = json.dumps(main(),indent=2,sort_keys=True)+'\n'
    if out is not None:
        require(out.resolve().parent==HERE and out.suffix=='.json','Use an unused JSON path in this directory')
        with out.open('x',encoding='utf-8') as fp:
            fp.write(contents)
    print(contents,end='')
