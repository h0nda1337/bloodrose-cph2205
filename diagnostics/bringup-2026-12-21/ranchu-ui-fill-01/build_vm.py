"""Relink the pinned emulator composer, with one changed translation unit. No volume writes."""
from check_fill import HERE,ROOT,BASE,SOURCE,GUEST,sha,pin,derive,need,check
import json, os, re, sys, shutil
import subprocess as sp
from pathlib import Path
from tempfile import TemporaryDirectory
from hashlib import sha256
YUV=Path('/opt/bloodrose/build/ranchu-composer-17088453-01/support-02/libyuv_static.a')
YUV_SHA='eede43fe8d0872282f859d5322b310d40703da4878ec8c8235aab9775060c115'
ORIG='e0ffc24f39b5c8c840432bbc1fb65b2f0ee18794e51bcc86fd6616a71b96e9a6'
RECIPE='55186a67a05341287b8f26408fc8b009cb61da4b63f2e5bec459af1d167a42fd'
OUT=HERE/'vm-binary'
def readelf(p,args):
    return sp.check_output(['llvm-readelf-19',*args,p],text=True)
def abi(p):
    imports=sorted(set(l.split()[-1] for l in readelf(p,['--dyn-syms','--wide']).splitlines() if ' UND ' in l and len(l.split())>7))
    needed=sorted(re.findall(r'Shared library: \[([^\]]+)\]',readelf(p,['-d'])))
    headers=readelf(p,['-hlW'])
    need(len(needed)>3 and len(imports)>40 and 'AArch64' in headers and '/system/bin/linker64' in headers and
         not any('RWE' in line for line in headers.splitlines() if ' LOAD ' in line),'Invalid ELF')
    return needed,imports
def inputs():
    recipe=json.loads(pin(BASE/'link-01/build.json',RECIPE))
    old=Path(recipe['candidate']['path'])
    pin(old,ORIG)
    pin(YUV,YUV_SHA)
    need(recipe['returncode']==0 and len(recipe['recompiled'])==28 and str(YUV) in recipe['command']
         and '-Wl,--no-undefined' in recipe['command'] and str(old)==recipe['command'][recipe['command'].index('-o')+1],
         'Unexpected link recipe')
    for unit in recipe['recompiled']:
        args=unit['command']
        obj=Path(args[args.index('-o')+1])
        need(obj.name==unit['object'] and recipe['command'].count(str(obj))==1,'Object name or order')
        pin(obj,unit['sha256'])
    return recipe,old
def inspect(folder):
    meta=json.loads((folder/'build.json').read_bytes())
    proof=json.loads((HERE/'tested.json').read_bytes())
    recipe,control=inputs()
    binary=folder/control.name
    need(check()==proof and sha(HERE/'tested.json')==meta['tests_sha256'] and abi(binary)==abi(control),'Wrong tests or ABI')
    need(meta['trial_binary_sha256']==sha(binary) and meta['parent_sha256']==ORIG and meta['recipe']==RECIPE and
         meta['guest_sha256']==sha(folder/GUEST.name)==proof['candidate_source_sha256'] and
         (folder/GUEST.name).read_text()==derive()[1] and sha(folder/'Fill.h')==sha(HERE/'Fill.h') and
         meta['physical'] is False and meta['vm_only'] and meta['changed_units']==['GuestFrameComposer.o'],'File identity')
    print('VM composer',sha(binary),'proof',sha(folder/'build.json'),flush=True)
def build():
    need(not OUT.exists(),'Fresh output only')
    proof=json.loads((HERE/'tested.json').read_bytes())
    need(check()==proof,'Native tests required')
    recipe,control=inputs()
    unit,=[u for u in recipe['recompiled'] if u['object']=='GuestFrameComposer.o']
    with TemporaryDirectory(prefix='br-uifill-') as name:
        work=Path(name)
        src=work/'hwc3'
        shutil.copytree(SOURCE,src)
        need(sha(src/GUEST.name)==sha(GUEST),'Source mismatch')
        (src/GUEST.name).write_text(derive()[1])
        shutil.copyfile(HERE/'Fill.h',src/'Fill.h')
        compile=[s.replace(str(SOURCE),str(src)) for s in unit['command']]
        pos=compile.index('-o')+1
        target=work/unit['object']
        previous=compile[pos]
        compile[pos]=str(target)
        compile.insert(1,'-fdebug-prefix-map='+name+'=/bloodrose/ui-fill')
        sp.run(compile,cwd=work,check=True)
        link=list(recipe['command'])
        link[link.index(previous)]=str(target)
        binary=work/control.name
        link[link.index('-o')+1]=str(binary)
        sp.run(link,cwd=work,check=True)
        before=abi(control)
        after=abi(binary)
        need(after==before,('Changed ABI',set(after[1])^set(before[1])))
        need(sha(binary)!=ORIG and 'ARGBRect' in readelf(binary,['-sW']),'Missing ARGBRect')
        with TemporaryDirectory(dir=HERE) as stage:
            d=Path(stage)/'checks'
            d.mkdir()
            for f in (binary,src/GUEST.name,src/'Fill.h'):
                shutil.copyfile(f,d/f.name)
            meta=dict(vm_only=True,physical=False,trial_binary_sha256=sha(binary),binary=binary.name,
                  parent_sha256=ORIG,recipe=RECIPE,tests_sha256=sha(HERE/'tested.json'),
                  guest_sha256=sha(src/GUEST.name),header_sha256=sha(src/'Fill.h'),
                  source_sha256=sha(GUEST),changed_units=['GuestFrameComposer.o'],
                  libyuv_sha256=YUV_SHA,unchanged_imports=len(after[1]),needed=after[0])
            (d/'build.json').write_text(json.dumps(meta,indent=2)+'\n')
            inspect(d)
            d.rename(OUT)
if __name__=='__main__':
    need(sys.argv[1:] in ([],['--verify']),'Expected --verify or no arguments')
    if len(sys.argv)>1: inspect(OUT)
    else: build()
