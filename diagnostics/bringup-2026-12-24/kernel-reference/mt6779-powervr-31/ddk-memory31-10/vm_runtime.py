#!/usr/bin/env python3
"""Try the actual Android linker + Vulkan HAL under an unprivileged uid on ARM virt.
No USB tools and no kernel modules in this VM. No GPU claims can be made here.
"""
import sys,os,subprocess as sp,shutil
from vk_files import *
sys.path.insert(0,str(LAB/'survey'))
from build_survey import emit
IMAGE=BASE.parent/'kernel31-ft3518-01-link/out-copy/arch/arm64/boot/Image'
def vm(label,mode):
    check(re.fullmatch('vm-runtime-[0-9]{2}',label) and mode in ('normal','missing','invalid'),'vm')
    check(sha(IMAGE)==KERNEL and os.geteuid()!=0,'kernel and user')
    w=BASE/label
    path=w/'files'
    path.mkdir(parents=True)
    (w/'checks.h').write_text(emit(PRIVATE/'probe-04/pvrsrvkm.ko'))
    selected=files(w,True)
    items,contents=layout(selected,w)
    (w/'vk_files.h').write_text(contents)
    src=(LAB/'survey/init.c').read_text().split('static int read_survey(void)')[0]
    (w/'vm_init.c').write_text(src+(HERE/'vm_runtime.c').read_text())
    init=path/'init'
    sp.run(['aarch64-linux-gnu-gcc','-static','-O2','-I',w,'-I',HERE,'-Wall','-Wextra','-Werror',
        '-Wno-unused-function','-fstack-protector-strong','-D_FORTIFY_SOURCE=2','-ffunction-sections',
        '-fdata-sections','-Wl,--gc-sections','-s',*dependencies(),w/'vm_init.c',LIBZ,'-o',init],check=True)
    for d in ['dev','proc','sys','fixtures']:
        (path/d).mkdir()
        (path/d).chmod(0o755)
    init.chmod(0o755)
    for name,src in items.items():
        if mode=='missing' and src.name=='vk-runtime': continue
        out=path/name
        shutil.copyfile(src,out)
        if mode=='invalid' and src.name=='vk-runtime':
            with out.open('r+b') as f: f.write(b'!')
        out.chmod(0o400)
    with (w/'initrd').open('xb') as archive:
        parts=sorted(str(p.relative_to(path)) for p in path.rglob('*'))
        sp.run(['cpio','-H','newc','--reproducible','--owner=0:0','-o'],cwd=path,
               input=('\n'.join(parts)+'\n').encode(),stdout=archive,check=True)
    args=['qemu-system-aarch64','-nodefaults','-no-reboot','-monitor','none','-display','none',
          '-nic','none','-serial','stdio','-accel','tcg,thread=multi','-machine','virt-8.2,gic-version=3',
          '-cpu','cortex-a57','-smp','4','-m','1536M','-kernel',str(IMAGE),'-initrd','initrd',
          '-append','console=ttyAMA0 earlycon=pl011,0x09000000 rdinit=/init loglevel=7 panic=-1']
    with (w/'console.log').open('xb') as output:
        r=sp.run(args,cwd=w,timeout=80,stdin=sp.DEVNULL,stdout=output,stderr=sp.STDOUT)
    log=(w/'console.log').read_text(errors='replace')
    marks=['BRVM runtime','Power down']
    if mode=='normal':
        marks+=['BRVM unpack=0','stage=start frontend=egl driver=zink mesa=22.1.7','BR_MESA stop=67','BRVM mesa_without_node=67',
                'BR_VK status=failed step=kernel-or-render-node result=-1 verified=0',
                'BRVM classification OK','BR_LINK_OK hardware=0','BRVM reject=1 link=0 hardware=0']
    else:
        marks+=['BRVM unpack='+('2' if mode=='missing' else '3')]
        check('BR_STAGE' not in log and 'BRVM reject=' not in log and 'BR_MESA' not in log,'unexpected execution')
    faults=['verified=1','Kernel panic','CFI failure','Internal error:','WARNING: CPU:',
            'BUG:','Unexpected kernel BRK','Unable to handle kernel','runtime error:','UBSAN:']
    passed=(not r.returncode and all(m in log for m in marks) and not any(m in log for m in faults))
    doc=dict(label=label,mode=mode,hardware=False,verified=passed,kernel=KERNEL,probe=BUILD,
        runtime=SYS,package=sha(w/'initrd'),console=sha(w/'console.log'),
        program=sha(init),layout=sha(w/'vk_files.h'),inputs={n:sha(HERE/n) for n in
        ('vm_runtime.py','vm_runtime.c','vk_runtime.h','vk_files.py','mesa_client.c','build_mesa.py','build_egl.py')},
        mesa=MESA,zink=sha(M/'rose-egl'),dri=sha(M/'zink_dri.so'))
    (w/'result.json').write_text(json.dumps(doc,indent=2)+'\n')
    print('\n'.join(row[:260] for row in log.splitlines() if any(t in row for t in
          ['BRVM','BR_','CANNOT LINK','linker:','Fatal signal','Abort message:','Kernel panic']))[-1550:])
    check(passed,'ARM Android runtime in QEMU')
if __name__=='__main__': vm(*sys.argv[1:])
