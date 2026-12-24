#!/usr/bin/env python3
"""Package a reviewed DDK and static test process locally. No USB actions."""
import re, json, sys, shutil
from pathlib import Path as P
import build_driver as d
from build_driver import BASE, HERE, LAB, KO, F72, check, sha, command
from build_survey import emit

PIN='a7505bdd6c7f50c76a81f5529a8e5a299baef34ea6b9e03909df8b654f46fb55'
DDK=BASE/'ddk-12'

def sign(work):
    check(sha(DDK/'driver.json')==PIN,'DDK receipt')
    doc=json.loads((DDK/'driver.json').read_bytes())
    check(d.evidence()==doc['compiler'] and d.source_pins()==doc['source'],'DDK source')
    info=doc['module']
    base=json.loads((BASE/'ddk-07/driver.json').read_bytes())
    check(sha(BASE/'ddk-07/driver.json')=='8dcef3e323cabb97e722347b671609becd56d18355dc5d2d20f2c66bd012a611' and
          all(info['versions'].get(k)==v for k,v in base['module']['versions'].items()),'baseline imports')
    routines=set(('DevmemXIntReserveRange DevmemXIntUnreserveRange DevmemXIntMapPages DevmemXIntUnmapPages '
                  'DevmemIntReserveRange2 DevmemIntUnreserveRange2 DevmemIntMapPMR2 DevmemIntUnmapPMR2 '
                  'DevmemIntChangeSparse2 RGXCreateFreeList RGXCreateZSBufferKM2 RGXCreateHWRTDataSet').split())
    symbols={l.split()[-1] for l in command('llvm-nm',DDK/'src/pvrsrvkm.ko').splitlines() if l.strip()}
    check(routines<=symbols and {'PVRSRVBridgeRGXCreateZSBuffer2','PVRSRVBridgeRGXCreateFreeList',
          'PVRSRVBridgeDevmemXIntMapPages','PVRSRVBridgeDevmemIntReserveRange2'}<=symbols,'MM services')
    src=DDK/'pvrsrvkm.nodebug.ko'
    check(sha(src)==info['without_debug'] and info['crc_match'] and info['crc_count']==269
          and info['versions']==base['module']['versions']
          and 'sysfs_emit_at' in info['versions']
          and 'kmalloc_size_roundup' in info['versions']
          and all(x.endswith(('[-Wunused-but-set-variable]','[-Wimplicit-fallthrough]'))
                  for x in doc['warnings']), 'DDK review')
    check(re.search(r'\.word\s+0x36b1c5a6\s+0*4 <init_module>:',
                    command('llvm-objdump','-d','-j','.init.text',src)), 'KCFI marker')
    check(not command('modinfo','-F','signer',src) and not command('modinfo','-F','depends',src),'DDK form')
    dest=work/'pvrsrvkm.ko'
    command(KO/'scripts/sign-file','sha256',KO/'certs/signing_key.pem',KO/'certs/signing_key.x509',src,dest)
    check(command('modinfo','-F','sig_hashalgo',dest)=='sha256' and command('modinfo','-F','signer',dest)
          and command('modprobe','--show-modversions',dest)==command('modprobe','--show-modversions',src),
          'signature or kernel versions')
    return doc,dest

def build(label):
    check(re.fullmatch(r'probe-[0-9]{2}',label),'label')
    work=BASE/label
    out=LAB/'private'/label
    check(not work.exists() and not out.exists(),'use a new label')
    work.mkdir()
    doc,signed=sign(work)
    base=LAB/'survey/init.c'
    check(sha(base)=='504a1c5bbbabaf55467a2d63cbd6e4149825488869cb973056905816f552dd3d','survey')
    cfg=json.loads((F72/'firmware.json').read_bytes())
    fw,sh=cfg['firmware'],cfg['shader']
    headers=emit(signed).replace('BRGPU1-SNAPSHOT','BRGPU3-DRIVER').replace('BRGPU1-RETURN','BRGPU3-RETURN')
    for key,item in [('FW',fw),('SH',sh)]:
        headers+=f'\n#define {key}_SHA "{item["sha256"]}"\n#define {key}_BYTES {item["bytes"]}\n'
    (work/'checks.h').write_text(headers)
    src=base.read_text()
    src=src[:src.index('static int read_survey(void)')]+(HERE/'drm_guest.c').read_text()+'\n'+src[src.index('/* Also report sysfs'):]
    for a,b in [('read_survey()','read_survey(fd)'),('profile=survey31','profile=driver31'),('BRGPU/1 ','BRGPU/3 ')]:
        src=d.ident.replace_once(src,a,b)
    (work/'init.c').write_text(src)
    for name in ['drm.h','drm_mode.h']:
        h=work/'include/drm'/name
        h.parent.mkdir(exist_ok=True,parents=True)
        shutil.copyfile(KO/'usr/include/drm'/name,h)
    args=['-I',work/'include','-I',work,'-Wall','-Wextra','-Werror','-Wno-unused-function',
          '-fstack-protector-strong','-D_FORTIFY_SOURCE=2','-O2']
    command('aarch64-linux-gnu-gcc','-static','-s','-ffunction-sections','-fdata-sections',
            '-Wl,--gc-sections',*args,work/'init.c','-o',work/'init')
    raw=(work/'init').read_bytes()
    check(raw[18:20]==b'\xb7\x00' and all(t in raw for t in (sha(signed).encode(),fw['sha256'].encode(),
          sh['sha256'].encode(),b'BRGPU3-DRIVER',b'BRGPU3-RETURN',b'BRGPU3:module',b'BRGPU3:open',
          b'/sys/class/block',b'/sys/module/pvrsrvkm/parameters/bloodrose',b'BLOODROSE_HOST_PREFLIGHT_V1',
          b'/sys/class/drm/renderD128/device/driver',b'/dev/dri/renderD128')) and
          not any(t in raw for t in (b'EROVOLUMES',b'BRGPU1-',b'BRGPU2-',b'/dev/block/',b'/dev/mem',
                                      b'/system/bin/init',b'/dev/dri/card0')), 'init')
    rec=dict(label=label,driver=PIN,kernel=31,image_sha256=doc['image_sha256'],module='pvrsrvkm',
             signature_hash='sha256',ddk=doc['ddk'],bvnc=doc['bvnc'],board=doc['reference'],
             firmware={v['file']:v['sha256'] for v in [fw,sh]},
             files={'init':sha(work/'init'),'pvrsrvkm.ko':sha(signed)},
             source=doc['source']|{'survey/init.c':sha(base),'survey/build_survey.py':sha(LAB/'survey/build_survey.py'),
                    f'{HERE.name}/build_guest.py':sha(HERE/'build_guest.py'),f'{HERE.name}/drm_guest.c':sha(HERE/'drm_guest.c')},
             physical=False,android_uses_gpu=False)
    out.mkdir()
    for f in rec['files']:
        shutil.copyfile(work/f,out/f)
        check(sha(out/f)==rec['files'][f],f)
    (out/'build.json').write_text(json.dumps(rec,indent=2)+'\n')
    print(label,sha(out/'build.json'),rec['files'],flush=True)

if __name__=='__main__':
    build(sys.argv[1])
