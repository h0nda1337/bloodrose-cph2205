"""Build a pinned, private ARM64 runtime in RAM. No system image or personal data."""
from pathlib import Path as P
import json,re,hashlib
from runtime import LINKER, HAL, allowed, sha, check, OUT as R
HERE=P(__file__).resolve().parent
LAB=HERE.parent
PRIVATE=LAB/'private'
BASE=P('/opt/bloodrose/build/mt6779-pvr-31')
B=BASE/'vulkan/hal-03'
M=BASE/'vulkan/egl-01'
MESA='536cbfddbbeff4ce249a51bde4d7a2e53ca64ff5f47a9dd2622626c76ffa8cb0'
PROOF='486e21b970b80cd9659686408cafe72263e177204d461eee37b8408117d70e24'
DRIVER='c1264630aaf518f4126ee84a6223c63849b8868363023711ac9e7faf6e27cfd4'
RUNTIME='c6cf4db485a23d85c1a408f02d96d026889e335811283e9f9b6621c3111641c7'
BUILD='ae249508083a05a2ba02443fc67e87a02614ecf514f61b98acaf3fc2dea69ac2'
KERNEL='7afdddeff0f14502d0bbde72d0d69a5df169c50d44535ff62506b27f9a76ab1e'
def read(p,pin):
    check(sha(p)==pin,'digest: '+p.name)
    return json.loads(p.read_bytes())
def evidence():
    doc=read(PRIVATE/'proof-probe04/verified.json',PROOF)
    data=doc['driver']
    check(doc['receipt']==DRIVER and doc['reviewed'] and data['verified'] and data['registered']==1
          and data['fw_started']==1 and data['nodes']==2 and not data['diagnostics']
          and data['up']==data['down']==3 and not data['power_fault'] and
          doc['partitions_written']==['recovery'],'incomplete hardware test')
    source=read(PRIVATE/'probe-04/build.json',DRIVER)
    check(source['files']['pvrsrvkm.ko']==data['module_sha256']==sha(PRIVATE/'probe-04/pvrsrvkm.ko')
          and source['image_sha256']==KERNEL,'kernel or driver mismatch')
    for k,h in source['source'].items():
        check(sha(LAB/k)==h,'probe source')
    return source
def android():
    doc=read(R/'manifest.json',RUNTIME)
    check(doc['vndk']==31 and doc['model']=='CPH2205' and 'F.72' in doc['ota'] and
          len(doc['files'])==77 and doc['root']==[HAL,LINKER] and
          doc['reader']==sha(HERE/'runtime.py'),'runtime profile')
    files=doc['files']
    names={P(p).name for p in files}
    check(len(names)==len(files) and all(set(m['needed'])<=names for m in files.values()),'dependency closure')
    check(sum(m['size'] for m in files.values())==doc['bytes']==30253216,'runtime size')
    result={}
    for p,info in files.items():
        check(allowed(p),'unapproved path')
        f=R/'files'/p[1:]
        check(f.is_file() and not f.is_symlink() and f.stat().st_size==info['size'] and sha(f)==info['sha256'],p)
        dest='/system/bin/linker64' if p==LINKER else p
        result[dest]=f
    return result

R2=PRIVATE/'runtime-vk31-02'
SYS='91daf8bce21355b6235339605c832a13defe1c88c2308ce156d25dc3f7c2d499'
ZLIB=BASE/'zlib-noble-01/root/usr'
LIBZ=ZLIB/'lib/aarch64-linux-gnu/libz.a'
def dependencies():
    check(sha(ZLIB.parents[1]/'dev.deb')=='5ad30e35e9bb0a66a1af4d1bac3d9f2035658040affec533e058001259e2796f'
          and sha(LIBZ)=='a00233b6025386b68adea42faf59d0f077b320e80493826afc32caabb9c4d2ef',
          'zlib for AArch64')
    return ['-I',ZLIB/'include']
