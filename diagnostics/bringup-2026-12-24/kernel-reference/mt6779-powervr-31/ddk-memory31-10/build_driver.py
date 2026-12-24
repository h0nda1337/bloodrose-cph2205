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

MM_INPUT=LAB/'private/mm-generation-02'
MM_PIN='f454b5fe336bc04b4c6c66a95fdbc90d40ee6f57c5067f93edad7c10c130e7ba'
def apply_memory_update(src):
    manifest=MM_INPUT/'inputs.json'
    check(sha(manifest)==MM_PIN,'memory input manifest')
    spec=json.loads(manifest.read_bytes())
    check(spec['oppo']==b.COMMIT and spec['commit']=='25162927ed20ef5092eeb3efcca9efcb95976075'
          and spec['subdir']==str(b.DDK) and len(spec['files'])==56,'DDK versions')
    for name,pin in spec['files'].items():
        p=P(name)
        check(not p.is_absolute() and '..' not in p.parts and p.suffix in ('.c','.h')
              and p.parts[0] in ('generated','include','services','kernel') and
              'system' not in p.parts and 'volcanic' not in p.parts and
              'config_kernel_' not in name and 'rgxheapconfig.h' not in name,'memory paths')
        path=src/p
        check(sha(path)==pin['base'] and not path.is_symlink(),'pre-update '+name)
        data=(MM_INPUT/'src'/p).read_bytes()
        check(hashlib.sha256(data).hexdigest()==pin['adapted'] and
              b'Dual MIT/GPLv2' in data[:1300],'memory input '+name)
        path.write_bytes(data)
    ta=(src/RGX/'rgxta3d.c').read_text()
    for name in ('RGXCreateFreeList','RGXCreateHWRTDataSet','RGXCreateZSBufferKM2'):
        func=ta.split('PVRSRV_ERROR '+name+'(',1)[1].split('\n}',1)[0]
        check('PVRSRV_ERROR_NOT_IMPLEMENTED' not in func and 'return PVRSRV_OK;' in func,name)
    check('PMRRefPMR(psFreeList->psFreeListPMR);' in ta and
          'PMRUnrefPMR(psFreeList->psFreeListPMR);' in ta and
          'psFreeList->uiFreeListPMROffset + ui32MapSize <= uiPMRSize' in ta,'PMR checks')
    # Compile the exact sizes observed from the ARM64 F.72 library on the phone.
    bridge=src/'generated/rogue/mm_bridge/server_mm_bridge.c'
    with bridge.open('a') as f:
        for i,n,insz in [(37,'DEVMEMXINTRESERVERANGE',24),(42,'DEVMEMINTRESERVERANGE2',28)]:
            f.write(f'\nstatic_assert((PVRSRV_BRIDGE_MM_{n}) == {i});\n')
            f.write(f'static_assert(sizeof(PVRSRV_BRIDGE_IN_{n}) == {insz});\n')
            f.write(f'static_assert(sizeof(PVRSRV_BRIDGE_OUT_{n}) == 12);\n')

def memory_counters(src):
    """Observe return values only. Leave the bridge logic and all checks intact."""
    inputs={
        'mm':'f22d614a162658aaaa290266ed39547c784721b1b4f9620941a26bc542f1b019',
        'dmabuf':'8635363e85b81e0b17083eea3ea7a2cea6d6cd739cde39525616d32259b488a6',
        'rgxta3d':'b7353d0796f615a98860529e8f37f6a718c55c015c3f68557f2b6a607b664c94',
        'rgxtq':'aaa5c9f5a6fe07db94ee73ef12e7ffac59fb52c92afa33fa59a067e9fa05ec37',
    }
    operations=[
        ('mm','PhysmemNewRamBackedPMR','PMR'),
        ('mm','PhysmemNewRamBackedLockedPMR','LOCKED'),
        ('mm','DevmemIntMapPMR','MAP'),
        ('mm','DevmemIntReserveRange','RESERVE'),
        ('mm','DevmemIntMapPages','PAGES'),
        ('mm','DevmemXIntReserveRange','XRSV'),
        ('mm','DevmemXIntMapPages','XMAP'),
        ('mm','DevmemIntReserveRange2','RSV2'),
        ('mm','DevmemIntMapPMR2','MAP2'),
        ('dmabuf','PhysmemImportDmaBuf','IMPORT'),
        ('dmabuf','PhysmemExportDmaBuf','EXPORT'),
        ('rgxta3d','RGXCreateRenderContext','CONTEXT'),
        ('rgxta3d','RGXKickTA3D2','TA3D'),
        ('rgxtq','RGXSubmitTransfer2','TQ'),
    ]
    for section,h in inputs.items():
        path=src/'generated/rogue'/(section+'_bridge')/('server_'+section+'_bridge.c')
        check(sha(path)==h,section)
        old=path.read_text()
        changed=old
        for group,fn,counter in operations:
            if group!=section: continue
            key='\nPVRSRVBridge'+fn+'('
            check(changed.count(key)==1,fn)
            start=changed.index(key)
            end=changed.index('\n}',start)
            output='ps'+fn+'OUT->eError'
            check(output in changed[start:end] and changed[start:end].count('return 0;')==1,fn)
            marker='\tbr_complete_op(BR_OP_'+counter+', (int)'+output+');\n'
            pos=changed.index('\treturn 0;',start,end)
            changed=changed[:pos]+marker+changed[pos:]
        check(re.sub(r'(?m)^\tbr_complete_op\(BR_OP_[A-Z0-9]+, \(int\)ps\w+OUT->eError\);\n','',changed)==old,section)
        path.write_text('#include "br_trace.h"\n'+changed)

