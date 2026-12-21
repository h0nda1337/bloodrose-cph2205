#!/usr/bin/env python3
"""Local build, no phone access, no Linux source changes. Run in BloodRose WSL."""
from pathlib import Path as P
from hashlib import sha256
import json, os, re, subprocess as sp, sys, shutil

HERE=P(__file__).resolve().parent
ROOT=HERE.parents[2]
PRIOR=ROOT/'physical-ui-sim-31g/launcher-01'
BASE=P('/opt/bloodrose/build')
PVR=BASE/'mt6779-pvr-31'
KS=BASE/'selinux-xattr-kernel-11/source'
KO=BASE/'kernel31-ft3518-01-link/out-copy'
WORK=PVR/'port/ko'
TC=P('/opt/bloodrose/toolchains/llvm-19.1.7-noble/root/usr')
LLVM=str(TC/'lib/llvm-19/bin')+'/'
ENV=dict(os.environ, LLVM=LLVM, ARCH='arm64', LLVM_IAS='1', CROSS_COMPILE='aarch64-linux-gnu-',
         LD_LIBRARY_PATH=str(TC/'lib/x86_64-linux-gnu')+':'+str(TC/'lib/llvm-19/lib'),
         PATH=LLVM+':/usr/sbin:/usr/bin:/sbin:/bin', KBUILD_BUILD_VERSION='31', LC_ALL='C')
def sha(p):
    return sha256(p.read_bytes()).hexdigest()
def check(ok, msg):
    if not ok: raise RuntimeError(msg)
def run(*cmd):
    return sp.check_output(cmd, env=ENV, text=True).strip()
def emit(ko_path):
    check(sha(PRIOR/'compile.json')=='52f832b6aadb9904d6f08f731c5fab5b82112af9c84976adaa34efaa79b9c9fa','launcher')
    pins=json.loads((PRIOR/'compile.json').read_bytes())['pinned_source_sha256']
    def portion(name,start=None,end=None):
        path=PRIOR/'source'/name
        check(sha(path)==pins[name],name)
        s=path.read_text()
        l=s.index(start) if start else 0
        r=s.index(end,l) if end else len(s)
        return s[l:r].strip()+'\n'
    entry='handoff/ram14/physical_entry.h'
    bootstrap='handoff/bootstrap.h'
    cmd=portion(entry,'static int physical_read_transfer_command','static int physical_open_transport')
    check(cmd.count('EROVOLUMES')==1,'old protocol')
    return '\n'.join((
        '#include <stdbool.h>',
        '#define VOLUME_PATH_MAX 192',
        '#define MODULE_BYTES '+str(ko_path.stat().st_size),
        '#define MODULE_SHA "'+sha(ko_path)+'"',
        portion('sha256.h'),
        portion('ram_volumes.h','static int volume_failure','static int64_t volume_now'),
        portion('ram_volumes.h','static int volume_join','static int volume_memory_ok'),
        portion('ram_volumes.h','static int volume_same_path','static int volume_open_control'),
        portion(bootstrap,'static int bootstrap_ram_disk_name','static int bootstrap_write_all'),
        portion(bootstrap,'static int bootstrap_read_small','static int bootstrap_empty_dirs'),
        portion('handoff/ram14/usb_shared.generated.h'),
        portion(entry,None,'static int physical_read_transfer_command'),
        cmd.replace('EROVOLUMES','BRGPU1-SNAPSHOT'),
        cmd.replace('EROVOLUMES','BRGPU1-RETURN').replace('physical_read_transfer_command','physical_read_finish'),
        portion(entry,'static int physical_open_transport','static int stage_runtime_batch')
    ))
