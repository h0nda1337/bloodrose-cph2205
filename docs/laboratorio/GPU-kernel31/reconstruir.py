#!/usr/bin/env python3
"""Reproduce the 56-file DDK selection and audit the working 6.6.89 module.
WSL only. Does not invoke adb, sign a module or assemble a recovery.
"""
import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
from verificar import LAB, PRIVATE, KERNEL, inside, require, digest, read

from pathlib import Path as P
import struct
def sections(file):
    data=file.read_bytes()
    if data[:6]!=b'\x7fELF\x02\x01' or data[18:20]!=b'\xb7\x00':
        raise ValueError('Se requiere ELF64 ARM64')
    off=struct.unpack_from('<Q',data,40)[0]
    size,count,names=struct.unpack_from('<HHH',data,58)
    headers=[struct.unpack_from('<IIQQQQIIQQ',data,off+i*size) for i in range(count)]
    def read(h):
        return data[h[4]:h[4]+h[5]] if h[1]!=8 else b''
    strings=read(headers[names])
    result={}
    for h in headers[1:]:
        n=strings[h[0]:].split(b'\0',1)[0].decode('ascii')
        if n in result:
            raise ValueError('Sección ELF repetida')
        result[n]=(h[2],h[5],read(h))
    return result

TREE=P('/opt/bloodrose/build/mt6779-pvr-31')
GOLD=TREE/'ddk-12'
SOURCE=LAB/'ddk-memory31-07'
MERGE=PRIVATE/'mm-generation-02'
REF=TREE/'mm-reference-03/src'
ORIG=TREE/'upstream/drivers/gpu/mediatek/gpu_rgx/m1.13ED5776728'
PATCH=LAB/'lorne-6.6-fw.patch'
PIN='7bb1a1e3e0e6d252f71e73d9ee07341da3be39aed64168d2616055f4665f8ea4'
VM={
    'vm-ddk-v18':'b05b197a5faf72f947d37cb1f410ee93b8bf80c61ba0f83a362d9e853a54b6fb',
    'board-ddk-v18-board':'3b215b689a6d738b0266d0d40e823344e1ee2f7a49dd7d762d197b92338e62bc',
    'board-ddk-v18-ged':'08720c69d94545ecdfbb3a1c247c4d0eb8a85a734296c4f857623c78d8e29c57',
    'board-ddk-v18-native-power':'11e507a0a242a1b2f5bab8ab111838a8327e9b93a6af0709fe3cf1545d8bcfcb',
    'board-ddk-v18-no-fw':'167a02afb7909e25e7773d49d2a47a6d49fa38bd70a5a37c9221fe8d01d964ef',
    'board-ddk-v18-no-sh':'e5767674ca4b27cfe8d5662dcbcb682827a87f2d59547735a17ce2e8118b2ba4',
    'board-ddk-v18-wrong-path':'2c07acaef0e17f8486a6b6c0002433132db286f543824e90b7426e22bd91fbc3',
}

def pinned(path, pin):
    require(digest(path)==pin, path.name)
    return read(path)

def inputs():
    m=pinned(PRIVATE/'probe-19/build.json', PIN)
    for name,h in m['source'].items():
        require(digest(inside(LAB,name))==h, name)
    require(digest(LAB/'power/build_ident.py')=='7ab7b91dd2c377e222fff2392daf9050dfc6043ef41c490003e06777b1dc0d49','build_ident')
    d=pinned(GOLD/'driver.json',m['driver'])
    require(m['image_sha256']==d['image_sha256']==KERNEL,'Image #31')
    for f,h in [('src/pvrsrvkm.ko','sha256'),('pvrsrvkm.nodebug.ko','without_debug'),('pvrsrvkm.text','text_sha256')]:
        require(digest(GOLD/f)==d['module'][h], f)
    require(d['module']['crc_match'] and d['module']['crc_count']==269 and d['module']['unversioned']==0,'ABI')
    k=PRIVATE/'probe-19/pvrsrvkm.ko'
    require(digest(k)==m['files'][k.name] and k.read_bytes().startswith((GOLD/'pvrsrvkm.nodebug.ko').read_bytes()), 'Módulo original')
    return m,d

