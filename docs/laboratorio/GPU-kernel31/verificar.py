"""Comprueba evidencia privada ya guardada. No requiere teléfono, red ni WSL."""
from pathlib import Path
from hashlib import sha256
import json
import re
import sys

HERE=Path(__file__).resolve().parent
BASE=HERE.parents[2] / 'work/bloodrose'
LAB=BASE/'kernel-reference/mt6779-powervr-31'
PRIVATE=LAB/'private'
KERNEL='7afdddeff0f14502d0bbde72d0d69a5df169c50d44535ff62506b27f9a76ab1e'
P19='a8786d079a2db56c74259e98ef563fd44fbdd334487112d3f39ff82a168e133d'
Z_PROOFS={
    'probe-22':('232259621f535201bcdea207149e9ce13b5fbcea100306e29de9f9030ad691c1',
                '94bb57b03f3128891dcffab2eb3f65d3fbf971a3125fb9b3e781ee0b60eb70fb'),
    'probe-20':('92c15c503dd1c3a7cf268f22760f1f44c53ce1552cacd8190e54c3a739c1c342',
                '10eb989b30b4c7b0b2bcdf41f2ee7c2388d962a9886a054beab1e2457f2b4002'),
    'probe-21':('de2b835b0885803b8543beff4b91fce48a6e4aa4d5aec619b454a43e074a36d9',
                'f49faf3cdbe97aa3a71cec722f4a5de9bf6e751923ad4a607f9e570f75fd0b0d'),
}
Z_ARCHIVE='077999833bfc15e1ab76a01b34dc6d6d56b0c052f6b2684334260d5815480c39'
Z_APP='a940713bc45112c30694b149955cf51b333b036a77b446747ad2e8fa0d08a805'
Z_RECEIPT='d978705e16cec72d3e1787a5f4b30a74a2a03b41e634e29c9516967b9bcdb6bd'
MM_PINS={'mm-generation-01':'5dc95b89ef287537fce4c825f9a02f9c47868a4b880e560d9664db56f87a0832',
         'mm-generation-02':'f454b5fe336bc04b4c6c66a95fdbc90d40ee6f57c5067f93edad7c10c130e7ba'}

def require(ok,name):
    if not ok:
        raise ValueError(name)

def digest(path):
    h=sha256()
    with path.open('rb') as f:
        for chunk in iter(lambda:f.read(2**20),b''):
            h.update(chunk)
    return h.hexdigest()

def read(p):
    return json.loads(p.read_bytes())

def inside(root,rel):
    p=(root/rel.replace('\\','/')).resolve()
    require(p.is_relative_to(root.resolve()),'Ruta fuera del laboratorio')
    return p

def zink_expected(warning):
    lines=[
        "BR_MESA hal=1",
        "stage=start frontend=osmesa driver=zink mesa=22.1.7",
        "BR_MESA instance=1",
        "BR_MESA device=1",
        "stage=screen vendor=0x1010 device=0x24208504 name=zink (PowerVR Rogue GM9446)",
        "stage=context renderer=zink (PowerVR Rogue GM9446) version=2.1 Mesa 22.1.7",
        "stage=readback frame=0 pixels=4096 mismatches=0 max_delta=0 front_errors=0",
        "stage=readback frame=1 pixels=4096 mismatches=0 max_delta=0 front_errors=0",
        "result=gm9446_zink_readback_ok",
    ]
    if warning:
        lines.insert(4,"WARNING: Some incorrect rendering might occur because the selected Vulkan device (PowerVR Rogue GM9446) doesn't support base Zink requirements: feats.features.fillModeNonSolid have_EXT_custom_border_color have_EXT_line_rasterization ")
    return ('\n'.join(lines)+'\n').encode('ascii')

def egl_expected(warning):
    lines=[
        "stage=start frontend=egl driver=zink mesa=22.1.7",
        "BR_MESA hal=1",
        "BR_MESA instance=1",
        "BR_MESA device=1",
        "stage=egl version=1.5 vendor=Mesa Project",
        "stage=context renderer=zink (PowerVR Rogue GM9446) version=OpenGL ES 2.0 Mesa 22.1.7",
        "stage=draw shader=GLSL_ES_100 texture=RGBA8_2x2",
        "stage=gles frame=0 pixels=4096 mismatches=0",
        "stage=gles frame=1 pixels=4096 mismatches=0",
        "stage=gles frame=2 pixels=4096 mismatches=0",
        "stage=gles frame=3 pixels=4096 mismatches=0",
        "result=gm9446_egl_gles_ok"
    ]
    if warning:
        lines.insert(4,"WARNING: Some incorrect rendering might occur because the selected Vulkan device (PowerVR Rogue GM9446) doesn't support base Zink requirements: feats.features.fillModeNonSolid have_EXT_custom_border_color have_EXT_line_rasterization ")
    return ('\n'.join(lines)+'\n').encode('ascii')

