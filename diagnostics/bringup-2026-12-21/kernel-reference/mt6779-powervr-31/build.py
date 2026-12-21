#!/usr/bin/env python3
"""Rebuild and check BloodRose's private PowerVR port. No USB, network or insmod."""
import argparse, hashlib, json, os, platform, re, shutil, subprocess as sp, sys, time
from pathlib import Path as P

HERE = P(__file__).resolve().parent
WIN = HERE.parents[1]
ROOT = P('/opt/bloodrose/build')
BASE = ROOT/'mt6779-pvr-31'
OPPO = BASE/'upstream'
DDK = P('drivers/gpu/mediatek/gpu_rgx/m1.13ED5776728')
KS = ROOT/'selinux-xattr-kernel-11/source'
KO = ROOT/'kernel31-ft3518-01-link/out-copy'
TC = ROOT.parent/'toolchains/llvm-19.1.7-noble/root/usr'
LLVM = str(TC/'lib/llvm-19/bin')+'/'
KERNEL = 'ebbf6177d5ae521e9902af2816ef56ff366bccfa'
COMMIT = '235dfa346382bc864a73f37d2753cd491a072570'
TREE = '266a43d186db4fdd2adc8b695fbbe562847a0f9b'
GATE = P('drivers/clk/mediatek/clk-mt6779-mfg.c')
GATE_SHA = '86ddfc4815221570ed59f6a4688f698c4547f5f41889e3ae6537579c3660a73d'
CLOCK_PATCH = HERE.parent/'mt6779-power-vr-clock-module-02/clk-mt6779-mfg-bounds.patch'
PINS = {
    'arch/arm64/boot/Image':'7afdddeff0f14502d0bbde72d0d69a5df169c50d44535ff62506b27f9a76ab1e',
    'vmlinux.symvers':'f0e0eae225bf3c9530b5e68385bed3303930a596fc70b5aa14e4cb3c6c7a813e',
    '.config':'4158e248281451256d4d12ba0cc5d63642dd425db3e803d960a75a766bf39f10',
    'include/config/kernel.release':'85aa566bfec0a84d274848191b3ff483aa1f6c5b509c065e0eb1c302dd3fa88c',
    'include/generated/autoconf.h':'b5f1d0a6eb8c13b056438f698b533b155e2c3453d153d7781587039542bb9c74',
    'include/generated/utsrelease.h':'3df08483a66c8aedbab33b46ab62644748621564698e840a09af83228a75abc7',
}
ENV = dict(os.environ, LLVM=LLVM, ARCH='arm64', LLVM_IAS='1', CROSS_COMPILE='aarch64-linux-gnu-',
           MTK_PLATFORM='mt6779', MTK_GPU_VERSION='rgx lorne m1.13ED5776728',
           LD_LIBRARY_PATH=str(TC/'lib/x86_64-linux-gnu')+':'+str(TC/'lib/llvm-19/lib'),
           PATH=LLVM+':/usr/sbin:/usr/bin:/sbin:/bin', KBUILD_BUILD_VERSION='31',
           LC_ALL='C', GIT_OPTIONAL_LOCKS='0', GIT_TERMINAL_PROMPT='0', GIT_NO_LAZY_FETCH='1')

def check(ok, msg):
    if not ok:
        raise ValueError(msg)

def sha(p):
    check(p.is_file() and not p.is_symlink(), 'Missing input or symlink '+str(p))
    with p.open('rb') as f:
        return hashlib.file_digest(f, 'sha256').hexdigest()

def command(*cmd, cwd=None):
    return sp.check_output(cmd, cwd=cwd, env=ENV, text=True).strip()

def verify_inputs():
    check(sha(KS/GATE)==GATE_SHA, 'Kernel clock source changed')
    check(command('git','-C',KS,'rev-parse','HEAD') == KERNEL, 'Kernel revision')
    check(OPPO.resolve()==OPPO and OPPO.stat().st_uid in (0, os.getuid()), 'DDK path')
    def vendor(*args):
        return command('git','-c',f'safe.directory={OPPO}','-C',OPPO,*args)
    check(vendor('rev-parse','HEAD')==COMMIT, 'Unexpected OPPO revision')
    check(vendor('rev-parse',f'HEAD:{DDK}')==TREE, 'Unexpected PowerVR tree')
    tracked = vendor('ls-tree','-r','--full-tree','HEAD','--',str(DDK)).splitlines()
    check(len(tracked)>300, 'Sparse DDK')
    names=set()
    for line in tracked:
        desc, path = line.split('\t')
        mode, kind, git_hash=desc.split(' ')
        p=OPPO/path
        check(p.resolve()==p and p.is_file() and kind=='blob', path)
        data=p.read_bytes()
        check(hashlib.sha1(f'blob {len(data)}\0'.encode()+data).hexdigest()==git_hash,path)
        names.add(p)
    check({f for f in (OPPO/DDK).rglob('*') if f.is_file()}==names,'Extra DDK sources')
    for rel, pin in PINS.items():
        check(sha(KO/rel)==pin,rel)
    check(sha(WIN/'kernel-build/kernel31-ft3518-01/Image')==PINS['arch/arm64/boot/Image'],'Image')
    compiler = command(LLVM+'clang','--version').splitlines()[0]
    check('19.1.7' in compiler and compiler in (KO/'.config').read_text(),'Clang drift')
    return compiler