def recreate():
    # The pins were recorded as Git blob IDs. SHA-256 also covers the
    # resulting source file, after applying the 6.6 compatibility work.
    def gitid(b):
        return hashlib.sha1(('blob %d\0'%len(b)).encode()+b).hexdigest()
    patchset=read(MERGE/'inputs.json')
    require(len(patchset['files'])==56,'Revisión del perfil')
    merged=[]
    with tempfile.TemporaryDirectory(prefix='br-replay-') as tmp:
        dest=P(tmp)/'baseline'
        shutil.copytree(ORIG,dest,symlinks=True)
        subprocess.run(['git','apply',PATCH],cwd=dest,check=True)
        for name,row in sorted(patchset['files'].items()):
            left,base,right=[inside(r,name) for r in (dest,ORIG,REF)]
            a,b=base.read_bytes(),right.read_bytes()
            require(gitid(a)==row['oppo'] and gitid(b)==row['reference'],name)
            require(digest(left)==row['base'] and b'Dual MIT/GPLv2' in b[:1300],name)
            if left.read_bytes()!=a:
                b=subprocess.check_output(['git','merge-file','--stdout','--diff3',left,base,right])
                merged.append(name)
            require(hashlib.sha256(b).hexdigest()==row['adapted'] and
                    b==inside(MERGE/'src',name).read_bytes(),name)
    print('56 archivos reproducidos, fusiones de tres vías:',len(merged))
    for key in merged:
        print('  ',key)

def controls(m):
    for sub,h in VM.items():
        q=pinned(TREE/sub/'result.json',h)
        require(q['hardware'] is False and q['kernel']==KERNEL and
                q['module']==m['files']['pvrsrvkm.ko'] and q['label']=='probe-18',sub)
        require(q['control_result'] if sub.startswith('board') else q['verified'],sub)
    t=pinned(TREE/'vm-tables-05/result.json',m['table_check'])
    require(not t['hardware'] and t['production_receipt']==m['driver'] and t['image']==KERNEL and
            t['verified'] and sorted(p['cores'] for p in t['probes'] if p['verified'])==[2,4,8],'Tablas')
    for num,(mode,pin) in m['vm'].items():
        v=pinned(TREE/('vm-runtime-'+num)/'result.json',pin)
        require(v['verified'] and not v['hardware'] and v['mode']==mode and
                v['kernel']==KERNEL and v['runtime']==m['runtime'] and v['probe']==m['runner'],'VM '+num)
    print('Recibos de QEMU verificados. 7 controles del módulo, 3 configuraciones de tablas y 3 del entorno Android.')

def compare(d,label):
    new=TREE/label
    m=read(new/'driver.json')
    for key in ('source','kernel','image_sha256','compiler','reference','firmware','bvnc','oppo','ddk'):
        require(m[key]==d[key],key)
    for key in ('text_sha256','versions','vermagic','crc_match','crc_count','unversioned','license','signed'):
        require(m['module'][key]==d['module'][key],key)
    require(sorted(s.replace(str(new),str(GOLD)) for s in m['warnings'])==sorted(d['warnings']),'Avisos')
    f='pvrsrvkm.nodebug.ko'
    require(digest(new/f)==m['module']['without_debug'] and digest(new/'src/pvrsrvkm.ko')==m['module']['sha256'],
            'Contenido del módulo')
    x,y=sections(GOLD/f),sections(new/f)
    require(x.keys()==y.keys(),'Secciones')
    for k in x:
        require(x[k][:2]==y[k][:2],k)
        if k not in ('.note.gnu.build-id','.symtab'):
            require(x[k]==y[k],k)
    # Check all named symbols and every relocation. Only unreferenced AArch64
    # local mapping symbols marking data regions may differ in the stripped file.
    old,newsyms=[list(struct.iter_unpack('<IBBHQQ',s['.symtab'][2])) for s in (x,y)]
    changed=set()
    for j,(a,b) in enumerate(zip(old,newsyms,strict=True)):
        if a==b:
            continue
        for ent in (a,b):
            name=x['.strtab'][2][ent[0]:].split(b'\0',1)[0]
            require(name==b'$d' and ent[1]==ent[2]==ent[5]==0,'Símbolo '+str(j))
        changed.add(j)
    for k in x:
        if k.startswith('.rela'):
            require(all(t>>32 not in changed for _,t,_ in struct.iter_unpack('<QQq',x[k][2])),k+' símbolo')
    n=sum(len(v[2]) for v in x.values() if v[0]&4)
    print('Código idéntico en .text, .init.text y .exit.text:',n,'bytes')
    print('Símbolos locales $d distintos sin referencias:',len(changed))
    print('Módulo sin depuración idéntico byte a byte:',digest(GOLD/f)==digest(new/f))
    print('269 importaciones verificadas. Avisos coincidentes:',len(m['warnings']))

