#!/usr/bin/env python3
"""Private CPH2205 recovery build. Start from the pinned OPPO tree every time."""
from pathlib import Path as P
import hashlib, sys, json, re, shutil, os
import table_layout
HERE = P(__file__).resolve().parent
LAB = HERE.parent
ROOT = LAB.parents[1]
POWER = LAB/'power'
F72 = ROOT/'target-powervr-f72-01'
IDENT = ROOT/'physical-gpu-survey31-20261221T012436Z'
BOARD = P('services/system/rogue/rgx_mtk/mt6779')
ENVL = P('services/server/env/linux')
DRM = P('kernel/drivers/staging/imgtec')
RGX = P('services/server/devices/rogue')
PATCH = LAB/'lorne-6.6-fw.patch'
sys.path.insert(0, str(LAB))
sys.path.insert(0, str(POWER))
if hashlib.sha256((LAB/'build.py').read_bytes()).hexdigest() != '651b0875a2480a004786898065044da800686cd1841c7895f27189c7ef59fa59':
    raise RuntimeError('Unreviewed base')
import build as b
from build import check, sha, command, log_run, KO, KS, BASE
import build_ident as ident

def evidence():
    check(os.geteuid()!=0, 'local build user')
    check(sha(PATCH)=='761ceddbfce21bb1500ef9a682dc7aa69cbe0afa1ff5231ddca87c97a4625acf','patch')
    check(sha(IDENT/'identity.json')=='6147973b0c073b7b306e37b314cfe1a9bbe74c0d26ae8b0d2da94ac8c3f46cac'
          and sha(IDENT/'post-coloros.json')=='a4363d9c1c182d58c0f241008ff0b6d7a5106dfff53574eb86982ca4005db308','board')
    rec=json.loads((IDENT/'identity.json').read_bytes())
    check(rec['verified'] and rec['peak']==4 and rec['live']==0xd00090 and
          rec['end']==rec['end2']==0x800000 and rec['bvnc']=='0018003200d001f8', 'unverified GPU')
    proven=LAB/'private/id-02'
    check(sha(proven/'build.json')=='027c34b7866372a20b06562bca14c897817b8905b7c3c30cd31e6581712bc2b1', 'module build')
    inputs=json.loads((proven/'build.json').read_bytes())
    check(inputs['files']['br_gpu_ident.ko']==rec['module_sha256'],'reference')
    for f,digest in inputs['source'].items():
        check(sha(POWER/f)==digest,f)
    check(sha(F72/'firmware.json')=='75df3d973e2d74c4e8a1fd7181de3b4151048414dd09d2ba127099f95698decb','firmware')
    fw=json.loads((F72/'firmware.json').read_bytes())
    for k in ['firmware','shader']:
        check(sha(F72/fw[k]['file'])==fw[k]['sha256'],k)
    check(sha(LAB/'survey/build_survey.py')=='df26f187697c8f9f483b39e0fea42ea1117388e57fb617c338a5eecd6ba99102','builder')
    ident.preflight()
    return b.verify_inputs()

def annotate(src):
    def instrument(path, rules):
        file=src/path
        s=file.read_text()
        for before,after in rules:
            check(s.count(before)==1, str(path)+': '+before)
            s=s.replace(before,after)
        file.write_text('#include "br_trace.h"\n'+s)
    def after(needle, msg):
        return needle,needle+'\n\tbr_trace('+msg+');'
    def before(needle,msg):
        return needle, 'br_trace('+msg+');\n\t'+needle
    instrument(DRM/'pvr_platform_drv.c',[
        after('ret = pvr_drm_load(ddev, 0);','BR_LOAD, ret ? ret : 1'),
        after('ret = drm_dev_register(ddev, 0);','BR_REGISTER, ret ? ret : 1')])
    instrument(DRM/'pvr_drm.c',[
        after('srv_err = PVRSRVCommonDeviceCreate(ddev->dev, deviceId, &priv->dev_node);',
              'BR_CREATED, srv_err ? -(int)srv_err : 1')])
    instrument(ENVL/'module_common.c',[
        after('PVRSRV_ERROR eError = pvr_sync_init(psDeviceNode->psDevConfig->pvOSDevice);',
              'BR_SYNC, eError ? -(int)eError : 1'),
        after('eError = PVRSRVCommonDeviceInitialise(psDeviceNode);',
              'BR_INITIALISE, eError ? -(int)eError : 1')])
    instrument(RGX/'rgxpower.c',[
        after('eError = RGXDoStart(psDeviceNode);', 'BR_START, eError ? -(int)eError : 1'),
        before('HTBSyncPartitionMarker(psDevInfo->psRGXFWIfSysInit->ui32MarkerVal);','BR_STARTED, 1')])
    (src/'include/br_trace.h').write_bytes((HERE/'br_trace.h').read_bytes())
    # Keep the real signature through storage and dispatch, including on KCFI.
    for name, changes in (
        ('include/tlintern.h', [('void                    (*pfProducerCallback)(void);',
                                 'TL_STREAM_SOURCECB      pfProducerCallback;')]),
        ('common/tlstream.c', [('(void(*)(void))pfProducerCB;', 'pfProducerCB;'),
                               ('((TL_STREAM_SOURCECB)psStream->pfProducerCallback)(',
                                'psStream->pfProducerCallback(')]),
    ):
        file=src/'services/server'/name
        s=file.read_text()
        for before, after in changes:
            check(s.count(before)==1, str(file))
            s=s.replace(before,after)
        file.write_text(s)