def main(name):
    check(re.fullmatch(r'survey-[0-9]{2}',name),'new build name')
    out=PVR/name
    dest=HERE.parent/'private'/name
    check(not dest.exists() and not out.exists(),'use an unused folder')
    inputs=json.loads((HERE.parent/'verification-fw.json').read_bytes())['inputs']['base']
    for f,pin in inputs.items():
        check(sha(KO/f)==pin,f)
        if f not in ['arch/arm64/boot/Image','vmlinux.symvers']:
            check(sha(WORK/f)==pin,'module build tree drift')
    check(sha(WORK/'Module.symvers')==inputs['vmlinux.symvers'],'symvers')
    check((KO/'certs/signing_key.x509').read_bytes() in (KO/'arch/arm64/boot/Image').read_bytes(),'certificate not in #31')
    out.mkdir()
    (out/'Kbuild').write_text('obj-m += br_gpu_survey.o\n')
    shutil.copyfile(HERE/'br_gpu_survey.c',out/'br_gpu_survey.c')
    print(run('make','--no-print-directory','-C',KS,'O='+str(WORK),'M='+str(out),'-j4','modules'))
    obj=out/'br_gpu_survey.ko'
    attrs={n:run('modinfo','-F',n,obj) for n in ['name','depends','vermagic']}
    check(attrs['name']=='br_gpu_survey' and attrs['depends']=='' and attrs['vermagic'].startswith(
          (KO/'include/config/kernel.release').read_text().strip()+' ') and 'modversions' in attrs['vermagic'],'ABI')
    known={s.split()[1]:s.split()[0] for s in (WORK/'Module.symvers').read_text().splitlines() if s}
    imports={s.split()[1]:s.split()[0] for s in run('modprobe','--show-modversions',obj).splitlines()}
    check('module_layout' in imports and all(int(known[k],16)==int(v,16) for k,v in imports.items()),'symbol CRC')
    names={row.split()[-1] for row in run('llvm-nm','--undefined-only',obj).splitlines()}
    # Static callbacks do not require exported typeid symbols. Check the
    # actual KCFI prefix of int init_module(void) and the compiler flags.
    init_text=run('llvm-objdump','-d','-j','.init.text',obj)
    check(names==imports.keys()-{'module_layout'} and
          '-fsanitize=kcfi' in (out/'.br_gpu_survey.o.cmd').read_text() and
          re.search(r'\.word\s+0x36b1c5a6\s+0*4 <init_module>:',init_text),'CFI/imports')
    check({'of_iomap','regulator_get_voltage','clk_get_rate','sysfs_emit'}<=names,'resources')
    check(not any(re.search(r'(?:write|set_rate|set_mode|set_voltage|enable$|disable$|power_on|regmap|request_irq)',n)
                  for n in names),'mutating API')
    stripped=out/'survey.nodebug.ko'
    signed=out/'survey.signed.ko'
    run('llvm-objcopy','--strip-debug',obj,stripped)
    run(KO/'scripts/sign-file','sha256',KO/'certs/signing_key.pem',KO/'certs/signing_key.x509',stripped,signed)
    check(run('modinfo','-F','sig_hashalgo',signed)=='sha256' and run('modinfo','-F','signer',signed),'signature')
    check(run('modprobe','--show-modversions',signed)==run('modprobe','--show-modversions',obj),'signed CRC')
    h=out/'checks.h'
    h.write_text(emit(signed))
    init=out/'init'
    run('aarch64-linux-gnu-gcc','-static','-O2','-s','-ffunction-sections','-fdata-sections','-Wl,--gc-sections',
        '-Wall','-Wextra','-Werror','-Wno-unused-function','-fstack-protector-strong','-D_FORTIFY_SOURCE=2',
        '-I',out,HERE/'init.c','-o',init)
    raw=init.read_bytes()
    check(raw[18:20]==b'\xb7\x00' and all(t in raw for t in [sha(signed).encode(),b'BRGPU1-SNAPSHOT',b'BRGPU1-RETURN',
          b'/sys/class/block',b'/sys/kernel/bloodrose_gpu_survey',b'CPH2205',b'BLOODROSE_HOST_PREFLIGHT_V1'])
          and not any(t in raw for t in [b'/dev/block/',b'/system/bin/init',b'EROVOLUMES',b'/dev/mem',b'/bin/sh']), 'init')
    dest.mkdir()
    shutil.copyfile(signed,dest/'br_gpu_survey.ko')
    shutil.copyfile(init,dest/'init')
    receipt={'kernel':31, 'image_sha256':inputs['arch/arm64/boot/Image'], 'run':name,'module':attrs,
             'signer_certificate_sha256':sha(KO/'certs/signing_key.x509'),'signature_hash':'sha256',
             'source':{k:sha(HERE/k) for k in ('build_survey.py','br_gpu_survey.c','init.c')},
             'checks_sha256':sha(h),'files':{k:sha(dest/k) for k in ('init','br_gpu_survey.ko')},'imports':imports,
             'phone_executed':False, 'android_started':False}
    (dest/'build.json').write_text(json.dumps(receipt,indent=2)+'\n')
    print(name, 'receipt', sha(dest/'build.json'),len(imports),receipt['files'])
if __name__=='__main__':
    main(sys.argv[1])
