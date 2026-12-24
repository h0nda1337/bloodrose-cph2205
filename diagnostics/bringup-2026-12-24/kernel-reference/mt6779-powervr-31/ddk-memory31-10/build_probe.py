#!/usr/bin/env python3
"""Build the private, RAM-only PowerVR pixel test. Does not use USB."""
import os,sys,shutil,subprocess as sp
from vk_files import *
sys.path.insert(0,str(LAB/'survey'))
from build_survey import emit
VM={
    '15':('normal','0c4185c5f5f4d1adb843346f270312528da87f7b9614089ecb1b97a1981cc986'),
    '16':('missing','5ad553dda9a16c9376275489044a1d87adf58884385429c488b81fdcc6c2e2e9'),
    '17':('invalid','6c3e3e801a2a6bb443bbc76e71273e912215dcf8e7c7473864c9035c28fe3166')}
KO=BASE.parent/'kernel31-ft3518-01-link/out-copy'

def run(*cmd,cwd):
    return sp.check_output(cmd,cwd=cwd,text=True,timeout=90)
def vm_verified():
    for number,(mode,pin) in VM.items():
        d=BASE/('vm-runtime-'+number)
        t=read(d/'result.json',pin)
        check(t['mode']==mode and t['verified'] and not t['hardware'] and
              t['kernel']==KERNEL and t['probe']==BUILD and t['runtime']==SYS and
              t['mesa']==MESA and t['zink']==sha(M/'rose-egl') and t['dri']==sha(M/'zink_dri.so') and
              t['console']==sha(d/'console.log') and t['package']==sha(d/'initrd'),'runtime controls')
        for n,h in t['inputs'].items():
            check(sha(HERE/n)==h,'runtime implementation '+n)

def build(label):
    check(os.geteuid()!=0 and not sys.flags.optimize,'user')
    check(re.fullmatch('probe-[0-9]{2}',label),'label')
    w=BASE/label
    out=PRIVATE/label
    check(not w.exists() and not out.exists(),'new label required')
    reference=evidence()
    extra='0897de99aae35343f6736ed3f4cda15f32a5aa748ef1ac1f259621c5594b5c6f'
    old=read(PRIVATE/'probe-18/build.json',extra)
    check(old['driver']=='a7505bdd6c7f50c76a81f5529a8e5a299baef34ea6b9e03909df8b654f46fb55' and old['firmware']==reference['firmware']
          and old['board']==reference['board'] and old['image_sha256']==reference['image_sha256']==KERNEL
          and all(sha(LAB/n)==h for n,h in old['source'].items()),'driver lineage')
    for d in ['vm-ddk-v18']+['board-ddk-v18-'+m for m in ('native-power','ged','board','no-sh','no-fw','wrong-path')]:
        ctrl=json.loads((BASE/d/'result.json').read_bytes())
        check(ctrl.get('control_result',ctrl.get('verified')) and not ctrl['hardware'] and
              ctrl['kernel']==KERNEL and ctrl['module']==old['files']['pvrsrvkm.ko'] and
              sha(BASE/d/'console.log')==ctrl['console'] and
              'BRVM memory counters zero' in (BASE/d/'console.log').read_text(errors='replace'),d)
    vm_verified()
    tbl=BASE/'vm-tables-05'
    table_pin='5a2b9eebab60bc0c0475f87d261f2d05e7b607ae148485af502a7326574a07c9'
    tables=read(tbl/'result.json',table_pin)
    check(tables['verified'] and not tables['hardware'] and not tables['firmware_started']
          and tables['vm_module']!=old['files']['pvrsrvkm.ko'] and tables['image']==KERNEL
          and tables['production_receipt']==old['driver']
          and all(sha(HERE/k)==h for k,h in tables['tests'].items()),'VM-only table checks')
    check([p['cores'] for p in tables['probes']]==[2,4,8],'CPU profiles')
    for p in tables['probes']:
        log=tbl/('console-%d.log'%p['cores'])
        check(p['verified'] and sha(log)==p['console'] and
              b'BR_VM_CPU_MAP cases=16 ok' in log.read_bytes() and
              b'BR_VM_DISPATCH memory=0 render=0' in log.read_bytes(),'MM and render tables')
    check(sha(KO/'arch/arm64/boot/Image')==KERNEL,'image')
    w.mkdir()
    local=['build_probe.py','vk_files.py','system_side.py','runtime.py','verify.c','hal.h',
           'link_check.c','vk_events.h','build_vk.py','quad.vert','rose.frag','guest.c','vk_stage.h','vk_runtime.h',
           'test_guest.c','vm_runtime.py','vm_runtime.c','mesa_client.c','build_mesa.py','build_egl.py','zink_check.h']
    sources={n:sha(HERE/n) for n in local}
    items,h=layout(files(w),w)
    (w/'vk_files.h').write_text(h)
    signed=PRIVATE/'probe-18/pvrsrvkm.ko'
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
          sha(B/'br_vk').encode(),sha(M/'rose-egl').encode(),sha(M/'zink_dri.so').encode(),b'BRGPU4:zink',b'/system/bin/rose-egl',
          b'gm9446_egl_gles_ok',b'BRGPU4-VULKAN',b'BRGPU4-RETURN',b'BRGPU4:module',b'BRGPU4:open',b'BRGPU4:vk',
          b'/sys/class/block',b'/sys/module/pvrsrvkm/parameters/bloodrose',b'BLOODROSE_HOST_PREFLIGHT_V1',
          b'/sys/class/drm/renderD128/device/driver',b'/dev/dri/renderD128',b'/system/bin/br_vk',b'/dev/pvr_sync',
          b'/vendor/lib64/hw/vulkan.mt6779.so',b'/linkerconfig/ld.config.txt')) and
          not any(t in raw for t in (b'EROVOLUMES',b'BRGPU3-',b'/dev/block/',b'/dev/mem',b'/system/bin/init',
                                   b'/dev/dri/card0',b'/system/bin/vm_link',b'LD_LIBRARY_PATH=')),'recovery init')
    check(evidence()==reference and all(sha(HERE/n)==p for n,p in sources.items()),'source drift')
    rec=old | dict(label=label,physical=False,android_uses_gpu=False,driver_receipt=DRIVER,instrumented_receipt=extra,
        hardware_reference=PROOF,table_check=table_pin,runner=BUILD,probe=sha(B/'br_vk'),runtime=SYS,vm=VM,host=result,
        mesa=MESA,zink=sha(M/'rose-egl'),dri=sha(M/'zink_dri.so'),
        files={'init':sha(w/'init'),'pvrsrvkm.ko':sha(signed),'vk-runtime':sha(archive)},
        source=old['source'] | {HERE.name+'/'+n:h for n,h in sources.items()})
    out.mkdir()
    for path in (w/'init',signed,archive):
        shutil.copyfile(path,out/path.name)
        check(sha(out/path.name)==rec['files'][path.name],'staging')
    (out/'build.json').write_text(json.dumps(rec,indent=2)+'\n')
    print(label,sha(out/'build.json'),rec['files']['vk-runtime'],archive.stat().st_size)
if __name__=='__main__': build(sys.argv[1])
