"""Prepare an exact, single-file composer change to a local preview overlay."""
import json, sys, os, subprocess
from pathlib import Path
from tempfile import TemporaryDirectory
from check_fill import ROOT,HERE,sha,pin,need
BASE=ROOT/'ui-palette-overlay-01'
pin(BASE/'build.py','b0701d76bb8b117cfcfc1310109582b5df89fc20952f5c7ca9e9287664fdab30')
sys.path.insert(0,str(BASE))
import build as recipe
need(Path(recipe.__file__)==BASE/'build.py','Unexpected build helper')
from build import vm,COMPOSER,elf,mounted,encoded,ui
PKG='overlay/BloodRoseGoogle.apk'
PROFILE={
  'vm':('ui-setup-contrast-02/vm','e8cc54460b1d450da16d3230e8c1d9a331ff4ae904427408ccb9a353d7887877',
        'ea5034914acc55e0c7fc85b296ade223e3bec8366fadbeb9157076da48a73164',
        '47a3b9f8-ec2f-425e-b30e-0549492cd1b5')}
def create(profile,verify):
    recipe.check_namespace()
    source,pinbase,buildpin,uuid=PROFILE[profile]
    original=ROOT/source/'overlay'
    prev=json.loads(pin(original/vm.REPORT,pinbase))
    physical=profile=='physical'
    need(prev['profile']==profile and prev['vm_only']==(not physical) and prev['verified'] and
         prev['fsck_verified'] and prev['tmpfs_required'] and prev['disposable_data_required'] and
         prev['offline_required'] and not prev['accounts_allowed'] and not prev['real_credentials_allowed'] and
         not prev['physical_execution'] and len(prev['inventory'])==111 and
         prev['rro']['files']['BloodRoseGoogle.apk']==prev['inventory'][PKG]['sha256'],'Parent scope')
    meta=json.loads(pin(HERE/(profile+'-binary/build.json'),buildpin))
    binary=HERE/(profile+'-binary')/meta['binary']
    need(meta['parent_sha256']==prev['composer_sha256'] and meta['tests_sha256']==sha(HERE/'tested.json') and
         meta['changed_units']==['GuestFrameComposer.o'] and not meta['physical'],'Unexpected composer')
    target,deps=elf(binary,meta['trial_binary_sha256'])
    src=original/prev['image']
    final=HERE/profile
    need(not final.is_symlink() and final.resolve()==final and final.exists()==verify,'New profile or --verify required')
    newname=final/'overlay'/vm.IMAGE
    with TemporaryDirectory(dir=HERE) as name:
        tmp=Path(name)
        stage=final if verify else tmp/'built'
        if not verify: (stage/'overlay').mkdir(parents=True)
        image=stage/'overlay'/vm.IMAGE
        tar=tmp/'build.tar'
        proof=vm.record(vm.AUDIT,vm.AUDIT_PIN)
        with mounted(src,prev['image_sha256']) as view:
            old=vm.inventory(view)
            vm.check_tree(old,111)
            vm.endpoints(view,proof,True)
            need(old['entries']==prev['inventory'] and elf(view/COMPOSER,prev['composer_sha256'])[1]==deps,
                 'Control metadata')
            wanted=old['entries']|{COMPOSER:old['entries'][COMPOSER]|target}
            if not verify:
                with tar.open('xb') as fd:
                    vm.write_tar(fd,wanted,lambda n:binary if n==COMPOSER else view/n)
        if not verify:
            subprocess.run(['mkfs.erofs','--tar=f','-b4096','-zlz4hc,9','-C4096','--preserve-mtime','-U'+uuid,
                    '-E^xattr-name-filter',image,tar],check=True,stdout=subprocess.DEVNULL,
                    env=dict(os.environ,SOURCE_DATE_EPOCH='1702768060'))
        digest=sha(image)
        with mounted(image,digest) as tree:
            new=vm.inventory(tree)
            vm.check_tree(new,111)
            vm.endpoints(tree,proof,True)
            change=vm.compare(old,new)
            exact=vm.compare(old|{'entries':wanted},new)
            need(elf(tree/COMPOSER,meta['trial_binary_sha256'])==(target,deps) and
                 new['entries']==wanted and exact['verified'] and change['hardlink_groups_preserved'] and
                 not change['added'] and not change['removed'] and
                 [x['path'] for x in change['mismatches']]==[COMPOSER] and
                 set(change['mismatches'][0]['fields']) in ({'sha256'},{'sha256','size'}),'Unexpected change')
        pins,manifest=recipe.bundle(prev,image,digest,newname)
        metadata=dict(prev,comparison=exact,comparison_to_parent=change,inventory=wanted,composer_sha256=target['sha256'],
            installed_composer=wanted[COMPOSER],composer_dependencies=deps,composer_trial_receipt_sha256=buildpin,
            control_bundle_sha256=prev['bundle_sha256'],base_image_sha256=prev['image_sha256'],
            parent_image_sha256=prev['image_sha256'],base_receipt_sha256=pinbase,parent_receipt_sha256=pinbase,
            replacements=prev['replacements']|{COMPOSER:dict(old_sha256=prev['composer_sha256'],
            new_sha256=target['sha256'],label=wanted[COMPOSER]['selinux'])},
            image_sha256=digest,image_bytes=image.stat().st_size,builder_sha256=sha(Path(__file__).resolve()),
            manifest_sha256=recipe.sha256(manifest).hexdigest(),**pins)
        for dest,raw in ((stage/'manifest.json',manifest),(stage/'overlay'/vm.REPORT,encoded(metadata))):
            if verify:
                need(dest.read_bytes()==raw,'Changed receipt')
            else:
                with dest.open('xb') as f: f.write(raw)
        if not verify: stage.rename(final)
    roles=ui.load_manifest(final/'manifest.json',metadata['manifest_sha256'])
    need(ui.bundle_digest(roles)==metadata['bundle_sha256'],'Published profile mismatch')
    print(profile,'receipt',sha(final/'overlay'/vm.REPORT),'manifest',sha(final/'manifest.json'),'image',digest)

if __name__=='__main__':
    need(sys.argv[1:] in (['vm'],['vm','--verify']),'VM or verification mode only')
    create(sys.argv[1],len(sys.argv)>2)