def configure(doc):
    def group(key):
        check(doc[key] and all(re.fullmatch(r'[A-Za-z0-9_+.@-]+\.so',s) for s in doc[key]),'link')
        return ':'.join(doc[key])
    return f'''dir.brvk = /system/bin
[brvk]
additional.namespaces = system,vndk
namespace.default.isolated = true
namespace.default.search.paths = /vendor/lib64:/vendor/lib64/hw
namespace.default.permitted.paths = /system/bin
namespace.default.links = system,vndk
namespace.default.link.system.shared_libs = {group("ll")}
namespace.default.link.vndk.shared_libs = {group("vndk")}
namespace.system.isolated = true
namespace.system.search.paths = /apex/com.android.runtime/lib64/bionic:/system/lib64
namespace.vndk.isolated = true
namespace.vndk.search.paths = /apex/com.android.vndk.v31/lib64:/vendor/lib64
namespace.vndk.links = system
namespace.vndk.link.system.shared_libs = {group("ll")}
'''
def files(work,vm=False):
    evidence()
    meta=read(B/'verification.json',BUILD)
    for n,h in meta['sources'].items():
        check(sha(HERE/n)==h,'Vulkan source: '+n)
    check(not meta['hardware_exercised'] and sha(B/'br_vk')==meta['probe'] and
          sha(B/'vm_link')==meta['vm_link'] and meta['linker']=='/system/bin/linker64','ELF')
    doc=read(R2/'manifest.json',SYS)
    check(doc['parent']==RUNTIME and doc['reader']==sha(HERE/'system_side.py') and
          len(doc['files'])==101 and doc['bytes']==34517928,'F.72 library graph')
    first=read(R/'manifest.json',RUNTIME)
    check(first['reader']==sha(HERE/'runtime.py'),'first reader')
    result={}
    for path,row in doc['files'].items():
        check(allowed(path),'unexpected path')
        f=(R if path in first['files'] else R2)/'files'/path[1:]
        check(not f.is_symlink() and f.stat().st_size==row['size'] and sha(f)==row['sha256'],path)
        result['/system/bin/linker64' if path==LINKER else path]=f
    cfg=work/'ld.config.txt'
    cfg.write_text(configure(doc))
    result['/linkerconfig/ld.config.txt']=cfg
    result['/system/bin/br_vk']=B/'br_vk'
    z=read(M/'verification.json',MESA)
    check(not z['physical'] and all(sha(HERE/n)==h for n,h in z['sources'].items()) and
          z['original']['zink_dri.so']==sha(M/'control.so') and
          set(z['files'])=={'rose-egl','libGLESv2_rose.so','libEGL_rose.so','libglapi.so','zink_dri.so'}
          and {'libm.so','libc.so','liblog.so','libdl.so'}<=set(doc['ll']),'Mesa 22.1.7 / GLES')
    for name,h in z['files'].items():
        dst=('/system/bin/' if name in ('rose-egl','zink_dri.so') else '/vendor/lib64/')+name
        check(dst not in result and not (M/name).is_symlink() and sha(M/name)==h,'EGL test asset')
        result[dst]=M/name
    if vm: result['/system/bin/vm_link']=B/'vm_link'
    return result

def layout(paths,work):
    import zlib
    archive=work/'vk-runtime'
    dirs=set()
    lines=['/* Derived from the reviewed, private Android runtime manifest. */',
           '#define VK_PROBE_SHA "'+sha(paths['/system/bin/br_vk'])+'"',
           '#define ZINK_PROGRAM_SHA "'+sha(paths['/system/bin/rose-egl'])+'"',
           '#define ZINK_DRIVER_SHA "'+sha(paths['/system/bin/zink_dri.so'])+'"',
           'static const struct br_asset br_files[] = {']
    with archive.open('xb') as fp:
        for dest,src in sorted(paths.items()):
            check(re.fullmatch(r'/system/bin/(br_vk|rose-egl|zink_dri\.so|vm_link|linker64)',dest) or
                  dest=='/linkerconfig/ld.config.txt' or allowed(dest),'runtime path')
            dirs.update(str(parent) for parent in P(dest).parents if str(parent)!='/')
            mode='0555' if dest.startswith('/system/bin/') and not dest.endswith('.so') else '0444'
            raw=src.read_bytes()
            data=zlib.compress(raw,5)
            check(0<len(data)<16*1024**2 and 0<len(raw)<16*1024**2,'budget per file')
            check(zlib.decompress(data)==raw and sha(src)==hashlib.sha256(raw).hexdigest(),'round trip')
            lines.append('    {"%s","%s",%d,%d,%s},'%(dest,sha(src),len(data),len(raw),mode))
            fp.write(data)
    check(archive.stat().st_size<28*1024**2 and sum(x.stat().st_size for x in paths.values())<49*1024**2,'budget')
    lines.extend(['};','static const char *const br_dirs[] = {'])
    lines.extend('    "'+s+'",' for s in sorted(dirs,key=lambda s:(s.count('/'),s)))
    lines+=['};','#define VK_ARCHIVE_SHA "'+sha(archive)+'"','#define VK_ARCHIVE_BYTES '+str(archive.stat().st_size)]
    return {'fixtures/vk-runtime':archive},'\n'.join(lines)+'\n'