def check_zink(tag,meta,m,d,fields):
    egl=tag=='probe-22'
    app,build,archive=Z_APP,Z_RECEIPT,Z_ARCHIVE
    if egl:
        app='3153b72b43fb95f21f95fe6ae00efe1d57bab84a14aa7ff2ecb913c6ae0a2cf4'
        build='536cbfddbbeff4ce249a51bde4d7a2e53ca64ff5f47a9dd2622626c76ffa8cb0'
        archive='b3ff8c27d502f480594438b929d07b48100bbd69c07890be88eab0e6de9c3292'
        require(meta['dri']=='a8691e4cd9a949b86f0a84aa82fcf5a7ea104f94acf6e6ce4bc5e7b771764e42'
                and d['op_ta3d']-d['zink_base_jobs']==4 and d['verified'] is True,'EGL 1.5 y GLES 2')
    require(m['receipt']==Z_PROOFS[tag][1] and d['zink_probe']==meta['zink']==app
            and meta['mesa']==build and meta['files']['pvrsrvkm.ko']==d['module_sha256']
            and meta['files']['vk-runtime']==d['vk_archive']==archive
            and meta['probe']==d['vk_probe'] and d['zink_attempt']==1,'Selección de Mesa')
    require(d['zink_stage'] in range(13 if egl else 10) and d['zink_warning'] in (0,1)
            and d['zink_base_jobs']==2 and d['zink_base_ctx']==1 and d['zink_base_calls']>0
            and d['br_calls']>d['zink_base_calls'] and d['op_context']>1 and d['op_ta3d']>=4
            and d['up']==d['down']>=1 and not d['svc_fail'] and not d['br_rejects']
            and not d['err_ta3d'] and not d['diagnostics'],'Contadores Zink')
    require(all(str(d[k])==fields.get(k) for k in d if k.startswith('zink_')),tag+' USB Mesa')
    passed=d['verified'] is True
    if passed:
        exact=(egl_expected if egl else zink_expected)(d['zink_warning'])
        require(tag!='probe-20' and d['zink_hash']==sha256(exact).hexdigest() and
                len(exact)==d['zink_log_size'] and d['zink_stage']==(12 if egl else 9) and d['zink_completed']==1 and
                d['zink_setup']==d['zink_status']==d['zink_signal']==d['zink_log_error']==0 and
                not d['mismatches'],tag+' imagen Mesa')
    else:
        require(tag=='probe-20' and d['zink_stage']==4 and not d['zink_completed']
                and d['zink_log_error']==3 and d['zink_log_size']==670 and d['zink_status']==0
                and set(d['mismatches'])=={'zink_stage','zink_completed','zink_transcript','zink_log_error'},
                tag+' ensayo de comparación')
    require(m['mesa_zink_verified']==passed,tag+' estado de Zink')
    return dict(mesa_zink_verified=passed,additional_ta3d=d['op_ta3d']-d['zink_base_jobs'],
                additional_contexts=d['op_context']-d['zink_base_ctx'],
                additional_calls=d['br_calls']-d['zink_base_calls'],
                zink_pixels=(16384 if egl else 8192) if passed else 0,zink_program_sha256=d['zink_probe'],
                **(dict(egl='1.5',gles='2.0',gles_frames=4) if egl else {}),
                zink_transcript_sha256=d.get('zink_hash'),mismatches=d['mismatches'])

