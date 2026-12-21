#!/usr/bin/env python3
"""CPH2205, build the single-cycle identification probe in the local WSL environment."""
import json, sys, re, shutil, os
from pathlib import Path as P
from hashlib import sha256

HERE=P(__file__).resolve().parent
SURVEY=HERE.parent/'survey'
sys.path.insert(0,str(SURVEY))
import build_survey as base
from build_survey import sha, run, check, KO, WORK, KS, PVR, ROOT

def preflight():
    check(sha(SURVEY/'build_survey.py')=='df26f187697c8f9f483b39e0fea42ea1117388e57fb617c338a5eecd6ba99102' and
          sha(SURVEY/'init.c')=='504a1c5bbbabaf55467a2d63cbd6e4149825488869cb973056905816f552dd3d','unreviewed loader')
    f=ROOT/'physical-gpu-survey31-20261221T002933Z/survey.json'
    check(sha(f)=='2951aa3c4a73c0f8b422a13cc2c4eed855ec0300e223d3303a499a6a979a8d68','physical evidence changed')
    v=json.loads(f.read_text())
    check(v['domains_on']==[4] and v['clk_mux_hz']==99999985 and v['vgpu11_uv']==600000 and
          v['vsram_others_uv']==875000 and v['vgpu11_mode']==2 and v['pll_pcw']==0x040f6276 and
          v['power_status_stable'] and v['ack1']==0x180000 and v['ack2']==0,'hand-off mismatch')
    pins=json.loads((HERE.parent/'verification-fw.json').read_bytes())['inputs']['base']
    for n,expected in pins.items():
        check(sha(KO/n)==expected,n)
        if n not in ['arch/arm64/boot/Image','vmlinux.symvers']:
            check(sha(WORK/n)==expected,n)
    check(sha(WORK/'Module.symvers')==pins['vmlinux.symvers'],'Kbuild symbols')
    check((KO/'certs/signing_key.x509').read_bytes() in (KO/'arch/arm64/boot/Image').read_bytes(),'kernel certificate')
    return sha(f),pins['arch/arm64/boot/Image']

def test(out):
    run('gcc','-std=c11','-O1','-g','-Wall','-Wextra','-Werror','-no-pie','-fsanitize=address,undefined',
        '-fno-omit-frame-pointer',out/'test_domains.c','-o',out/'test')
    response=json.loads(run('env','UBSAN_OPTIONS=halt_on_error=1','ASAN_OPTIONS=halt_on_error=1',out/'test'))
    check(response=={'cycles':1000,'entry_rejections':48,'poll_timeouts':21,'guard_errors':2},'host tests')
    return response

def verify_and_sign(mod,expected,out):
    sym={s.split()[1]:int(s.split()[0],16) for s in (WORK/'Module.symvers').read_text().splitlines() if s}
    imp={s.split()[1]:int(s.split()[0],16) for s in run('modprobe','--show-modversions',mod).splitlines()}
    names={s.split()[-1] for s in run('llvm-nm','--undefined-only',mod).splitlines()}
    check(names==imp.keys()-{'module_layout'} and 'module_layout' in imp and
          all(sym[k]==v for k,v in imp.items()),'kernel symbol versions')
    check({'of_iomap','log_write_mmio','clk_rate_exclusive_get','regulator_get_voltage','regulator_get_mode'}<=names,'board ABI')
    check(not any(re.search(r'(?:regulator_set_|clk_set_|regulator_enable|regulator_disable|regmap_write|request_irq|request_firmware|dma_alloc)',n)
                  for n in names),'unexpected control')
    check(run('modinfo','-F','name',mod)==expected and not run('modinfo','-F','depends',mod),'module')
    check(re.search(r'\.word\s+0x36b1c5a6\s+0*4 <init_module>:',run('llvm-objdump','-d','-j','.init.text',mod)),
          'CFI marker')
    stripped=out/'no-debug.ko'
    signed=out/(expected+'.signed.ko')
    run('llvm-objcopy','--strip-debug',mod,stripped)
    run(KO/'scripts/sign-file','sha256',KO/'certs/signing_key.pem',KO/'certs/signing_key.x509',stripped,signed)
    check(run('modinfo','-F','sig_hashalgo',signed)=='sha256' and run('modinfo','-F','signer',signed),'signature')
    check(run('modprobe','--show-modversions',signed)==run('modprobe','--show-modversions',mod),'signed CRCs')
    return signed,imp

def replace_once(s,a,b):
    check(s.count(a)==1,a)
    return s.replace(a,b)

def main(name):
    check(re.fullmatch(r'id-[0-9]{2}',name),'build name')
    out=PVR/name
    dest=HERE.parent/'private'/name
    check(not out.exists() and not dest.exists(),'new workdir required')
    evidence,kernel=preflight()
    out.mkdir()
    files=['br_gpu_ident.c','lorne_domains.h','lorne_board.h','test_domains.c']
    for f in files:
        shutil.copyfile(HERE/f,out/f)
    tests=test(out)
    (out/'Kbuild').write_text('obj-m += br_gpu_ident.o\n')
    print(run('make','--no-print-directory','-C',KS,'O='+str(WORK),'M='+str(out),'-j4','modules'))
    signed,imp=verify_and_sign(out/'br_gpu_ident.ko','br_gpu_ident',out)
    hdr=base.emit(signed).replace('BRGPU1-SNAPSHOT','BRGPU2-IDENTIFY').replace('BRGPU1-RETURN','BRGPU2-RETURN')
    init=(SURVEY/'init.c').read_text()
    for a,b in [('br_gpu_survey.ko','br_gpu_ident.ko'),('bloodrose_gpu_survey','bloodrose_gpu_id'),
                ('profile=survey31','profile=ident31'),('BRGPU/1 ','BRGPU/2 ')]:
        init=replace_once(init,a,b)
    (out/'checks.h').write_text(hdr)
    (out/'ident.c').write_text(init)
    run('aarch64-linux-gnu-gcc','-static','-O2','-s','-ffunction-sections','-fdata-sections','-Wl,--gc-sections',
        '-Wall','-Wextra','-Werror','-Wno-unused-function','-fstack-protector-strong','-D_FORTIFY_SOURCE=2',
        '-I',out,out/'ident.c','-o',out/'init')
    raw=(out/'init').read_bytes()
    check(all(tok in raw for tok in [sha(signed).encode(),b'BRGPU2-IDENTIFY',b'BRGPU2-RETURN',b'/sys/class/block',
              b'/sys/kernel/bloodrose_gpu_id',b'BLOODROSE_HOST_PREFLIGHT_V1']) and
          not any(tok in raw for tok in [b'BRGPU1-',b'/dev/block/',b'/dev/mem',b'EROVOLUMES',b'/system/bin/init']), 'init')
    dest.mkdir()
    shutil.copyfile(signed,dest/'br_gpu_ident.ko')
    shutil.copyfile(out/'init',dest/'init')
    receipt=dict(kernel=31,image_sha256=kernel,reference=evidence,run=name,tests=tests,
        source={s:sha(HERE/s) for s in files+['build_ident.py']},files={s:sha(dest/s) for s in ['init','br_gpu_ident.ko']},
        module='br_gpu_ident',signature_hash='sha256',certificate=sha(KO/'certs/signing_key.x509'),
        imports=imp,physical=False,opp_changes=False,voltage_changes=False,rgx_writes=False)
    (dest/'build.json').write_text(json.dumps(receipt,indent=2)+'\n')
    print(name,sha(dest/'build.json'),len(imp),tests,receipt['files'])
if __name__=='__main__':
    main(sys.argv[1])
