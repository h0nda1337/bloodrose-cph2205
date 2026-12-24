#!/usr/bin/env python3
"""Private ARM virt integration tests of in-kernel DDK table management.
This is an independent non-deployable VM build. Never emits recovery artifacts.
"""
import subprocess as sp
import re, json, sys
import build_driver as d
import build_guest as guest
from build_driver import BASE, HERE, check, sha, command, KO, KS
from vm_test import IMAGE

HOOK=r'''
#include <linux/of.h>
#include <linux/printk.h>
extern int br_notify_vm(const IMG_UINT32 *ids, IMG_UINT32 n);
extern int br_mmu_vm(void);
extern int br_pmr_vm(void);
extern int br_dispatch_vm(void);
int br_run_tables(void);
int br_run_tables(void)
{
    int notify, mmu, pmr, dispatch;
    static_assert(ARRAY_SIZE(g_aui32DebugOrderTable) == 9);
    if (!of_machine_is_compatible("linux,dummy-virt"))
        return -ENODEV;
    notify = br_notify_vm(g_aui32DebugOrderTable, ARRAY_SIZE(g_aui32DebugOrderTable));
    mmu = br_mmu_vm();
    pmr = br_pmr_vm();
    dispatch = br_dispatch_vm();
    pr_info("BR_VM_TABLES notify=%d mmu=%d pmr=%d\n", notify, mmu, pmr);
    return (notify || mmu || pmr || dispatch) ? -EINVAL : 0;
}
'''
def build(work):
    check(sha(guest.DDK/'driver.json')==guest.PIN, 'reference')
    ref=json.loads((guest.DDK/'driver.json').read_bytes())
    check(d.evidence()==ref['compiler'] and d.source_pins()==ref['source'],'provenance')
    check(sha(IMAGE)==ref['image_sha256'],'kernel')
    work.mkdir()
    src=d.prepare(work)
    common=src/'services/server/common'
    for name, inc in (('pvr_notifier','notify'),('mmu_common','mmu'),('pmr','pmr'),('srvcore','dispatch'),('pvrsrv',None)):
        p=common/(name+'.c')
        check(sha(p)==sha(guest.DDK/'src'/p.relative_to(src)),'different production code')
        with p.open('a') as fp:
            fp.write('\n'+((HERE/('vm_'+inc+'.inc')).read_text() if inc else HOOK)+'\n')
    p=src/d.ENVL/'module_common.c'
    txt=p.read_text()
    start=txt.index('int PVRSRVDriverInit(void)')
    pos=txt.index('\treturn 0;',start)
    p.write_text(txt[:start]+'extern int br_run_tables(void);\n'+
                 txt[start:pos]+'\treturn br_run_tables();'+txt[pos+len('\treturn 0;'):])
    make=['make','--no-print-directory','-C',KS,'O='+str(d.ident.WORK),'-j4',
          'M='+str(src),'CONFIG_MTK_GPU_SUPPORT=m','modules']
    log=d.log_run(make,'driver.log',work)
    check('BTF [M]' in log, 'no BTF')
    for name in ('pvr_notifier','mmu_common','pmr','srvcore','pvrsrv'):
        flags=(common/('.'+name+'.o.cmd')).read_text()
        check(all(k in flags for k in ['-fsanitize=kcfi','-fstrict-flex-arrays=3',
              '-fsanitize=array-bounds','-fsanitize=local-bounds','-Werror=cast-function-type-strict']),
              'missing Kbuild checks')
    mod=src/'pvrsrvkm.ko'
    check('br_run_tables' in command('llvm-nm',mod),'missing test')
    check('br_run_tables' not in command('llvm-nm',guest.DDK/'src/pvrsrvkm.ko'),'production/test mix')
    command('llvm-strip','--strip-debug',mod,'-o',work/'vm_only.ko')
    command(KO/'scripts/sign-file','sha256',KO/'certs/signing_key.pem',
            KO/'certs/signing_key.x509',work/'vm_only.ko',work/'pvrsrvkm.ko')
    command('aarch64-linux-gnu-gcc','-static','-O2','-Wall','-Wextra','-Werror','-s',
            HERE/'vm_init.c','-o',work/'init')
    with (work/'initrd').open('xb') as archive:
        sp.run(['cpio','-H','newc','--reproducible','--owner=0:0','-o'], cwd=work,
               input=b'init\npvrsrvkm.ko\n',stdout=archive,check=True)
    return {'production_receipt':guest.PIN,'image':sha(IMAGE),'vm_module':sha(work/'pvrsrvkm.ko'),
            'initrd':sha(work/'initrd'),'tests':{f.name:sha(f) for f in [HERE/'vm_tables.py',HERE/'vm_init.c',*sorted(HERE.glob('vm_*.inc'))]}}

def test(w,cores,ram):
    args=['qemu-system-aarch64','-nodefaults','-no-reboot','-monitor','none','-display','none',
          '-nic','none','-serial','stdio','-accel','tcg,thread=multi','-machine','virt-8.2,gic-version=3',
          '-cpu','cortex-a57','-smp',str(cores),'-m',ram,'-kernel',str(IMAGE),'-initrd','initrd',
          '-append','console=ttyAMA0 earlycon=pl011,0x09000000 rdinit=/init loglevel=7 panic=-1']
    console=w/f'console-{cores}.log'
    with console.open('xb') as output:
        r=sp.run(args,cwd=w,timeout=65,stdin=sp.DEVNULL,stdout=output,stderr=sp.STDOUT)
    log=console.read_text(errors='replace')
    expected=['BR_VM_CPU_MAP cases=16 ok','BR_VM_DISPATCH memory=0 render=0','BR_VM_TABLES notify=0 mmu=0 pmr=0','BRVM finit_module=0 errno=0',
              'BRVM module ready','registered=0\nfw_start=0\nfw_started=0','Power down']
    faults=['Kernel panic','CFI failure','Internal error:','WARNING: CPU:',
            'BUG:','Unexpected kernel BRK','Unable to handle kernel','runtime error:','UBSAN:']
    ok=(r.returncode==0 and all(k in log for k in expected) and
        log.count('BR_VM_TABLES')==1 and not any(k in log for k in faults))
    print('virt',cores,ram,'pass' if ok else 'failed',flush=True)
    if not ok:
        print('\n'.join(line[:180] for line in log.splitlines()
                        if any(s in line for s in faults+['BR_VM','BRVM','pc :']))[-1024:])
    return dict(cores=cores,ram=ram,console=sha(console),verified=ok)

if __name__=='__main__':
    label=sys.argv[1]
    check(re.fullmatch('vm-tables-[0-9]{2}',label),'vm label')
    w=BASE/label
    doc=build(w)
    results=[]
    for cpu,ram in [(2,'768M'),(4,'1536M'),(8,'4096M')]:
        results.append(test(w,cpu,ram))
        if not results[-1]['verified']: break
    ok=len(results)==3 and all(res['verified'] for res in results)
    doc.update(verified=ok,hardware=False,firmware_started=False,probes=results)
    (w/'result.json').write_text(json.dumps(doc,indent=2)+'\n')
    check(ok,'VM tables')