def receipt(folder):
    proof=folder/'verified.json'
    m=read(proof)
    tag=m['label']
    require(re.fullmatch(r'probe-\d{2}',tag) and folder.name=='proof-'+tag.replace('-',''),folder.name)
    require(re.fullmatch(r'physical-gpu-survey31-\d{8}T\d{6}Z',m['run']),tag)
    path=inside(BASE,m['run'])
    require(m['reviewed'] and m['kernel']==31 and m['board']=='CPH2205'
            and m['partitions_written']==['recovery'] and not m['android_uses_gpu'],tag)
    for name,h in m['files'].items():
        require(digest(inside(path,name))==h,tag+' '+name)
    require(re.findall(r"Writing '([^']+)'",(path/'package/flash.log').read_text())==['recovery'],tag)
    stock=read(path/'post-coloros.json')
    require(stock['model']==m['board'] and stock['properties']['sys.boot_completed']=='1'
            and 'F.72' in stock['properties']['ro.build.version.ota'] and stock['observed_utc']==m['returned_utc'],tag)
    require(digest(path/'package/recovery.img')==m['image_sha256']==read(path/'package/build.json')['candidate_sha256'],tag)
    pkg=inside(PRIVATE,tag)
    meta=read(pkg/'build.json')
    require(digest(pkg/'build.json')==m['receipt'] and meta['image_sha256']==KERNEL and meta['kernel']==31,tag)
    for root,objs in ((LAB,meta['source']),(pkg,meta['files'])):
        for filename,h in objs.items():
            require(digest(inside(root,filename))==h,tag+' '+filename)
    d=read(path/'driver.json')
    require(d==m['driver'] and d['module_sha256']==meta['files']['pvrsrvkm.ko'],tag)
    wire=(path/'gpu-wire.bin').read_bytes()
    renderer=tag!='probe-04'
    steps=['module','open']+(['vk'] if renderer else [])
    combined=tag in Z_PROOFS
    if combined:
        steps.append('zink')
    protocol=4 if renderer else 3
    intro=''.join('BRGPU%d:%s\n'%(protocol,stage) for stage in steps).encode()
    require(d['steps']==steps and wire.startswith(intro),tag+' etapas')
    header,body=wire[len(intro):].split(b'\n',1)
    require(header==('BRGPU/%d %d %s'%(protocol,len(body),sha256(body).hexdigest())).encode(),tag+' USB')
    rows=body.decode('ascii').splitlines()
    values=dict(row.split('=',1) for row in rows)
    require(len(values)==len(rows) and all(str(d.get(k))==v for k,v in values.items()),tag+' datos USB')
    zink={}
    if combined:
        require(digest(proof)==Z_PROOFS[tag][0],tag+' huella física')
        zink=check_zink(tag,meta,m,d,values)
    result=bool(renderer and (d['verified'] or combined))
    if result:
        require(d['vk_completed']==1 and d['vk_stage']==10 and d['vk_result']==0
                and d['vk_log_size']==287 and d['vk_signal']==d['vk_status']==d['vk_err']==0
                and d['op_ta3d']>=2 and d['op_context']>=1 and not d['diagnostics']
                and not [v for v in d['mismatches'] if not (combined and v.startswith('zink_'))]
                and d['fw_started']==d['drm_valid']==1,tag+' dibujo')
    require(bool(m.get('offscreen_verified'))==result,tag+' estado')
    if tag=='probe-19':
        expected=dict(op_ta3d=2,err_ta3d=0,op_context=1,br_calls=640,br_mm=332,
                      br_rejects=0,svc_good=423,svc_cpu=91,svc_cpuerr=0,svc_retry=0,
                      svc_fail=0,up=7,down=7,power_err=0,um_total=0)
        require(result and digest(proof)==P19 and
                d['vk_archive']==meta['files']['vk-runtime'] and d['vk_probe']==meta['probe']
                and all(d[k]==v and str(v)==values.get(k) for k,v in expected.items()),tag+' control físico')
    fields='fw_started drm_valid up down br_calls br_rejects br_mm op_context op_ta3d op_tq op_xrsv op_xmap op_rsv2 op_map2 svc_good svc_retry svc_fail svc_cpu svc_cpuerr svc_first vk_stage vk_err vk_result vk_signal vk_completed diagnostics'.split()
    if combined:
        fields+='zink_setup zink_stage zink_completed zink_log_size zink_log_error zink_warning zink_signal zink_status zink_base_calls zink_base_jobs zink_base_ctx'.split()
    return dict(probe=tag,source_receipt=m['receipt'],proof_sha256=digest(proof),
                recovery_sha256=m['image_sha256'],module_sha256=d['module_sha256'],
                partition='recovery',coloros_f72=True,returned_utc=m['returned_utc'],
                offscreen_verified=result,metrics={k:d[k] for k in fields if k in d},**zink)