def prepare(work):
    src=work/'src'
    shutil.copytree(b.OPPO/b.DDK, src)
    command('git','apply','--check',PATCH,cwd=src)
    command('git','apply',PATCH,cwd=src)
    check(sha(src/BOARD/'br_mfg.c')=='b05cfc3aed281fcee5e9b72dc7cd7ea56cc9828710ebc21206a4e8bc8996bd42','MFG base')
    check(sha(src/BOARD/'br_fw.h')=='58b6f0d7b7d5e597b57e06327322666144016f9b475fd9f55ffce25926cf37c1','metadata')
    shutil.copyfile(HERE/'br_mfg.c',src/BOARD/'br_mfg.c')
    for f in ('lorne_domains.h','lorne_board.h'):
        shutil.copyfile(POWER/f,src/BOARD/f)
    annotate(src)
    table_layout.apply(src)
    # The PowerVR process-stats PID is stored at ksize(p) - sizeof(u32).
    # An allocation of only bytes+4 does not own any remaining slab padding.
    # Reserve the complete bucket up front on both tracked allocation paths.
    # OSFreeMem still accounts for the same ksize and recovers the PID there.
    alloc=src/ENVL/'allocmem.c'
    text=alloc.read_text()
    for name in ('kmalloc','kzalloc'):
        old=name+'(ui32Size + ALLOCMEM_MEMSTATS_PADDING, GFP_KERNEL)'
        check(text.count(old)==1,old)
        text=text.replace(old,name+'(kmalloc_size_roundup((size_t)ui32Size + ALLOCMEM_MEMSTATS_PADDING), GFP_KERNEL)')
    alloc.write_text(text)
    with (src/'Makefile').open('a') as mf:
        mf.write('\nccflags-y += -I$(src)/include -Werror=cast-function-type-strict\n')
    config=(src/'include/config_kernel_user_mt6779.h').read_text()
    check('rgxcore_km_24.50.208.504.h' in config and '#define NO_HARDWARE' not in config
          and '#define SUPPORT_NATIVE_FENCE_SYNC' in config,'GPU config')
    return src

def source_pins():
    return {str(p.relative_to(LAB)):sha(p) for p in
            [HERE/'build_driver.py',HERE/'table_layout.py',HERE/'br_mfg.c',HERE/'br_trace.h',PATCH,
             POWER/'lorne_domains.h',POWER/'lorne_board.h',LAB/'build.py']}

def build(label):
    check(re.fullmatch(r'ddk-[0-9]{2}',label), 'new build label')
    work=BASE/label
    check(not work.exists(), 'build directory in use')
    compiler=evidence()
    sources=source_pins()
    work.mkdir()
    print('verified source trees and physical id-02',flush=True)
    src=prepare(work)
    header=ident.WORK
    make=['make','--no-print-directory','-C',KS,'O='+str(header),'-j4','M='+str(src),'CONFIG_MTK_GPU_SUPPORT=m','modules']
    log=log_run(make,'driver.log',work)
    check('BTF [M]' in log and 'compiler differs' not in log,'build incomplete')
    for cmdfile in (src/DRM/'.pvr_drm.o.cmd',src/BOARD/'.br_mfg.o.cmd',src/ENVL/'.module_common.o.cmd',
                    src/'services/server/common/.tlstream.o.cmd'):
        flags=cmdfile.read_text()
        check('-fsanitize=kcfi' in flags and '-fno-sanitize=kcfi' not in flags and
              '-Werror=cast-function-type-strict' in flags,'CFI flags')
    mod=src/'pvrsrvkm.ko'
    syms={n:int(c,16) for c,n,*r in (l.split() for l in (header/'Module.symvers').read_text().splitlines())}
    info=b.module_info(mod,'pvrsrvkm',syms,work)
    imp=set(info['versions'])
    check({'clk_rate_exclusive_get','regulator_get_mode','__clk_is_enabled','of_iomap','kmalloc_size_roundup'}<=imp,'board hooks')
    check(not any(n.startswith(('clk_set_', 'regulator_set_', 'regulator_enable','regulator_disable',
                               'dev_pm_opp_','__devm_regulator_get')) for n in imp),'DVFS')
    check('br_trace' in command('llvm-nm',mod),'telemetry')
    check(compiler==evidence() and sources==source_pins(),'drift during the build')
    result=dict(label=label,kernel=31,image_sha256=b.PINS['arch/arm64/boot/Image'],ddk='1.13@5776728',
                bvnc='24.50.208.504',oppo=b.COMMIT,compiler=compiler,source=sources,
                reference=sha(IDENT/'identity.json'),firmware=sha(F72/'firmware.json'),module=info,
                warnings=[l.strip() for l in log.splitlines() if 'warning:' in l],
                physical=False,firmware_executed=False)
    (work/'driver.json').write_text(json.dumps(result,indent=2)+'\n')
    print(label,'imports',len(imp),'warnings',len(result['warnings']),'driver.json',sha(work/'driver.json'))

if __name__=='__main__':
    build(sys.argv[1])
