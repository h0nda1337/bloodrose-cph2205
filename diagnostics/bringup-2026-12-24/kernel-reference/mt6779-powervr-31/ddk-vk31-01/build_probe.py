#!/usr/bin/env python3
"""Build the private, RAM-only PowerVR pixel test. Does not use USB."""
import os,sys,shutil,subprocess as sp
from vk_files import *
sys.path.insert(0,str(LAB/'survey'))
from build_survey import emit
VM={
    '03':('normal','33a3eb6355deb808a15626046f1ca34b11aaafa273ca2cc16e14d1d4c26d4f32'),
    '04':('missing','0daf73ff2af25a2d565c5c2ff87bad5ae4b15751623a0319ceb442104e7ecf18'),
    '05':('invalid','21abb51976005dc5772b5e1708f9d8609c064b00e9c34b309ac3ea6e1fef0a9d')}
KO=BASE.parent/'kernel31-ft3518-01-link/out-copy'

def run(*cmd,cwd):
    return sp.check_output(cmd,cwd=cwd,text=True,timeout=90)
def vm_verified():
    for number,(mode,pin) in VM.items():
        d=BASE/('vm-runtime-'+number)
        t=read(d/'result.json',pin)
        check(t['mode']==mode and t['verified'] and not t['hardware'] and
              t['kernel']==KERNEL and t['probe']==BUILD and t['runtime']==SYS and
              t['console']==sha(d/'console.log') and t['package']==sha(d/'initrd'),'runtime controls')
        for n,h in t['inputs'].items():
            check(sha(HERE/n)==h,'runtime implementation '+n)

def build(label):
    check(os.geteuid()!=0 and not sys.flags.optimize,'user')
    check(re.fullmatch('probe-[0-9]{2}',label),'label')
    w=BASE/label
    out=PRIVATE/label
    check(not w.exists() and not out.exists(),'new label required')
    old=evidence()
    vm_verified()
    check(sha(KO/'arch/arm64/boot/Image')==KERNEL,'image')
    w.mkdir()
    local=['build_probe.py','vk_files.py','system_side.py','runtime.py','verify.c','hal.h',
           'link_check.c','build_vk.py','quad.vert','rose.frag','guest.c','vk_stage.h','vk_runtime.h',
           'test_guest.c','vm_runtime.py','vm_runtime.c']
    sources={n:sha(HERE/n) for n in local}
    items,h=layout(files(w),w)
    (w/'vk_files.h').write_text(h)
    signed=PRIVATE/'probe-04/pvrsrvkm.ko'
    check(sha(signed)==old['files']['pvrsrvkm.ko'] and signed.read_bytes().endswith(b'~Module signature appended~\n'),'signature')
    root=LAB.parents[1]/'target-powervr-f72-01'
    cfg=json.loads((root/'firmware.json').read_bytes())
    header=emit(signed).replace('BRGPU1-SNAPSHOT','BRGPU4-VULKAN').replace('BRGPU1-RETURN','BRGPU4-RETURN')
    for k,item in [('FW',cfg['firmware']),('SH',cfg['shader'])]:
        check(sha(root/item['file'])==item['sha256']==old['firmware'][item['file']],'graphics firmware')
        header+=f'\n#define {k}_SHA "{item["sha256"]}"\n#define {k}_BYTES {item["bytes"]}\n'
    (w/'checks.h').write_text(header)
    src=(LAB/'survey/init.c').read_text()
    src=src[:src.index('static int read_survey(void)')]+(HERE/'guest.c').read_text()+'\n'+src[src.index('/* Also report sysfs'):]
    for before,after in [('read_survey()','read_survey(fd)'),('profile=survey31','profile=vulkan31'),('BRGPU/1 ','BRGPU/4 ')]:
        check(src.count(before)==1,'source')
        src=src.replace(before,after)
    (w/'init.c').write_text(src)
    for name in ['drm.h','drm_mode.h']:
        dest=w/'include/drm'/name
        dest.parent.mkdir(exist_ok=True,parents=True)
        shutil.copyfile(KO/'usr/include/drm'/name,dest)
    args=['-I',w/'include','-I',w,'-I',HERE,'-Wall','-Wextra','-Werror','-Wno-unused-function',
          '-fstack-protector-strong','-O2','-ffunction-sections','-fdata-sections','-Wl,--gc-sections']
    run('gcc',*args,HERE/'test_guest.c','-Wl,--wrap=open,--wrap=ioctl,--wrap=syscall',
        '-lz','-o','host_guest',cwd=w)
    result=run(w/'host_guest',cwd=w)
    check('OK 17 handoff' in result and 'mutations rejected' in result,'simulation')
    print(result.strip(),flush=True)
    run('aarch64-linux-gnu-gcc','-static','-s','-D_FORTIFY_SOURCE=2',*args,*dependencies(),
        'init.c',LIBZ,'-o','init',cwd=w)
    raw=(w/'init').read_bytes()
    archive=items['fixtures/vk-runtime']
    check(raw[18:20]==b'\xb7\x00' and all(t in raw for t in (sha(signed).encode(),sha(archive).encode(),
          sha(B/'br_vk').encode(),b'BRGPU4-VULKAN',b'BRGPU4-RETURN',b'BRGPU4:module',b'BRGPU4:open',b'BRGPU4:vk',
          b'/sys/class/block',b'/sys/module/pvrsrvkm/parameters/bloodrose',b'BLOODROSE_HOST_PREFLIGHT_V1',
          b'/sys/class/drm/renderD128/device/driver',b'/dev/dri/renderD128',b'/system/bin/br_vk',b'/dev/pvr_sync',
          b'/vendor/lib64/hw/vulkan.mt6779.so',b'/linkerconfig/ld.config.txt')) and
          not any(t in raw for t in (b'EROVOLUMES',b'BRGPU3-',b'/dev/block/',b'/dev/mem',b'/system/bin/init',
                                   b'/dev/dri/card0',b'/system/bin/vm_link',b'LD_LIBRARY_PATH=')),'recovery init')
    check(evidence()==old and all(sha(HERE/n)==p for n,p in sources.items()),'source drift')
    rec=old | dict(label=label,physical=False,android_uses_gpu=False,driver_receipt=DRIVER,
        hardware_reference=PROOF,runner=BUILD,probe=sha(B/'br_vk'),runtime=SYS,vm=VM,host=result,
        files={'init':sha(w/'init'),'pvrsrvkm.ko':sha(signed),'vk-runtime':sha(archive)},
        source=old['source'] | {HERE.name+'/'+n:h for n,h in sources.items()})
    out.mkdir()
    for path in (w/'init',signed,archive):
        shutil.copyfile(path,out/path.name)
        check(sha(out/path.name)==rec['files'][path.name],'staging')
    (out/'build.json').write_text(json.dumps(rec,indent=2)+'\n')
    print(label,sha(out/'build.json'),rec['files']['vk-runtime'],archive.stat().st_size)
if __name__=='__main__': build(sys.argv[1])