ANDROID = {
    'physical-kernel31-gles-20261224T010729Z': '99ab90c3a8efff8a5d16b725bf9517770cbca504d9b61dbf17f3e98a2bac7281',
    'physical-kernel31-glesj-20261224T012414Z': 'db65411f42305ede6e7532cf36ed7b61b3d0ac88e64032d7ee09161307202ab0',
    'physical-kernel31-glesk-20261224T014233Z': '6aa4f7167bdb56a4546b64d97e2c3ef852a5f1c832600878172f6aee20767684',
    'physical-kernel31-glesl-20261224T020057Z': '6f20aacac2962477ba5a30138d78d5d19fedd0b953cf8fee88965c52c957c5b4',
    'physical-kernel31-glesm-20261224T021543Z': '04fcf56744f7a7fd2297dc4deab0c3d7dbb17292b97f15d6a39bdf25b1b11495',
    'physical-kernel31-glesn-20261224T022809Z': '62f382e6cb41adf3c0dee5934203848eb5c23d9458966cecd0f792c91878605c',
    'physical-kernel31-gleso-20261224T023958Z': 'f8fc513df09a1ffe8e3df0b8983c7ed77aa6dba9efce3cec7530a08185f606c9',
    'physical-kernel31-glesp-20261224T030119Z': 'fa083cb0db6d90e8f181e7bced5bbb415e6eca2b48ab67c98762104504706ac9',
    'physical-kernel31-glesq-20261224T032632Z': '569eb5ecb294b74216e85bc2f9c3ea146ab84c6ea5d7daa3c47cc60405d51343',
}

