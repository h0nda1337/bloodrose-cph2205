"""Generate an isolated, silent SDK34 HIDL overlay for a diskless VM based on #38."""
from argparse import ArgumentParser
from audio_inputs import *

sys.path[:0]=[str(ROOT/'tools'),str(ROOT/'recovery-volume-bundle-01')]
from inventory_erofs import inventory,compare
from rebuild_erofs_vndk31_tar import write_tar
from volumes import Volume,bundle_digest,validate_stream

CLOSURE='697406604baaea8f441cc4b8b220b8142ed4ad682502b17413607ca9870e2c9d'
PREPARED=ROOT/'recovery-volume-bundle-01/handoff/ram14/framework-advance-01/candidate-38-ram-netd/prepared.json'
PREPARED_PIN='fc9c4ac957acfa3fbff399b21289f9bcbdda8be9d284d0d73e88c8c6e05a8686'
BASE_PIN='37a0979b4ba64a05242eb5034ab6bacfa3cd1da8b811b43c4bb2052ed260b7d5'
ELF='bin/hw/android.hardware.graphics.composer3-service.ranchu'
FSTAB='etc/fstab.bloodrose_virt'
SFX='lib64/soundfx'
UUID='147b0dec-365f-51c7-9911-e9cc08e59efa'
NAME=BASE.name
REPORT='verification.json'


def record(path,pin):
    return json.loads(checked(path,pin).read_bytes())


def baseline():
    prior=record(BASE.parent/REPORT,BASE_PIN)
    vm=record(PREPARED,PREPARED_PIN)
    proof=record(HERE/'closure-01.json',CLOSURE)
    for name,pin in proof['source_sha256'].items():
        checked(HERE/name,pin)
    require(vm['graphics_overlay']['receipt_sha256']==BASE_PIN and vm['volumes']==prior['volumes'] and
            vm['bundle_sha256']==prior['bundle_sha256'] and vm['graphics_overlay']['sha256']==PINS[BASE]
            and prior['image_sha256']==PINS[BASE] and vm['health_hal'] and vm['full_product']
            and proof['dynamic']['sdk_elf_count']==27 and not proof['dynamic']['strong_unresolved']
            and all(proof['libsepol']['allowed'].values()) and proof['config_bindings']==XML
            and proof['sdk_sha256']==PINS[SDK] and proof['system_sha256']==PINS[SYSTEM],
            'Unverified baseline or HAL')
    return prior,vm,proof


def delta(sdk,proof,base):
    source,changed,needed=gather(sdk)
    require(source==proof['sources'] and sorted(changed)==sorted([POLICY_XML,EFFECT_VINTF]) and
            {k:sha256(v).hexdigest() for k,v in changed.items()}==proof['generated_xml_sha256'],
            'Audio subset changed')
    require(base['complete'] and len(base['entries'])==53 and not base['hardlink_groups'] and
            not set(source).intersection(base['entries']) and SFX not in base['entries'],
            'Unexpected baseline')
    files={}
    added={}
    for name,path in source.items():
        p=sdk/path
        info=inventory(p)
        item=info['entries']['.']
        label='hal_audio_default_exec' if name==SERVICE else 'vendor_configs_file' if name.startswith('etc/') else 'vendor_file'
        require(info['complete'] and item['type']=='regular' and item['nlink']==1 and not item['uid']
            and item['gid']==(2000 if name==SERVICE else 0) and item['mode']==('0755' if name==SERVICE else '0644')
            and item['selinux']=='u:object_r:'+label+':s0' and list(item['xattrs'])==['security.selinux']
            and not item['capability_present'],'Unexpected SDK metadata '+name)
        if name in needed:
            require(item['sha256']==proof['dynamic']['providers']['/vendor/'+name]['sha256'],'ELF differs '+name)
        if name in changed:
            item=item | dict(size=len(changed[name]),sha256=sha256(changed[name]).hexdigest())
        # Use the same fixed EROFS epoch as the graphics tree.
        added[name]=item | dict(mtime_ns=1230768000000000000)
        files[name]=changed.get(name,p)
    directory=inventory(sdk/SFX)['entries']['.']
    require(directory['type']=='directory' and directory['nlink']==2 and directory['mode']=='0755' and
            directory['selinux']=='u:object_r:vendor_file:s0', 'Unknown soundfx dir')
    added[SFX]=directory | dict(mtime_ns=1230768000000000000)
    require(len(added)==36 and all(name in added for name in XML+[RC,VINTF,EFFECT_VINTF]),
            'Unexpected audio payload')
    return files,added


def expected_tree(old,added):
    lib=old['entries']['lib64']
    return old | dict(entries=old['entries'] | added | {'lib64':lib | dict(nlink=lib['nlink']+1)})


def verify_tree(old,new,added):
    exact=compare(expected_tree(old,added),new)
    require(exact['verified'] and new['complete'] and not new['errors'] and not new['hardlink_groups']
            and len(new['entries'])==new['summary']['selinux_labeled_entries']==89, 'Incorrect output inventory')
    diff=compare(old,new)
    require(diff['added']==sorted(added) and not diff['removed'] and len(diff['mismatches'])==1 and
            diff['mismatches'][0]['path']=='lib64' and list(diff['mismatches'][0]['fields'])==['nlink'],
            'Changed unrelated file')
    sizes={n:[v['size'],new['entries'][n]['size']] for n,v in old['entries'].items()
           if v['type']=='directory' and v['size']!=new['entries'][n]['size']}
    require(set(sizes)<={'bin/hw','lib64','lib64/hw','etc','etc/init','etc/vintf/manifest'},'Wrong directory size')
    return exact,dict(verified=True,added=diff['added'],removed=[],changed_directory_links=diff['mismatches'],
        changed_encoded_sizes=sizes,unchanged_original_files=True)