def service_results(src):
    # Record only the typed result of normal graphics operations. No argument data.
    groups={'mm':46,'dmabuf':3,'cache':3,'cmm':3,'srvcore':17,'sync':10,
            'rgxcmp':8,'rgxta3d':16,'rgxtq':5,'rgxtq2':8,'rgxkicksync':4,'pvrtl':8}
    for section,count in groups.items():
        file=src/'generated/rogue'/(section+'_bridge')/('server_'+section+'_bridge.c')
        orig=file.read_text()
        methods=re.findall(r'\bSetDispatchTableEntry\(\s*(PVRSRV_BRIDGE_\w+),\s*(PVRSRV_BRIDGE_\w+),\s*PVRSRVBridge(\w+),',orig)
        check(len(methods)==count,section)
        t=orig
        for g,c,fn in methods:
            key='\nPVRSRVBridge'+fn+'('
            check(t.count(key)==1,fn)
            i=t.index(key)
            end=t.index('\n}',i)
            result='ps'+fn+'OUT->eError'
            check(result in t[i:end] and t[i:end].count('\treturn 0;')==1,fn)
            pos=t.index('\treturn 0;',i,end)
            mark='\tbr_service('+g+', ('+c+'), '+result+', '+result+' == PVRSRV_ERROR_RETRY);\n'
            t=t[:pos]+mark+t[pos:]
        check(re.sub(r'(?m)^\tbr_service\([^\n]+\);\n','',t)==orig,'preserve '+section)
        file.write_text(('' if '#include "br_trace.h"' in t else '#include "br_trace.h"\n')+t)
    cpu=src/ENVL/'pvr_bridge_k.c'
    t=cpu.read_text()
    needle='eError = PMRMMapPMR(psPMR, ps_vma, uiProtFlags);'
    check(t.count(needle)==1,'CPU mapping status')
    cpu.write_text(t.replace(needle,needle+'\n\tbr_cpu_result((int)eError);'))

def annotate(src):
    memory_counters(src)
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
    bridge=ENVL/'pvr_bridge_k.c'
    check(sha(src/bridge)=='6b6a0138aa38bc358d0b25f150a6d13089aec6b9ab6938dbaab2b9933a982d90','bridge baseline')
    check(re.search(r'^#define PVRSRV_BRIDGE_MM\s+6UL$',(src/'services/include/pvr_bridge.h').read_text(),re.M)
          and re.search(r'^#define PVRSRV_BRIDGE_MM_DEVMEMINTMAPPAGES\s+PVRSRV_BRIDGE_MM_CMD_FIRST\+24$',
                        (src/'generated/rogue/mm_bridge/common_mm_bridge.h').read_text(),re.M),'MM labels')
    call='error = BridgedDispatchKM(psConnection, &sBridgePackageKM);'
    tap='\n\tbr_dispatch(sBridgePackageKM.ui32BridgeID, sBridgePackageKM.ui32FunctionID,\n' \
        '\t\t    sBridgePackageKM.ui32InBufferSize, sBridgePackageKM.ui32OutBufferSize, (int)error);'
    original=(src/bridge).read_text()
    # Preserve Linux 6.6's active/requested permission invariant. Do not set
    # any VMA bits. Retain PMR and shared-map checks in the original code.
    shutil.copyfile(HERE/'br_cpu_map.h',src/'include/br_cpu_map.h')
    start=original.index('\t/* Note: PMRMMapPMR')
    end=start
    guard='\t/* Strip potential writes from read-only CPU mappings only. */\n' \
          '\tif (br_cpu_map_clear(ps_vma->vm_flags))\n' \
          '\t\tvm_flags_clear(ps_vma, VM_MAYWRITE);\n\n'
    check('VM_MAYWRITE' not in original,'base VMA profile')
    mmap=original.index('PVRSRV_MMap(struct file')
    lookup=original.index('\teError = PVRSRVLookupHandle(',mmap)
    guard2='\tif (!br_cpu_map_allowed(ps_vma->vm_flags))\n\t\treturn -EACCES;\n\n'
    original=original[:lookup]+guard2+original[lookup:start]+guard+original[end:]
    original='#include "br_cpu_map.h"\n'+original
    check(original.count('#include "br_cpu_map.h"')==1 and
          original.count('PMRMMapPMR(psPMR, ps_vma, uiProtFlags);')==1 and
          'PVRSRV_CHECK_CPU_WRITEABLE(psPMR->uiFlags)' in (src/'services/server/common/pmr.c').read_text()
          and 'PVRSRV_ERROR_PMR_NOT_PERMITTED' in (src/'services/server/common/pmr.c').read_text()
          and 'ps_vma->vm_flags & VM_SHARED' in (src/ENVL/'pmr_os.c').read_text(),'PMR policy')
    (src/bridge).write_text(original)
    instrument(bridge,[(call,call+tap)])
    check((src/bridge).read_text().removeprefix('#include "br_trace.h"\n').replace(tap,'')==original,
          'preserve dispatch and return')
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
    apply_memory_update(src)
    annotate(src)
    table_layout.apply(src)
    service_results(src)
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
            [MM_INPUT/'inputs.json',HERE/'br_cpu_map.h',HERE/'build_driver.py',HERE/'table_layout.py',HERE/'br_mfg.c',HERE/'br_trace.h',PATCH,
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
    check(all(name in command('llvm-nm',mod) for name in ('br_trace','br_complete_op','br_memory_get','br_dispatch','br_service','br_cpu_result')),'telemetry')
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