def ui_evidence(folder, pin):
    """Recheck the archived recovery, its reports and the independent visual record."""
    d=inside(BASE,folder)
    require(d.parent==BASE.resolve() and digest(d/'verification.json')==pin,'Recibo de pantalla '+folder)
    v=read(d/'verification.json')
    files=v['evidence_sha256']
    require({'package/recovery.img','package/build.json','package/flash.log','capture/run.json',
             'capture/input.json','capture/input-wire.bin','post-coloros.json',
             'observacion-visual.json','capture/staged.json'}<=files.keys(),'Evidencias de pantalla incompletas')
    for item,h in files.items():
        require(digest(inside(d,item))==h,'Cambió '+item)
    run=read(d/'capture/run.json')
    stage=read(d/'capture/staged.json')
    flash=(d/'package/flash.log').read_bytes()
    require(v['kernel_build']==run['kernel_build']==31 and run['kernel_sha256']==v['kernel_sha256']==KERNEL and
            v['device']=='CPH2205' and v['write_target']=='recovery' and
            re.findall(rb"Writing '([^']+)'",flash)==[b'recovery'] and
            re.search(rb"Writing 'recovery'\s+OKAY",flash) and
            files['package/recovery.img']==run['recovery_sha256']==v['recovery_sha256'] and
            stage==v['staged'] and stage['verified']==stage['mounted']==5 and stage['passed'] and stage['staged'],
            'Arranque del dispositivo')
    require(re.fullmatch('gpu-31[a-z]',v['variant']),'Nombre del candidato')
    src=inside(BASE,'physical-ui-'+v['variant'])
    l=src/'launcher-01'
    g=src/'graphics-02'
    require(digest(l/'compile.json')==run['compile_sha256'],'Lanzador')
    comp=read(l/'compile.json')
    require(digest(inside(l,comp['binary']))==comp['elf_sha256'] and
            digest(l/'manifest.json')==comp['manifest_sha256']==run['manifest_sha256'] and
            comp['provisional_bundle_sha256']==stage['wire_digest'] and
            comp['provisional_bundle_bytes']==stage['staged_bytes'] and
            digest(src/'power_gpu.h')==comp['power_source_sha256'] and
            digest(src/'gpu_flags.py')==comp['flags_sha256'] and
            digest(g/'verification.json')==comp['graphics_evidence_sha256'],'Origen de la imagen')
    gfx=read(g/'verification.json')
    require(gfx['verified'] and digest(inside(g,gfx['image']))==gfx['image_sha256']==run['volume_sha256']['graphics']
            and comp['composer_sha256']==gfx['composer_sha256'],'Volumen de gráficos')
    for sub,key in [('composer-02','hwc'),('renderer-01','renderer')]:
        side=src/sub
        require(digest(side/'build.json')==gfx[key],'Inventario del compositor')
        obj=read(side/'build.json')
        for filename,h in obj.get('inputs',obj.get('source',{})).items():
            require(digest(inside(src,filename))==h,filename)
        for filename,h in obj.get('sources',{}).items():
            require(digest(inside(side,filename))==h,filename)
        for filename,h in obj['files'].items():
            path=gfx['primary'] if key=='hwc' else 'lib64/'+filename
            require(digest(inside(side,filename))==h==gfx['inventory'][path]['sha256'],filename)
    post=read(d/'post-coloros.json')
    prop=post['properties']
    require(post==v['coloros_return'] and prop['ro.product.model']=='CPH2205' and
            prop['ro.bootmode']=='normal' and prop['sys.boot_completed']=='1' and
            prop['ro.build.version.ota']=='CPH2205_11.F.72_2720_202604151915' and post['kernel']=='4.19.191+' and
            post['recovery_install_log_sha256']==files['package/flash.log'],'Retorno a ColorOS')
    rec=read(d/'capture/input.json')
    require(rec==v['dispatch'] and rec['status']=='observed' and
            rec['sha256']==files['capture/input-wire.bin'],'Informe BRINPUT')
    raw=(d/'capture/input-wire.bin').read_bytes()
    version=comp['display_report']['input_protocol']
    require(version in {'BRINPUT/3','BRINPUT/4','BRINPUT/5','BRINPUT/6','BRINPUT/7'} and raw.startswith(version.encode()+b' ')
            and re.fullmatch(rb'BRINPUT/[34567](?: [0-9]{1,10}){8}\n',raw),'Formato de entrada')
    magic,wa,wb,reader,sync,lost,down,up=map(int,raw.split()[1:])
    require(magic==0x42524931 and (sync,lost,down,up)==tuple(rec[k] for k in
            ('packets','dropped','btn_down','btn_up')),'Contadores de entrada')
    a,b=rec['android_a'],rec['android_b']
    stages=["none","eglGetPlatformDisplay","dlopen_zink","dri_symbol","client_identity","dlopen_vulkan","HMI","render_node","open_vk0","hal_api","hal_opened","instance_extensions","vkCreateInstance","instance_valid","device_query_ready","physical_count","physical_list","physical_present","check_GM9446","vkCreateDevice","logical_created","egl_version","render_permissions","sync_permissions"]
    states=['unknown','fallback_home','launcher_resumed','launcher_resumed_and_layer','launcher_anr_or_crash',
            'wizard_anr_or_crash','system_ui_anr_or_crash','system_server_anr_or_crash']
    for word,s in [(wa,a),(wb,b)]:
        require(word>>28==8 and s and bool(word&1)==s['log'] and bool(word&2)==s['wizard_resumed']
                and bool(word&4)==s['wizard_layer'],'Muestra HWC')
        if version=='BRINPUT/3':
            require(((word>>3)&31)==s['latest_fallback'],'Motivo HWC')
        else:
            profile=version in ('BRINPUT/5','BRINPUT/6','BRINPUT/7') and bool(word&8)
            state=None if profile else states[(word>>4)&7]
            require(state==s['framework'] and bool(word&128)==s['multiple_system_starts'],
                    'Estado de las aplicaciones')
            if version=='BRINPUT/5':
                levels=[None,[0,4],[4,8],[8,16],[16,32],[32,48],[48,64],[64,None]]
                texture=levels[(word>>4)&7] if profile else None
                readback=levels[(word>>21)&7] if profile else None
                require(s['texture_ms']==texture and s['readback_ms']==readback and
                        bool(texture)==bool(readback) and s['multi_clipped']==(s['multi']==7) and
                        s['cost_clipped']==(s['mean_cost_floor_ms']==120) and
                        s['shown_clipped']==(s['shown']==1023),'Tiempos de composición')
            if version=='BRINPUT/6':
                statuses=('unavailable','invalid_input','wrong_hardware','api_version','extension_query',
                          'extension_missing','format_unsupported','not_importable','dimensions','usage',
                          'allocator_rejected','descriptor_supported')
                code=(((word>>4)&7) | (((word>>21)&7)<<3)) if profile else 0
                valid=(code&15)==11
                require((code<=11 or valid) and s['ahb']==statuses[code&15] and
                        s['import_tested'] is False and s['multi_clipped']==(s['multi']==7) and
                        s['cost_clipped']==(s['mean_cost_floor_ms']==120) and
                        s['shown_clipped']==(s['shown']==1023) and
                        s['dedicated_only'] is (bool(code&16) if valid else None) and
                        s['cpu_read_desc'] is (bool(code&32) if valid else None),'Descriptor de hardware')
            if version=='BRINPUT/7':
                code=(((word>>4)&7) | (((word>>21)&7)<<3)) if profile else 0
                require(code<=50 and s['final_copy_saved_pct_floor']==((code-1)*2 if code else None)
                        and s['final_copy_interval_pct']==(2 if code else None)
                        and s['multi_clipped']==(s['multi']==7)
                        and s['cost_clipped']==(s['mean_cost_floor_ms']==120)
                        and s['shown_clipped']==(s['shown']==1023),'Filas conservadas del compositor')
            if not word&8:
                meta=(word>>8)&0xfffff
                phase,detail,error=(meta>>5)&31,(meta>>10)&63,meta>>16
                require(phase<len(stages) and s['stage']==stages[phase] and detail==s['detail']
                        and meta&31==s['latest_fallback'] and (meta<=31 or meta&31==4)
                        and not any(s[k] for k in ('shown','multi','mean_cost_floor_ms'))
                        and (('0x%04x'%(0x3000+error)) if error else None)==s['egl_error'],'Inicio de EGL')
                continue
            require(s['shown']>0 and s['log'] and s['latest_fallback'] is None,'Clasificación GLES')
        cap=7 if version in ('BRINPUT/5','BRINPUT/6','BRINPUT/7') else 63
        require((word>>8)&1023==s['shown'] and (word>>18)&cap==s['multi']<=s['shown']
                and ((word>>24)&15)*8==s['mean_cost_floor_ms'],'Contadores HWC')
    growing=all(t['log'] and t['wizard_resumed'] and t['wizard_layer'] for t in [a,b]) and (
        b['shown']>a['shown'] and b['multi']>=a['multi'])
    proof=v['gpu_proof']
    require(growing==proof['counter_increased_while_setup_visible'] and not proof['zero_copy']
            and not proof['hwui_app_acceleration_verified'],'Alcance del resultado GLES')
    return dict(variant=v['variant'],date=v['preflight'],receipt=pin,recovery=v['recovery_sha256'],
                staged_sha256=stage['wire_digest'],model=post['model'],boot_verified=True,
                android_a=a,android_b=b,hwc_setup_proof=growing,
                added_frames_floor=b['shown']-a['shown'] if growing else None,
                added_multi_floor=b['multi']-a['multi'] if growing else None)

