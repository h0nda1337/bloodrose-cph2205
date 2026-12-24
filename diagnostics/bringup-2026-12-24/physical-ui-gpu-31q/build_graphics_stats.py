#!/usr/bin/env python3
"""Build a local, read-only vendor overlay derived from the 31g inventory."""
from build_renderer import HERE,LAB,need,digest,pinned
from pathlib import Path as P
import os,sys,json,subprocess as sp,importlib.util as iu
from tempfile import TemporaryDirectory

OLD=HERE.parent/'physical-ui-sim-31g'
OUT=HERE/'graphics-02'
PRIVATE=LAB/'private'
G31='1c445335f25d20237f1699a6b2923f58911a1021b337ff77fe3e6d7d78cec2ff'
HWC='b0e712c29dbe832f860080ddd4d1d39f4da830ab44e8632fba10dfad3101014a'
RENDER='c0b6974c142706ced51d444f6864db69ff0458f72f6d86edc8f15aa22e85278f'
F72='91daf8bce21355b6235339605c832a13defe1c88c2308ce156d25dc3f7c2d499'
NAME='br31q-graphics.erofs.img'
RC='etc/init/hwc3.rc'
SYNC='etc/ueventd.rc'
SYNC_PIN='1cc6acee95767c2fcc510e14fc5cd8740f09f171fa9ae4cf49546141532f5499'
def prepare():
    source=pinned(OLD/'build_graphics.py','6c6527c98d5d58ac2c1e44ecaeed7aa133ea5322166492c362c50cef739319d6')
    spec=iu.spec_from_file_location('old_overlay',source)
    old=iu.module_from_spec(spec)
    spec.loader.exec_module(old)
    base=json.loads(pinned(OLD/'graphics-01/verification.json',G31).read_bytes())
    pin=json.loads(pinned(old.PARENT/'verification.json',old.BEFORE).read_bytes())
    inv=old.prepare(pin['inventory'])
    image=pinned(OLD/'graphics-01'/base['image'],base['image_sha256'])
    primary=old.recipe.COMPOSER
    need(base['verified'] and base['idc_sha256']==old.IDC and
        inv[primary]['sha256']==base['composer_sha256'] and pin['offline_required'] and
        not pin['accounts_allowed'],'control')
    return old,base,inv,image,primary
def runtime():
    manifest=json.loads(pinned(PRIVATE/'runtime-vk31-02/manifest.json',F72).read_bytes())
    out={}
    for name,meta in manifest['files'].items():
        if not name.startswith('/vendor/lib64/'): continue
        need('..' not in P(name).parts and name.endswith('.so'),'vendor ELF')
        rel=name.removeprefix('/vendor/')
        src=next(p for q in ('02','01') if (p:=PRIVATE/('runtime-vk31-'+q)/'files'/name[1:]).is_file())
        need(src.stat().st_size==meta['size'],'F.72 size')
        out[rel]=pinned(src,meta['sha256'])
    need(len(out)==22 and 'lib64/hw/vulkan.mt6779.so' in out,'F.72 runtime')
    return out
def artifacts(folder,pin):
    w=HERE/folder
    items=json.loads(pinned(w/'build.json',pin).read_bytes())
    for k,v in items['inputs' if 'inputs' in items else 'source'].items(): pinned(HERE/k,v)
    return {k:pinned(w/k,v) for k,v in items['files'].items()}