def log_run(cmd, name, root, env=None):
    logfile=root/name
    with logfile.open('x') as output:
        rc=sp.run(cmd,cwd=root,env=env or ENV,stdout=output,stderr=sp.STDOUT).returncode
    log=logfile.read_text()
    if rc:
        print('\n'.join(log.splitlines()[-22:]),file=sys.stderr)
        raise RuntimeError(name)
    check('ERROR: modpost:' not in log and 'WARNING: modpost:' not in log and
          'compiler differs' not in log and 'No rule to make' not in log,name)
    return log

def module_info(module, expected, symvers, work):
    metadata=command('modinfo',module)
    check('Machine:' in command('llvm-readelf','-h',module) and
          re.search(r'Machine:\s*AArch64',command('llvm-readelf','-h',module)),'Not AArch64')
    def field(name):
        return command('modinfo','-F',name,module).splitlines()
    check(field('name')==[expected],expected)
    check(field('depends')==[], 'Module dependencies')
    version=field('vermagic')[0]
    check(version.startswith((KO/'include/config/kernel.release').read_text().strip()+' ') and
          'modversions' in version and 'aarch64' in version, 'vermagic')
    imported = {n:int(crc,16) for crc,n in (l.split() for l in command(
        'modprobe','--show-modversions',module).splitlines())}
    check('module_layout' in imported and all(v==symvers.get(k) for k,v in imported.items()),'CRC mismatch')
    undefined = {l.split()[-1] for l in command('llvm-nm','--undefined-only',module).splitlines()}
    check(undefined==set(imported)-{'module_layout'}, 'Unversioned import '+str(undefined^set(imported)))
    text=command('llvm-nm',module)
    check('__kcfi_typeid_' in text,'CFI marker')
    if expected=='pvrsrvkm':
        check(set(field('firmware'))=={'rgx.fw','rgx.sh'} and 'DMA_BUF' in field('import_ns'),'DDK flags')
        check('mediatek,lorne' in metadata and 'br_lorne_precheck' in text,'DDK identity')
        check(not any(s.startswith(('ged_', 'mtk_gpufreq_', 'ion_', 'mt_gpufreq_')) for s in imported),'Legacy deps')
        check({'request_firmware_direct','dma_buf_vmap_unlocked','dma_buf_map_attachment_unlocked',
               'platform_get_irq','drm_dev_register'} <= set(imported),'Missing platform APIs')
    else:
        check('mediatek,mt6779-mfgcfg' in metadata, 'Clock alias')
    stripped=work/(module.stem+'.nodebug.ko')
    command('llvm-objcopy','--strip-debug',module,stripped)
    sect=work/(module.stem+'.text')
    command('llvm-objcopy','--dump-section',f'.text={sect}',module,work/(module.stem+'.objcopy'))
    return dict(name=expected, elf='ELF64 AArch64', file=module.name, sha256=sha(module), bytes=module.stat().st_size,
                without_debug=sha(stripped), text_sha256=sha(sect), vermagic=version, license=field('license'),
                firmware=field('firmware'), aliases=field('alias'), imported_namespaces=field('import_ns'),
                crc_count=len(imported), crc_match=True, unversioned=0, signed=bool(field('signer')),
                versions={k:f'0x{v:08x}' for k,v in sorted(imported.items())})

def host_tests(work, src):
    include = src/'services/system/rogue/rgx_mtk/mt6779'
    out={}
    for name in (('test_power', 'test_fw') if (include/'br_fw.h').is_file() else ('test_power',)):
        command('gcc','-std=c11','-O1','-g','-Wall','-Wextra','-Werror','-fno-omit-frame-pointer',
                '-fsanitize=address,undefined','-I',include,HERE/(name+'.c'),'-o',work/name)
        out[name]=json.loads(command('env','UBSAN_OPTIONS=halt_on_error=1','ASAN_OPTIONS=halt_on_error=1',work/name))
    return out

