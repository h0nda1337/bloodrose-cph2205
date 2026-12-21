#!/usr/bin/env python3
"""Boot the specific signed module with kernel #31 on a bare ARM virt.
Validate the global DDK path only. This machine has no emulated Rogue GPU.
"""
import json,re,sys,shutil,subprocess as sp
from pathlib import Path
from hashlib import sha256

HERE=Path(__file__).resolve().parent
LAB=HERE.parent
ROOT=Path('/opt/bloodrose/build')
BASE=ROOT/'mt6779-pvr-31'
IMAGE=ROOT/'kernel31-ft3518-01-link/out-copy/arch/arm64/boot/Image'
def digest(p):
    return sha256(p.read_bytes()).hexdigest()
def require(v,s):
    if not v:
        raise RuntimeError(s)

def test(run,label,pin,memory="1536M",cores="4"):
    require(memory in ("768M","1536M","4096M") and cores in ("2","4","8"),"VM geometry")
    require(re.fullmatch('vm-ddk-[a-z0-9-]{2,24}',run) and re.fullmatch('probe-[0-9]{2}',label),'run')
    folder=LAB/'private'/label
    require(digest(folder/'build.json')==pin,'receipt changed')
    receipt=json.loads((folder/'build.json').read_bytes())
    require(receipt['kernel']==31 and digest(IMAGE)==receipt['image_sha256']==
            '7afdddeff0f14502d0bbde72d0d69a5df169c50d44535ff62506b27f9a76ab1e','wrong kernel')
    w=BASE/run
    w.mkdir()
    name='pvrsrvkm.ko'
    shutil.copyfile(folder/name,w/name)
    require(digest(w/name)==receipt['files'][name] and
            (w/name).read_bytes().endswith(b'~Module signature appended~\n'),'wrong module')
    sp.run(['aarch64-linux-gnu-gcc','-static','-O2','-Wall','-Wextra','-Werror','-s',
            HERE/'vm_init.c','-o','init'],cwd=w,check=True)
    with (w/'initrd').open('xb') as archive:
        sp.run(['cpio','-H','newc','--reproducible','--owner=0:0','-o'],
               cwd=w,input=b'init\npvrsrvkm.ko\n',stdout=archive,check=True)
    args=['qemu-system-aarch64','-nodefaults','-no-reboot','-monitor','none','-display','none',
          '-nic','none','-serial','stdio','-accel','tcg,thread=multi','-machine','virt-8.2,gic-version=3',
          '-cpu','cortex-a57','-smp',cores,'-m',memory,'-kernel',str(IMAGE),'-initrd','initrd',
          '-append','console=ttyAMA0 earlycon=pl011,0x09000000 rdinit=/init loglevel=7 panic=-1']
    with (w/'console.log').open('xb') as log,(w/'qemu.stderr').open('xb') as stderr:
        r=sp.run(args,cwd=w,timeout=55,stdin=sp.DEVNULL,stdout=log,stderr=stderr)
    text=(w/'console.log').read_text(errors='replace')
    marks=['BRVM pid1','BRVM finit_module=0 errno=0','BRVM trace','format=3\npre=0\ndma=0',
           'registered=0\nfw_start=0\nfw_started=0','up=0\ndown=0\nbvnc=0000000000000000',
           'BRVM module ready','Power down']
    faults=['Unexpected kernel BRK','Kernel panic','CFI failure','Internal error:',
            'WARNING: CPU:', 'BUG:', 'Unable to handle kernel']
    result=dict(run=run,label=label,memory=memory,cores=cores,kernel=digest(IMAGE),module=digest(w/name),version=receipt['ddk'],
                vm_init=digest(HERE/'vm_init.c'),console=digest(w/'console.log'),returncode=r.returncode,
                missed=[m for m in marks if m not in text],faults=[m for m in faults if m in text],
                hardware=False,firmware_started=False)
    result['verified']=r.returncode==0 and not result['missed'] and not result['faults']
    (w/'result.json').write_text(json.dumps(result,indent=2)+'\n')
    print(run,label,result['verified'],result['missed'],result['faults'])
    for ln in text.splitlines():
        if 'BRVM' in ln or 'pc :' in ln or 'panic - not' in ln or 'WARNING: CPU:' in ln:
            print(ln[:180])
    require(result['verified'],'Driver load in VM did not pass')

if __name__=='__main__':
    test(*sys.argv[1:])