def derive(tree,invent,root,primary):
    private=runtime()
    renderer={'lib64/'+k:v for k,v in artifacts('renderer-01',RENDER).items()}
    add=private|renderer
    need(len(add)==27 and SYNC not in invent and not (add.keys()&invent.keys()),'library name collision')
    node=pinned(HERE/'ueventd.rc',SYNC_PIN)
    need(node.read_bytes()==b'/dev/pvr_sync 0660 root graphics\n','only the per-device graphics owner')
    add[SYNC]=node
    text=(tree/RC).read_text()
    anchor='    group graphics drmrpc\n'
    need(text.count(anchor)==1 and '    user system\n' in text and 'setenv' not in text,'HWC service')
    params=''.join('    setenv '+s+'\n' for s in ('LIBGL_DRIVERS_PATH /vendor/lib64',
             'MESA_LOADER_DRIVER_OVERRIDE zink','GALLIUM_THREAD 0'))
    modified=root/'hwc3.rc'
    modified.write_text(text.replace(anchor,anchor+params))
    replacement={RC:modified,primary:artifacts('composer-02',HWC)[P(primary).name]}
    new=invent.copy()
    for name,path in (add|replacement).items():
        template=(name if name in replacement else 'lib64/hw/vulkan.pastel.so'
                  if name.startswith('lib64/hw/') else 'lib64/android.hardware.audio.common-util.so')
        if name==SYNC: template='etc/fstab.bloodrose_virt'
        m=invent[template]
        if name==SYNC:
            need(m['mode']=='0444' and m['selinux']=='u:object_r:vendor_configs_file:s0'
                 and m['uid']==m['gid']==0,'trusted config metadata')
        need(m['nlink']==1 and m['type']=='regular' and not m['capability_present'],'template')
        new[name]=m|dict(size=path.stat().st_size,sha256=digest(path))
        if name in add:
            parent=P(name).parent.as_posix()
            new[parent]=new[parent]|dict(size=new[parent]['size']+12+len(P(name).name))
    return new,add|replacement
def main():
    old,control,inv,src,primary=prepare()
    recipe=old.recipe
    recipe.check_namespace()
    with TemporaryDirectory(dir=HERE) as tmp:
        temp=P(tmp)
        stage=temp/'built';stage.mkdir()
        image=(OUT if OUT.exists() else stage)/NAME
        with recipe.mounted(src,control['image_sha256']) as tree:
            before=recipe.vm.inventory(tree)
            need(before['entries']==inv,'original inventory')
            wanted,inputs=derive(tree,inv,temp,primary)
            if not OUT.exists():
                tar=temp/'vendor.tar'
                with tar.open('xb') as fh:
                    recipe.vm.write_tar(fh,wanted,lambda n:inputs.get(n,tree/n))
                sp.run(['mkfs.erofs','--tar=f','-b4096','-zlz4hc,9','-C4096','--preserve-mtime',
                    '-U2d74b59b-7ccb-4cd9-a508-64be433c8665','-E^xattr-name-filter',image,tar],
                    check=True,stdout=sp.DEVNULL,env=dict(os.environ,SOURCE_DATE_EPOCH='1702768060'))
        sig=digest(image)
        with recipe.mounted(image,sig) as tree:
            after=recipe.vm.inventory(tree)
            actual=after['entries']
            need(actual.keys()==wanted.keys(),'filenames')
            for k,v in wanted.items():
                need(actual[k]==v,('changed metadata or file',k,{n:(v[n],actual[k].get(n)) for n in v if actual[k].get(n)!=v[n]}))
            compare=recipe.vm.compare(before|dict(entries=wanted),after)
            need(compare['verified'] and compare['hardlink_groups_preserved'],'metadata')
        delta=sorted(k for k in inv if inv[k]!=wanted[k])
        need(delta==sorted([primary,RC,'lib64','lib64/hw','etc']),'unrelated edits')
        ref=HERE.parent/'physical-ui-gpu-31p/graphics-02/verification.json'
        paired=json.loads(pinned(ref,'3e0a36c091709f592f7d3f6b47e441d46fe58500cf341e4c0a49eecf62c48627').read_bytes())['inventory']
        need(wanted.keys()==paired.keys() and {n for n in paired if paired[n]!=wanted[n]}
             =={'lib64/libbr_gles.so',primary},'only compositor service and renderer in P versus Q')
        receipt=dict(image=NAME,image_sha256=sig,size=image.stat().st_size,control_sha256=G31,
            control_image_sha256=control['image_sha256'],parent=old.BEFORE,idc_sha256=old.IDC,
            primary=primary,composer_sha256=wanted[primary]['sha256'],renderer=RENDER,hwc=HWC,
            f72=F72,rro_sha256=control['rro_sha256'],changed=delta,additions=sorted(wanted.keys()-inv.keys()),
            sync_config=SYNC_PIN,local_only=True,physical_execution=False,verified=True,inventory=wanted)
        if OUT.exists():
            need(json.loads((OUT/'verification.json').read_bytes())==receipt,'receipt')
        else:
            (stage/'verification.json').write_text(json.dumps(receipt,indent=2)+'\n')
            stage.rename(OUT)
        print('vendor',sig,receipt['size'],len(wanted),'receipt',digest(OUT/'verification.json'))
if __name__=='__main__':
    main()