def prepare(work, patch):
    work.mkdir()
    header=work/'ko'
    header.mkdir()
    for name in ('Makefile','.config','include','scripts','arch','tools','source','vmlinux.symvers','vmlinux'):
        command('cp','-a','--reflink=auto',KO/name,header/name)
    shutil.copyfile(header/'vmlinux.symvers',header/'Module.symvers')
    check(not (header/'.config').samefile(KO/'.config'),'Shared kernel build')
    src=work/'src'
    shutil.copytree(OPPO/DDK,src)
    command('git','apply','--check',patch,cwd=src)
    command('git','apply',patch,cwd=src)
    config=(src/'include/config_kernel_user_mt6779.h').read_text()
    check('rgxcore_km_24.50.208.504.h' in config and '#define NO_HARDWARE' not in config,'Wrong GPU profile')
    gate=work/'gate'
    gate.mkdir()
    shutil.copyfile(KS/GATE,gate/GATE.name)
    command('git','apply','--check','-p4',CLOCK_PATCH,cwd=gate)
    command('git','apply','-p4',CLOCK_PATCH,cwd=gate)
    check('num_clk_ids = CLK_MFGCFG_NR_CLK' in (gate/GATE.name).read_text(),'Clock ID bound')
    (gate/'Makefile').write_text('obj-m += clk-mt6779-mfg.o\nccflags-y += -I$(srctree)/drivers/clk/mediatek\n')
    return src,header,gate

def build(label, patch, verify_existing=False):
    check(os.geteuid()!=0 and platform.system()=='Linux','Use non-root local WSL build')
    check(re.fullmatch('[a-z0-9-]{1,32}',label),'Bad label')
    work=BASE/('replay-'+label)
    check(work.parent.resolve()==BASE and not work.is_symlink(),'Build path')
    compiler=verify_inputs()
    start=time.monotonic()
    if verify_existing:
        src,header,gate=(work/v for v in ('src','ko','gate'))
        check((work/'input-hashes.json').read_text()==manifest(patch),'Verification inputs changed')
    else:
        check(not work.exists(),'Use a fresh build label')
        print('Preparing output',label,flush=True)
        src,header,gate=prepare(work,patch)
        (work/'input-hashes.json').write_text(manifest(patch))
    tests=host_tests(work,src)
    print(tests,flush=True)
    make=['make','--no-print-directory','-C',KS,'O='+str(header),'-j4']
    if not verify_existing:
        log_run(make+['modules_prepare'],'prepare.log',work)
    for rel,pin in PINS.items():
        if rel!='arch/arm64/boot/Image':
            check(sha(header/rel)==pin,'Prepared headers changed '+rel)
    if not verify_existing:
        print('Building gate and PVR',flush=True)
        log_run(make+['M='+str(gate),'modules'],'gate.log',work)
        log_run(make+['M='+str(src),'CONFIG_MTK_GPU_SUPPORT=m','modules'],'driver.log',work)
    log=(work/'driver.log').read_text()
    check('BTF [M]' in log and 'compiler differs' not in log,'Incomplete module log')
    syms={n:int(c,16) for c,n,*r in (line.split() for line in (header/'vmlinux.symvers').read_text().splitlines())}
    report={}
    for module,name in ((gate/'clk-mt6779-mfg.ko','clk_mt6779_mfg'),(src/'pvrsrvkm.ko','pvrsrvkm')):
        info=module_info(module,name,syms,work)
        print(module.name,info['crc_count'],info['text_sha256'],flush=True)
        report[name]=info
    check(verify_inputs()==compiler,'Original inputs drifted')
    result=dict(lab='CPH2205 F.72',built_for=31,ddk='1.13@5776728',bvnc='24.50.208.504',
        vendor_commit=COMMIT,vendor_tree=TREE,kernel_commit=KERNEL,
        inputs=json.loads(manifest(patch)),clang=compiler,tests=tests,
        warnings=sorted(set(line.partition('warning: ')[2] for line in log.splitlines() if 'warning: ' in line)),
        modules=report, hardware_exercised=False, android_uses_gpu=False, flashable=False,
        description='Offline module build and host models. No firmware loaded, hardware or display test.')
    if verify_existing:
        check(result==json.loads((work/'verification.json').read_text()),'Verification drift')
    else:
        (work/'verification.json').write_text(json.dumps(result,indent=2)+'\n')
    print('OK',label,round(time.monotonic()-start,1),'seconds')

def manifest(patch):
    files=[patch,CLOCK_PATCH,HERE/'test_power.c']
    if patch.name.endswith('-fw.patch'):
        files.append(HERE/'test_fw.c')
    return json.dumps({'base':PINS,'local':{p.name:sha(p) for p in files}},sort_keys=True)

if __name__=='__main__':
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('label')
    ap.add_argument('--verify-only',action='store_true')
    ap.add_argument('--patch',choices=('lorne-6.6-ccf.patch','lorne-6.6-fw.patch'),default='lorne-6.6-fw.patch')
    a=ap.parse_args()
    os.nice(10)
    build(a.label,HERE/a.patch,a.verify_only)