def mesa():
    from verificar import Z_PROOFS, Z_RECEIPT, Z_APP, Z_ARCHIVE, HERE
    base=LAB/'ddk-memory31-09'
    p=pinned(PRIVATE/'probe-21/build.json',Z_PROOFS['probe-21'][1])
    require(p['zink']==Z_APP and p['mesa']==Z_RECEIPT and p['image_sha256']==KERNEL
            and p['files']['vk-runtime']==Z_ARCHIVE and p['driver']==digest(GOLD/'driver.json'),'Cliente')
    for k,v in p['source'].items():
        require(digest(inside(LAB,k))==v,k)
    scripts={
        'run_native.py':'b9ed7720c2369e0a08676c7414cc42a8ffc8ed219c566928b1bbb10f01344c27',
        'run_driver.py':'5ab3b7dd7853f7214636438b8696516aa7b433fcb81d0710caf7372046212998',
        'test_driver.py':'de249dfc91af16d2a9562c240af59094fdb60ec764a9889e646fa4317f66d937',
        'test_native.py':'16b66965b97c12c2eaa1fdaa74182997d5b5c67adbed26f6988bfd34413f2f6e',
    }
    for n,h in scripts.items():
        require(digest(base/n)==h,n)
    m=pinned(TREE/'vulkan/mesa-01/verification.json',Z_RECEIPT)
    require(m['program']==Z_APP and digest(HERE.parent/'mesa-powervr-gm9446/demo/rose_zink.c')==m['demo'],
            'Programa de referencia')
    for n,h in m['sources'].items():
        require(digest(inside(base,n))==h,n)
    for item in ('mesa-01','mesa-02'):
        root=TREE/'vulkan'/item
        require(pinned(root/'verification.json',Z_RECEIPT)==m and digest(root/'br_zink')==Z_APP and
                digest(root/'original')==m['original'] and
                digest(root/'client.o')==digest(TREE/'vulkan/mesa-01/client.o'),item)
    for num,(mode,pin) in p['vm'].items():
        root=TREE/('vm-runtime-'+num)
        t=pinned(root/'result.json',pin)
        require(t['verified'] and not t['hardware'] and t['mode']==mode and t['kernel']==KERNEL
                and t['zink']==Z_APP and t['mesa']==Z_RECEIPT and t['probe']==p['runner']
                and t['runtime']==p['runtime'] and t['console']==digest(root/'console.log')
                and t['package']==digest(root/'initrd') and t['program']==digest(root/'files/init')
                and t['layout']==digest(root/'vk_files.h'),num)
        for n,h in t['inputs'].items():
            require(digest(inside(base,n))==h,n)
    print('Zink verificado. Mismo ejecutable en dos enlaces y controles ARM64 de carga, ausencia y alteración.')

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--compilar',type=int,choices=range(92,100),metavar='92..99',
                        help='directorio nuevo bajo la raíz de compilación, sólo si se pide')
    parser.add_argument('--mesa',action='store_true',help='Verificar también la reproducibilidad del cliente Zink')
    opt=parser.parse_args()
    require(sys.platform=='linux' and os.geteuid()!=0,'Ejecutar como usuario de compilación en WSL')
    m,d=inputs()
    controls(m)
    if opt.mesa:
        mesa()
    recreate()
    label='ddk-91'
    if opt.compilar is not None:
        label='ddk-%02d'%opt.compilar
        require(not (TREE/label).exists(),'Compilación existente')
        sys.path.insert(0,str(SOURCE))
        import build_driver
        require(build_driver.BASE==TREE,'Raíz de compilación')
        build_driver.b.ENV['KCFLAGS']=f'-ffile-prefix-map={TREE/label}/={GOLD}/'
        build_driver.build(label)
    compare(d,label)

if __name__=='__main__':
    main()
