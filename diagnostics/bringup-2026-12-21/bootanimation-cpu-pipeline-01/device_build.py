"""Generate the separate CPH2205 #22 CPU producer on this PC after a passing VM test."""
import argparse
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from hashlib import sha256
import re
from build import HERE,SYS,LIB,FLAGS,SOURCES,HEADERS,sh,digest
from build_native import PINS,DONOR,require

ROOT=HERE.parent
CONTROL=ROOT/'kernel-build/kernel22-display-cpu-01/Image'
KERNEL_SHA='aa5a2c66ce9fbcc2aa5ba4af1a860c5001c9eb251bad7b8a63a4c899512dd29c'
RELEASE='6.6.89-cph2205-lab-gebbf6177d5ae-dirty'
VERSION='#22 SMP PREEMPT Thu Jan 1 00:00:00 UTC 1970'
BINARY='cc15891a4c90dcb0711f6718ab5dea63e60d445ca9a552445e67d77b4f8b1098'
REFERENCE='96e359bea2a085c6a22e9aae0c07b7b27d3fcfb50622034cfba24c4f36c600ab'
VM=ROOT/'recovery-volume-bundle-01/handoff/ram14/candidate-33-cpu-player'

def validated_guest(pin):
    require(digest(VM/'run.json')==pin,'Check the actual VM run')
    r=json.loads((VM/'run.json').read_bytes())
    require(r['passed'] and r['qemu_exit_code']==0 and r['attached_block_drives']==0
            and r['block_inventory_checked_before_cpu_start'] and not r['internal_errors']
            and r['console_sha256']==digest(VM/'guest-console.log') and
            r['prepared_sha256']==digest(VM/'prepared.json')
            and digest(VM/'cpu-guest-check.json')=='4e004ac7bad87121d17adf0cbb045e3fd984f90c2671e809558dbf37e8b577f1'
            and r['initrd_sha256']==json.loads((VM/'cpu-guest-check.json').read_bytes())['initrd_sha256']
            and r['rgb_verification']['cpu_producer']['elf_sha256']==BINARY
            and r['rgb_verification']['correlated_exact_count']>=10
            and r['rgb_verification']['nested_pid_namespace_runtime']['passed'],'Guest evidence missing')
    for row in r['rgb_verification']['captures']:
        require(Path(row['capture']).name==row['capture'] and digest(VM/row['capture'])==row['capture_sha256'],
                'Changed guest capture')
    report=HERE/'native-01/build.json'
    require(digest(report)==REFERENCE and digest(HERE/'native-01/bootanimation')==BINARY,'Changed VM producer')
    before=json.loads(report.read_bytes())
    require(all(digest(HERE/k)==v for k,v in before['sources'].items()) and before['donor']==PINS and
            all(digest(DONOR/k)==v for k,v in PINS.items()),'Changed ABI or source')
    return before

def adapt():
    code=(HERE/'surface.cpp').read_text()
    def edit(a,b):
        nonlocal code
        require(code.count(a)==1,'Unexpected adapter')
        code=code.replace(a,b)
    edit('// Diagnostic process for the isolated ARM64 guest.', '// CPH2205 kernel #22 recovery diagnostic.')
    edit('#include <sys/system_properties.h>', '#include <sys/utsname.h>')
    edit('''    char hardware[PROP_VALUE_MAX]={};
    __system_property_get("ro.boot.hardware",hardware);
    if (strcmp(hardware,"bloodrose_virt")) return EPERM;''',
         f'''    struct utsname kernel;
    if (uname(&kernel) || strcmp(kernel.sysname,"Linux") || strcmp(kernel.machine,"aarch64") ||
        strcmp(kernel.release,"{RELEASE}") || strcmp(kernel.version,"{VERSION}")) return EPERM;''')
    # An Android exit request or the original recovery observer determines
    # the lifetime, preserving the original movie's full second part.
    edit('br_play_surface(window,4,128,onFrame)','br_play_surface(window,4,0,onFrame)')
    return code

def generate(out,pin):
    require(out.parent==HERE and not out.exists(),'Choose unused directory here')
    before=validated_guest(pin)
    require(digest(CONTROL)==KERNEL_SHA and (VERSION+'\0').encode() in CONTROL.read_bytes()
            and RELEASE.encode() in CONTROL.read_bytes(),'Unrecognized kernel')
    code=adapt()
    with TemporaryDirectory(prefix='br-player-22-') as tmp:
        work=Path(tmp)
        modified=work/'surface.cpp'
        modified.write_text(code)
        objs=[]
        for i,file in enumerate([*SOURCES,modified]):
            flags=FLAGS if str(file).endswith('.c') else ['-std=c++17','-fno-rtti','-fno-exceptions',*FLAGS[1:]]
            obj=work/f'{i}.o'
            sh(['clang-18','--target=aarch64-linux-android31','--sysroot='+str(SYS),'-I',HERE,
                '-isystem',SYS/'usr/include/aarch64-linux-android',*flags,'-fPIE','-c',file,'-o',obj])
            objs.append(obj)
        elf=work/'bootanimation'
        deps=[k for k in PINS if k!='libbootanimation.so']
        sh(['ld.lld-18','-m','aarch64linux','-pie','--dynamic-linker=/system/bin/linker64',
            '--build-id=sha1','--no-undefined','-z','relro','-z','now','-z','noexecstack',
            LIB/'crtbegin_dynamic.o',*objs,*[DONOR/name for name in deps],LIB/'libc.so',
            LIB/'crtend_android.o','-o',elf])
        desc=sh(['aarch64-linux-gnu-readelf','-h','-l','-d','-W','--dyn-syms',elf])
        linked=re.findall(r'Shared library: \[(.*?)\]',desc)
        require(linked==before['dependencies'] and 'AArch64' in desc and 'uname@' in desc
                and 'TEXTREL' not in desc and 'BIND_NOW' in desc and 'ANativeWindow_unlockAndPost' in desc
                and (VERSION+'\0').encode() in elf.read_bytes() and b'bloodrose_virt' not in elf.read_bytes(),
                'Unexpected physical producer identity')
        out.mkdir()
        (out/'bootanimation').write_bytes(elf.read_bytes())
        (out/'surface.cpp').write_text(code)
        (out/'readelf.txt').write_text(desc)
        report=dict(scope='CPH2205 #22 offline producer. No recovery prepared, no device used.',
                   sha256=digest(elf),bytes=elf.stat().st_size,guard_kernel=KERNEL_SHA,
                   version=VERSION,release=RELEASE,vm_pie_sha256=BINARY,vm_run_sha256=pin,
                   sources={s:digest(HERE/s) for s in SOURCES+HEADERS+['device_build.py']},
                   adapter_sha256=digest(modified),dependencies=linked,donor=PINS,output=elf.name,
                   trace_limit=128,stop='Android service.bootanim.exit or existing test supervisor')
        (out/'build.json').write_text(json.dumps(report,indent=2)+'\n')
        print('ELF',report['sha256'],'receipt',digest(out/'build.json'))

if __name__=='__main__':
    a=argparse.ArgumentParser()
    a.add_argument('--output',type=Path,required=True)
    a.add_argument('--vm-run-sha256',required=True)
    args=a.parse_args()
    generate(args.output.resolve(),args.vm_run_sha256)