def bundle(vm,image,size,digest):
    witnesses=['system/build.prop','etc/build.prop','etc/build.prop','etc/vintf/manifest.xml','surfaceflinger']
    inputs=tuple(Volume(k,Path('.'),vm['volumes'][k]['bytes'],vm['volumes'][k]['sha256'],w)
                 for k,w in zip(['system','system-ext','product','graphics','private-graphics'],witnesses,strict=True))
    require(bundle_digest(inputs)==vm['bundle_sha256'],'Unexpected control bundle')
    graphic=Volume('graphics',image,size,digest,witnesses[3])
    with image.open('rb') as fp:
        validate_stream(graphic,fp)
    result=inputs[:3]+(graphic,inputs[4])
    return dict(bundle_sha256=bundle_digest(result),bundle_bytes=sum(v.size for v in result),
                volumes={v.name:dict(bytes=v.size,sha256=v.sha) for v in result},
                identical_volumes=[v.name for v in inputs if v.name!='graphics'])


def run(output,verify=False):
    guard()
    require(output.parent==HERE and output.resolve()==output and not output.is_symlink()
            and (output.is_dir() if verify else not output.exists()),'Expected a new local folder or --verify')
    if verify:
        require({p.name for p in output.iterdir()}=={REPORT,NAME} and
                all(p.is_file() and not p.is_symlink() for p in output.iterdir()),'Unexpected output layout')
    prior,vm,proof=baseline()
    with TemporaryDirectory(dir=HERE) as tmp:
        root=Path(tmp)
        stage=output if verify else root/'result'
        if not verify:
            stage.mkdir()
        archive=root/'vendor.tar'
        image=stage/NAME
        with mount(BASE) as base,mount(SDK) as sdk:
            old=inventory(base)
            files,added=delta(sdk,proof,old)
            require(old['entries'][ELF]['sha256']==vm['graphics_overlay']['composer_sha256']
                    and old['entries'][FSTAB]==prior['storage_config']['metadata'] and
                    all(old['entries'][n]==v for n,v in prior['health_hal']['entries'].items()),
                    'Changed compositor, Health or fstab')
            if not verify:
                with archive.open('xb') as fp:
                    write_tar(fp,expected_tree(old,added)['entries'],lambda n:files.get(n,base/n))
        if not verify:
            subprocess.run(['mkfs.erofs','--tar=f','--preserve-mtime','-b4096','-zlz4hc,9','-C4096',
                            '-T1230768000','-U'+UUID,'-E^xattr-name-filter',image,archive],
                           check=True,stdout=subprocess.DEVNULL,env=dict(os.environ,TMPDIR=tmp))
        subprocess.run(['fsck.erofs','--extract',image],check=True,stdout=subprocess.DEVNULL)
        digest=filehash(image)
        size=image.stat().st_size
        with mount(image,digest) as built:
            fresh=inventory(built)
            exact,diff=verify_tree(old,fresh,added)
            for path in XML+[VINTF,EFFECT_VINTF]:
                ET.parse(built/path)
        result={k:prior[k] for k in ('replacements','stock_composer_control','health_hal','framework_overlay',
                                      'product_overlay','health_image_sha256','health_receipt_sha256')}
        result['storage_config']={k:v for k,v in prior['storage_config'].items()
                                  if k in ('path','metadata','sha256','selinux','source','source_sha256')}
        result.update(scope='VM only. Silent SDK34 HIDL 7.1 factory and software stub on the intact VM 38 tree.',
            vm_only=True,vm_started=False,physical_execution=False,verified=True,fsck_verified=True,
            image=NAME,image_sha256=digest,image_bytes=size,composer_sha256=vm['graphics_overlay']['composer_sha256'],
            base_image_sha256=PINS[BASE],base_receipt_sha256=BASE_PIN,control_prepared_sha256=PREPARED_PIN,
            control_bundle_sha256=vm['bundle_sha256'],builder_sha256=filehash(HERE/'build_audio.py'),
            closure_sha256=CLOSURE,sdk_sha256=PINS[SDK],comparison=exact,comparison_to_vm38=diff,
            entries_checked=len(fresh['entries']),audio_hal=dict(service='vendor.audio-hal',version='7.1',
                type='hidl',stub=PRIMARY,device_factory=DEVICES,effect_factory=EFFECT,config_files=XML,
                rc=RC,manifest_files=[VINTF,EFFECT_VINTF],entries={n:fresh['entries'][n] for n in sorted(added)}),
            **bundle(vm,image,size,digest))
        raw=(json.dumps(result,indent=2)+'\n').encode()
        if verify:
            require((stage/REPORT).read_bytes()==raw,'Receipt differs')
        else:
            with (stage/REPORT).open('xb') as stream:
                stream.write(raw)
            stage.rename(output)
        print(json.dumps({k:result[k] for k in ('image_sha256','image_bytes','bundle_sha256','bundle_bytes',
            'entries_checked','composer_sha256')} | {'receipt_sha256':sha256(raw).hexdigest()}))


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    p.add_argument('--output',type=Path,default=HERE/'overlay')
    p.add_argument('--verify',action='store_true')
    args=p.parse_args()
    run(args.output.absolute(),args.verify)
