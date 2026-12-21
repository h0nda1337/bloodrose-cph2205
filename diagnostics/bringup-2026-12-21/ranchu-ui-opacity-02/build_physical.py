"""Build the same tested pixel change with the existing physical presentation path, offline only."""
from pathlib import Path
from tempfile import TemporaryDirectory
from concurrent.futures import ThreadPoolExecutor
import subprocess as sp
import sys,json,shutil
from check_fill import sha,pin,need,HERE,ROOT,GUEST,SOURCE,BASE,check,derive
import build_vm as vm
E=ROOT/'ranchu-cover-vector-01'
pin(E/'build_e.py','e1ef229de88bc99f3946c6ec680b8c58040beedbf3ca0015a830ed4b0d366bc1')
pin(ROOT/'ranchu-retired-scanout-fixed-01/build_d.py','39ec29f2b5baba4e5eb69c9632bee7298da85ca1307a937bc8666393db32f6ec')
sys.path.insert(0,str(E))
import build_e as prev
need(prev.BASE==BASE and prev.SOURCE==SOURCE and prev.HERE==E,'Wrong guest')
OUT=HERE/'physical-binary'
PARENT='80dc399e427aca67c313b73d142a809938af345f0527e7a4c6653b192ab7c8cd'
COMPARE='3e59fc613a1d42b9e7f40a9a7bed9b25369ac778bc15ee7f5c9cf850cad539d9'
VM_CHECK='d504682c6b96539bb878ba762c2b9ebed3b72106b7e27bd8f1c6caa5b83ac620'
def lineage():
    controls={}
    for folder,digest in [(prev.C,'41be165c425b23f83d9e108ca29ad250f27e9c57d4373ff706fc59cc3294fbec'),
                          (prev.D,'0e4a8209ad9cebdc8e9befdf2ff012b8f3768629014a7af590d9fd9c7fa7a748'),
                          (E,'d3720bbae17fcffd9d11af46e817f3b93d96e60abfcb9454178d2639c71298a3')]:
        report=json.loads(pin(folder/'artifacts-01/build.json',digest))
        controls.update(report['source_sha256'])
    binary=E/'artifacts-01'/report['binary']
    pin(binary,PARENT)
    comp=json.loads(pin(E/'comparison.json',COMPARE))
    need(comp['all_pixels_oracle'] and comp['all_x_padding_source_bytes_checked'] and comp['frames']==102 and
         comp['source_sha256']['DirectMovieCover.h']==sha(E/'DirectMovieCover.h')==controls['DirectMovieCover.h']
         and report['candidate_sha256']==PARENT,'Movie reference')
    tests=json.loads(pin(vm.OUT/'build.json',VM_CHECK))
    verified=json.loads(pin(HERE/'tested.json',tests['tests_sha256']))
    need(check()==verified and verified['opacity_cases']==768 and verified['dimmed_red']==59 and tests['guest_sha256']==verified['candidate_source_sha256'] and
         sha(vm.OUT/GUEST.name)==tests['guest_sha256'],'VM recipe')
    return controls,binary,tests

def inspect(folder):
    pins,control,tests=lineage()
    data=json.loads((folder/'build.json').read_bytes())
    candidate=folder/control.name
    need(vm.abi(candidate)==vm.abi(control) and sha(candidate)==data['trial_binary_sha256']
         and data['parent_sha256']==PARENT and data['binary']==candidate.name
         and data['guest_sha256']==sha(folder/GUEST.name)==tests['guest_sha256']
         and sha(folder/'Fill.h')==data['header_sha256']==tests['header_sha256'] and
         data['retained_sources']==pins and data['tests_sha256']==tests['tests_sha256'] and
         data['changed_units']==['GuestFrameComposer.o'] and not data['physical'],'Unexpected candidate')
    print('ELF',sha(candidate),'receipt',sha(folder/'build.json'),'tests',data['host_test'],flush=True)
def build():
    need(not OUT.exists(),'Fresh output required')
    recipe,_=vm.inputs()
    pins,control,tests=lineage()
    with TemporaryDirectory(prefix='br-fill-cover-') as temp:
        root=Path(temp)
        src=root/'hwc3'
        prev.render_c(src)
        prev.correction(src)
        prev.enable_vector(src)
        need(sha(src/GUEST.name)==sha(GUEST) and all(sha(src/k)==s for k,s in pins.items()),'Pixel or retirement drift')
        for key in ('Fill.h',GUEST.name):
            shutil.copyfile(vm.OUT/key,src/key)
        host=prev.test(src,root,True)
        def compile_unit(item):
            cmd=[k.replace(str(SOURCE),str(src)) for k in item['command']]
            before=cmd[cmd.index('-o')+1]
            need(sha(Path(before))==item['sha256'],'Original object')
            obj=root/item['object']
            cmd[cmd.index('-o')+1]=str(obj)
            cmd.insert(1,'-fdebug-prefix-map='+temp+'=/bloodrose/ui-fill')
            sp.run(cmd,cwd=root,check=True)
            return before,str(obj)
        with ThreadPoolExecutor(max_workers=2) as pool:
            objects=list(pool.map(compile_unit,recipe['recompiled']))
        link=list(recipe['command'])
        for old,new in objects:
            link[link.index(old)]=new
        binary=root/control.name
        link[link.index('-o')+1]=str(binary)
        sp.run(link,cwd=root,check=True)
        before=vm.abi(control)
        need(sha(binary)!=PARENT and vm.abi(binary)==before and 'ARGBRect' in vm.readelf(binary,['-sW']),'Link check')
        with TemporaryDirectory(dir=HERE) as stage:
            d=Path(stage)/'result'
            d.mkdir()
            for p in (src/GUEST.name,src/'Fill.h',binary):
                shutil.copyfile(p,d/p.name)
            data=dict(physical=False,vm_only=False,trial_binary_sha256=sha(binary),binary=binary.name,
                parent_sha256=PARENT,recipe=vm.RECIPE,tests_sha256=tests['tests_sha256'],
                guest_sha256=sha(src/GUEST.name),header_sha256=sha(src/'Fill.h'),libyuv_sha256=vm.YUV_SHA,
                translation_units=len(objects),changed_units=['GuestFrameComposer.o'],retained_sources=pins,
                movie_checks_sha256=COMPARE,host_test=host,unchanged_imports=len(before[1]),needed=before[0])
            (d/'build.json').write_text(json.dumps(data,indent=2)+'\n')
            inspect(d)
            d.rename(OUT)
if __name__=='__main__':
    need(sys.argv[1:] in ([],['--verify']),'Expected --verify or no arguments')
    if len(sys.argv)>1: inspect(OUT)
    else: build()