def report():
    proofs=[receipt(p) for p in sorted(PRIVATE.glob('proof-probe[0-9][0-9]')) if (p/'verified.json').is_file()]
    require(any(t['probe']=='probe-19' and t['offscreen_verified'] for t in proofs),'Falta el control físico')
    require(Z_PROOFS.keys()<={t['probe'] for t in proofs} and
            any(t.get('mesa_zink_verified') for t in proofs),'Falta el control de Zink')
    for m,pin in MM_PINS.items():
        f=PRIVATE/m
        require(digest(f/'inputs.json')==pin,m)
        inputs=read(f/'inputs.json')
        for name,meta in inputs['files'].items():
            require(digest(inside(f/'src',name))==meta['adapted'],name)
    control=PRIVATE/'stock-01/result.json'
    x=read(control)
    require(x['cleanup'] and not x['kernel31'] and x['readback']
            and 'frames=2 pixels=24576 bad=0' in x['lines'][-1],'Control de fábrica')
    android=[ui_evidence(name,pin) for name,pin in ANDROID.items()]
    return dict(schema=3,board='CPH2205',gpu='PowerVR Rogue GM9446',
                kernel_build=31,kernel_sha256=KERNEL,stock_control_sha256=digest(control),
                android_composition_verified=any(r['hwc_setup_proof'] for r in android),
                hwui_app_acceleration_verified=False,android_trials=android,results=proofs)

if __name__=='__main__':
    data=report()
    if sys.argv[1:]==['--json']:
        print(json.dumps(data,indent=2))
    elif not sys.argv[1:]:
        require(read(HERE/'verification.json')==data,'Actualiza el informe después de nuevas pruebas')
        print('Evidencias verificadas:',len(data['results']))
        print('Dibujo fuera de pantalla:',[r['probe'] for r in data['results'] if r['offscreen_verified']])
        print('Mesa y Zink:',[r['probe'] for r in data['results'] if r.get('mesa_zink_verified')])
        print('Composición en el asistente:',[r['variant'] for r in data['android_trials'] if r['hwc_setup_proof']])
    else:
        raise SystemExit('Uso: python -B verificar.py [--json]')
