"""Exercise the real DDK probe before the board-specific power transaction.
ARM virt, FDT fixture, no physical device. The board is deliberately missing.
"""
from vm_test import *
import os

FIRMWARE = LAB.parents[1]/'target-powervr-f72-01'
FIXTURE=r"""
/dts-v1/;
/plugin/;
/ {
    fragment@0 {
        target-path = "/";
        __overlay__ {
            bloodrose,vm-guard;
            soc {
                compatible = "simple-bus";
                #address-cells = <2>;
                #size-cells = <2>;
                ranges;
                mfg_lorne@13000000 {
                    compatible = "mediatek,lorne";
                    reg = <0x0 0x13000000 0 0x80000>;
                    interrupts = <0 98 4>;
                    status = "okay";
                };
            };
        };
    };
};
"""
def run_vm(run,label,pin,mode):
    require(mode in ['before','board','no-fw','no-sh','wrong-path','ged','native-power'],'mode')
    require(re.fullmatch('board-ddk-[a-z0-9-]{2,24}',run) and re.fullmatch('probe-[0-9]{2}',label),'run')
    folder=LAB/'private'/label
    require(digest(folder/'build.json')==pin,'receipt changed')
    rec=json.loads((folder/'build.json').read_bytes())
    require(digest(IMAGE)==rec['image_sha256']=='7afdddeff0f14502d0bbde72d0d69a5df169c50d44535ff62506b27f9a76ab1e','kernel')
    w=BASE/run
    w.mkdir(mode=0o700)
    name='pvrsrvkm.ko'
    shutil.copyfile(folder/name,w/name)
    require(digest(w/name)==rec['files'][name] and
            (w/name).read_bytes().endswith(b'~Module signature appended~\n'),'wrong module')
    def execute(args,**kw):
        sp.run(args,cwd=w,check=True,timeout=25,**kw)
    args=['qemu-system-aarch64','-nodefaults','-no-reboot','-monitor','none','-display','none',
          '-nic','none','-serial','stdio','-accel','tcg,thread=multi','-cpu','cortex-a57',
          '-smp','4','-m','1536M','-kernel',str(IMAGE)]
    machine='virt-8.2,gic-version=3'
    execute(args+['-machine',machine+',dumpdtb=base.dtb'],stdin=sp.DEVNULL,stdout=sp.DEVNULL)
    fdt=FIXTURE if mode!='wrong-path' else FIXTURE.replace('mfg_lorne@','other@')
    if mode in ('ged','native-power'):
        fdt=fdt.replace('mfg_lorne@13000000 {', '''
                gpufreq: gpufreq {
                    compatible = "mediatek,mt6779-gpufreq";
                };
                ged: ged {
                    compatible = "mediatek,ged";
                    gpufreq-supply = <&gpufreq>;
                };
                mfg_lorne@13000000 {
                    ged-supply = <&ged>;''')
    if mode=='native-power':
        fdt=fdt.replace('ged: ged {','ged: ged { status = "disabled";')
    (w/'fixture.dts').write_text(fdt)
    execute(['dtc','-q','-@','-I','dts','-O','dtb','fixture.dts','-o','overlay.dtbo'])
    execute(['fdtoverlay','-i','base.dtb','-o','vm.dtb','overlay.dtbo'])
    children=set(sp.check_output(['fdtget','-l','vm.dtb','/soc'],cwd=w,text=True).split())
    allowed={'other@13000000' if mode=='wrong-path' else 'mfg_lorne@13000000'}
    if mode in ('ged','native-power'):
        allowed.update({'ged','gpufreq'})
    require(children==allowed,'extra board resources')
    src=HERE/'vm_init.c'
    require(digest(src)=='ca9892a855c6e732d35f7421d898c93cf68f4b6675053c9aae4e4c56968a5a58','VM source')
    old='access("/sys/firmware/devicetree/base/soc/mfg_lorne@13000000",F_OK)==0'
    require(src.read_text().count(old)==1,'VM guard')
    text=src.read_text().replace(old,'access("/sys/firmware/devicetree/base/bloodrose,vm-guard",F_OK)!=0 ||\n'
                                 '        access("/sys/firmware/devicetree/base/soc/scpsys@10006000",F_OK)==0')
    (w/'test.c').write_text(text)
    execute(['aarch64-linux-gnu-gcc','-static','-O2','-Wall','-Wextra','-Werror','-s','test.c','-o','init'])
    (w/'lib/firmware').mkdir(parents=True)
    names=['init',name,'lib','lib/firmware']
    for n,h in rec['firmware'].items():
        require(n in ('private/vendor/firmware/rgx.fw','private/vendor/firmware/rgx.sh'),'unexpected path')
        if mode=='no-'+n.split('.')[-1]:
            continue
        dest='lib/firmware/'+Path(n).name
        shutil.copyfile(FIRMWARE/n,w/dest)
        os.chmod(w/dest,0o400)
        require(digest(w/dest)==h, 'firmware drift')
        names.append(dest)
    with (w/'initrd').open('xb') as archive:
        execute(['cpio','-H','newc','--reproducible','--owner=0:0','-o'],
                input=('\n'.join(names)+'\n').encode(),stdout=archive)
    args+=['-machine',machine,'-initrd','initrd','-dtb','vm.dtb',
           '-append','console=ttyAMA0 earlycon=pl011,0x09000000 rdinit=/init loglevel=7 panic=-1']
    with (w/'console.log').open('xb') as log,(w/'qemu.stderr').open('xb') as stderr:
        r=sp.run(args,cwd=w,timeout=55,stdin=sp.DEVNULL,stdout=log,stderr=stderr)
    log=(w/'console.log').read_text(errors='replace')
    trace={k:int(v) for k,v in re.findall(r'^([a-z_]+)=(-?[0-9]+)$',log,re.M)}
    expected={
        'before':(0,0,0,0,0,0),'board':(1,1,1,1,1,-19),'ged':(0,0,0,0,0,0),
        'native-power':(1,1,1,1,1,-19),
        'no-fw':(1,1,1,-2,0,0),'no-sh':(1,1,1,1,-2,0),
        'wrong-path':(-19,0,0,0,0,0),
    }[mode]
    have=tuple(trace.get(k) for k in ('pre','dma','irq','fw','sh','board'))
    stable=all(trace.get(k)==0 for k in ('up','down','fw_start','fw_started','registered','power_fault'))
    ok=(r.returncode==0 and have==expected and stable and 'BRVM memory counters zero' in log and 'BRVM module ready' in log and 'Power down' in log
        and not any(s in log for s in ['Kernel panic','CFI failure','Internal error:','WARNING: CPU:','BUG:']))
    result=dict(label=label,mode=mode,hardware=False,control_result=ok,kernel=digest(IMAGE),module=digest(w/name),
                fixture=digest(w/'fixture.dts'),console=digest(w/'console.log'),trace=trace)
    (w/'result.json').write_text(json.dumps(result,indent=2)+'\n')
    print(run,mode,'checked',have,'OK' if ok else 'FAIL',flush=True)
    if not ok:
        print('\n'.join(l[:190] for l in log.splitlines() if re.search(
            'BRVM|[pP][vV][rR]|[Ll]orne|mfg_lorne|kernel panic|pc :|WARNING: CPU:',l))[-1300:])
    require(ok,'VM control')
if __name__=='__main__':
    run_vm(*sys.argv[1:])
