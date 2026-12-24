"""Reproduce la comparación 31n/31o en esta PC, sin usar ADB ni conexiones."""
import json
from hashlib import sha256
from verificar_sinc import WORK, load, record, require

# Referencias archivadas al compilar las dos imágenes y al recibir los datos.
TRIALS={
    '31n':('physical-kernel31-glesn-20261224T022809Z',
           '4f86b9922465661208828c517fbd2c2dddeb943c36d8cedf58d126ef279508e2',
           'fc390d9091e787d5feca9eabe587df345d67ce2800a0f66f50f6711401079c96',
           '8aaf548776b16db7038598705ab08067745b611a4294e5bc79a8ce3f4c7163fa',
           '12d99d3b43db65a579cd28c30fb82b10aee4c722d77a895b3bfdd53150ecd8d1'),
    '31o':('physical-kernel31-gleso-20261224T023958Z',
           '236ae2ade43fbea915d0df5575379e6b38fcd563935c0cdefcfb68de6536d2c0',
           '1767849808c535100450a1f6221f21197f4ec199f2463eca92d2d4c5a6558116',
           '2168ff20023d179c2db4f2d821946aae7a3c55339ef67258f4f8f08592275838',
           '008f25ac1d49aad1a919eca6ded61ec8f4cba6b8343ee12130dbb4b782ebd524')
}
def wire(capture,filename,pin,prefix,count):
    data=(capture/filename).read_bytes()
    require(sha256(data).hexdigest()==pin,filename)
    tag,*numbers=data.split()
    require(tag==prefix and len(numbers)==count and all(n.isdigit() for n in numbers),filename)
    return list(map(int,numbers))

def analyze():
    trials={}
    refs=[]
    for name,(folder,gfx,launcher,inp,tch) in TRIALS.items():
        base=WORK/('physical-ui-gpu-'+name)
        comp,meta,manifest=record(base,gfx,launcher)
        refs.append((comp,meta,manifest))
        cap=WORK/folder/'capture'
        staged=load(cap/'staged.json')
        require(staged['wire_digest']==comp['provisional_bundle_sha256'] and staged['passed']
                and staged['verified']==staged['mounted']==5 and staged['staged'],'Carga en RAM')
        require(sha256((base/'gpu_flags.py').read_bytes()).hexdigest()==comp['flags_sha256'],'Muestreo')
        require(meta['inventory']['lib64/libbr_gles.so']['sha256']==
                sha256((base/'renderer-01/libbr_gles.so').read_bytes()).hexdigest(),'Compositor')
        magic,a,b,reader,packets,drops,down,up=wire(cap,'input-wire.bin',inp,b'BRINPUT/5',8)
        t=wire(cap,'touch-wire.bin',tch,b'BRTCH/2',16)
        require(magic==0x42524931 and t[:2]==[1112691761,2] and (reader&256)==256,'Formato')
        require((down,up)==tuple(t[8:10]) and down==up>0 and not drops and t[12:14]==[0,1],'Contactos')
        samples=[]
        for word in [a,b]:
            require(word>>28==8 and (word&15)==15,'Sin actividad, capa o confirmación GLES')
            require(not word&128,'Más de un inicio de Android detectado')
            n=(word>>8)&1023
            multi=(word>>18)&7
            require(0<multi<=n<1023,'Contador no comparable')
            bands=[None,[0,4],[4,8],[8,16],[16,32],[32,48],[48,64],[64,None]]
            lo=((word>>24)&15)*8
            tex,read=bands[(word>>4)&7],bands[(word>>21)&7]
            require(tex and read,'Descartada medición sin sincronizar')
            samples.append(dict(shown=n,multi_min=multi,texture_ms=tex,readback_ms=read,
                                compose_ms=[lo,lo+8 if lo<120 else None]))
        delta=samples[1]['shown']-samples[0]['shown']
        require(delta>0 and samples[1]['multi_min']>=samples[0]['multi_min'],'Sin avance comparable')
        trials[name]=dict(samples=samples,added=delta,taps=down,input_packets=packets,
                          dropped=drops,ft_errors=t[10],first_errno=t[11])
    (c,g,v),(d,h,w)=refs
    for key in ['policy_sha256','power_source_sha256','flags_sha256','composer_sha256']:
        require(c[key]==d[key],key)
    for key in ['hwc','f72','idc_sha256','rro_sha256','sync_config']:
        require(g[key]==h[key],key)
    require([x['name'] for x,y in zip(v['volumes'],w['volumes'],strict=True) if x!=y]==['graphics'],'Delta de imágenes')
    before,after=g['inventory'],h['inventory']
    require(before.keys()==after.keys() and [k for k in before if before[k]!=after[k]]==
            ['lib64/libbr_gles.so'],'Delta de archivos')
    return trials
if __name__=='__main__':
    print(json.dumps(analyze(),indent=2))
