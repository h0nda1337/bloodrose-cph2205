"""Prepare a private #38-based graphics image with exactly the #22 movie-player compositor."""
from argparse import ArgumentParser
from dataclasses import replace
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

sys.dont_write_bytecode=True
from audit import HERE, ROOT, E, VM, GRAPHICS, NAME, ELF, TABLE, file_hash, require, pinned, checked, inventory, compare, mount_ro

AUDIT='da7367f6443d08eec10539841cbe493e7bb102703e955926c8b87d950f6ea59f'
CONTROL='06fe8319dcc8a1dee2fc2dd520818d41503dc9a1b45b1d6bef25b9e89dd75b03'
PHYSICAL='5c24648af71b1e3cf490dc114499c0a88adcde93ab7d586e970f1d0ffda1472a'
COMPOSER='80dc399e427aca67c313b73d142a809938af345f0527e7a4c6653b192ab7c8cd'
ORIGINAL='e0ffc24f39b5c8c840432bbc1fb65b2f0ee18794e51bcc86fd6616a71b96e9a6'
FSTAB='434df688db3af8e0cde20e2f015d5fc3c918f48903b79c03101d80f061643fd3'
REPORT='verification.json'
UUID='ef28176d-13fc-58e3-86db-698084b606f4'
HELPERS={
    'tools/rebuild_erofs_vndk31_tar.py':'9e380123f6a5e79971461bb53ae6f8d41a1acd776fd63acf50db7d06c10e7c4d',
    'tools/inventory_erofs.py':'0d681a1857cb30ef69e8fc0169a04d1d3485939261deb06e1df289c3b6d61665',
    'recovery-volume-bundle-01/volumes.py':'119d502ed33b49655ba43b9f42e3ed4095b30d90470166f7c2bde35220081f8d',
}
for name,digest in HELPERS.items():
    pinned(ROOT/name,digest)
sys.path.insert(0,str(ROOT/'recovery-volume-bundle-01'))
from volumes import Volume,bundle_digest,validate_stream
from rebuild_erofs_vndk31_tar import write_tar


def inputs():
    audit=checked(HERE/'audit-01.json',AUDIT)
    pinned(HERE/'audit.py',audit['script_sha256'])
    for name,digest in audit['hashes'].items():
        pinned(ROOT/name,digest)
    control=json.loads((VM/'prepared.json').read_bytes())
    parent=json.loads((GRAPHICS/REPORT).read_bytes())
    require(control['full_product'] and control['health_hal'] and control['product_services'] and
            control['framework_probe'] and control['graphics_overlay']['composer_sha256']==ORIGINAL and
            control['volumes']==parent['volumes'] and control['bundle_sha256']==parent['bundle_sha256'] and
            parent['image_sha256']==CONTROL and parent['storage_config']['sha256']==FSTAB and
            parent['verified'] and parent['fsck_verified'] and parent['comparison']['verified'] and
            audit['physical_elf']['sha256']==COMPOSER and audit['vm_elf']['sha256']==ORIGINAL,
            'Unexpected baseline')
    paths={
        'system':('erofs-vndk31-tar-03/system_a-vndk31-experimental.erofs.img','system/build.prop'),
        'system-ext':('donor/system_ext_a.img','etc/build.prop'),
        'product':('donor/product_a.img','etc/build.prop'),
        'graphics':('vm-storage-config-01/overlay/'+NAME,'etc/vintf/manifest.xml'),
        'private-graphics':('software-egl-cuttlefish-01/surfaceflinger-private-callback-compat-01/'
                            'surfaceflinger-private-libgui.erofs.img','surfaceflinger')
    }
    volumes=tuple(Volume(k,ROOT/path,control['volumes'][k]['bytes'],control['volumes'][k]['sha256'],witness)
                  for k,(path,witness) in paths.items())
    require(bundle_digest(volumes)==control['bundle_sha256'] and
            sum(v.size for v in volumes)==control['bundle_bytes']==parent['bundle_bytes'], 'VM 38 bundle mismatch')
    for v in volumes:
        require(v.path.resolve()==v.path and v.path.is_file(),'Unsafe path')
        with v.path.open('rb') as stream:
            validate_stream(v,stream)
    return audit,parent,volumes


def replacement(before,physical,audit,parent):
    require(before['complete'] and physical['complete'] and not before['hardlink_groups'] and
            not physical['hardlink_groups'] and before['summary']==audit['vm_summary'] and
            physical['summary']==audit['physical_summary'],'Unexpected inventory')
    diff=compare(physical,before)
    diff.pop('verified')
    require(diff==audit['physical_to_vm'] and all(before['entries'][n]==v for n,v in audit['additions'].items())
            and before['entries'][TABLE]==parent['storage_config']['metadata']
            and all(before['entries'][n]==v for n,v in parent['health_hal']['entries'].items()),
            'Unexpected inventory difference or Health metadata')
    old,new=before['entries'][ELF],physical['entries'][ELF]
    require(old==audit['vm_elf'] and new==audit['physical_elf'] and
            old | dict(sha256=COMPOSER,size=new['size'])==new and new['mode']=='0755' and
            new['uid']==0 and new['gid']==2000 and new['nlink']==1 and not new['capability_present'] and
            new['selinux']=='u:object_r:hal_graphics_composer_default_exec:s0', 'Unexpected ELF or metadata')
    return new


def certify(before,after,item):
    expected=before | dict(entries=before['entries'] | {ELF:item})
    exact=compare(expected,after)
    require(exact['verified'] and not after['errors'] and expected['entries']==after['entries'] and
            len(after['entries'])==after['summary']['selinux_labeled_entries']==53 and
            not after['hardlink_groups'], 'Unexpected content, xattr, link, size or metadata')
    diff=compare(before,after)
    require(not diff['added'] and not diff['removed'] and len(diff['mismatches'])==1 and
            diff['mismatches'][0]['path']==ELF and set(diff['mismatches'][0]['fields'])=={'sha256','size'},
            'Expected exactly one changed executable')
    return exact,dict(verified=True,added=[],removed=[],changed=[ELF],
                      fields=diff['mismatches'][0]['fields'],exact_directory_sizes=True,
                      hardlink_groups_preserved=True,entries_checked=53)


def run(out,verify=False):
    require(os.geteuid()==0 and 'microsoft' in os.uname().release.lower() and os.nice(0)==19 and
            os.readlink('/proc/self/ns/mnt')!=os.readlink('/proc/1/ns/mnt'),
            'Use nice -n 19 in a private WSL mount namespace')
    require(out.parent==HERE and out.resolve()==out and not out.is_symlink() and
            (out.is_dir() if verify else not out.exists()), 'Expected new local directory or --verify')
    if verify:
        require({p.name for p in out.iterdir()}=={NAME,REPORT} and
                all(p.is_file() and not p.is_symlink() for p in out.iterdir()), 'Unexpected output')
    audit,parent,volumes=inputs()
    with TemporaryDirectory(dir=HERE) as folder:
        work=Path(folder)
        dest=out if verify else work/'result'
        if not verify:
            dest.mkdir()
        archive=work/'vendor.tar'
        image=dest/NAME
        with mount_ro(pinned(E/NAME,PHYSICAL)) as original:
            physical=inventory(original)
            elf=pinned(original/ELF,COMPOSER).read_bytes()
        require(elf[:6]==b'\x7fELF\x02\x01' and elf[16:20]==b'\x03\x00\xb7\x00' and
                all(marker not in elf for marker in (b'BRPRESENT',b'BRHWCOST')),
                'Unexpected ELF type or timing markers')
        with mount_ro(pinned(GRAPHICS/NAME,CONTROL)) as base:
            before=inventory(base)
            item=replacement(before,physical,audit,parent)
            table=pinned(base/TABLE,FSTAB).read_bytes()
            require(table==audit['source'][TABLE].encode() and table.count(b'\n')==1 and
                    table.startswith(b'tmpfs /data tmpfs ') and b'/dev/' not in table, 'Fstab not RAM-only')
            if not verify:
                with archive.open('xb') as stream:
                    write_tar(stream,before['entries'] | {ELF:item},lambda name:elf if name==ELF else base/name)
        if not verify:
            subprocess.run(['mkfs.erofs','--tar=f','--preserve-mtime','-b4096','-zlz4hc,9','-C4096',
                            '-T1230768000','-U'+UUID,'-E^xattr-name-filter',image,archive],check=True,
                            stdout=subprocess.DEVNULL,env=dict(os.environ,TMPDIR=folder))
        with mount_ro(image) as mount:
            after=inventory(mount)
            exact,diff=certify(before,after,item)
            require((mount/ELF).read_bytes()==elf and (mount/TABLE).read_bytes()==table,
                    'Post-build mismatch')
        new=replace(volumes[3],path=out/NAME,size=image.stat().st_size,sha=file_hash(image))
        with image.open('rb') as stream:
            validate_stream(new,stream)
        selected=volumes[:3]+(new,volumes[4])
        replacements=parent['replacements'].copy()
        replacements[ELF]=replacements[ELF] | dict(old_sha256=ORIGINAL,new_sha256=COMPOSER)
        # comparison_to_health in the parent describes the original table insertion.
        # The current volume also has the E executable. Keep historical evidence separate.
        proof={k:parent[k] for k in ('health_hal','framework_overlay','product_overlay','stock_composer_control',
                                     'health_receipt_sha256','health_image_sha256','image')}
        storage={k:v for k,v in parent['storage_config'].items()
                 if k not in ('comparison_to_health','encoded_directory_bytes','baseline_entries','controls')}
        proof.update(scope='Offline #38 framework graphics with CPH2205 #22 movie-player E compositor only.',
            verified=True,fsck_verified=True,vm_started=False,phone_used=False,recovery_created=False,
            image_sha256=new.sha,image_bytes=new.size,composer_sha256=COMPOSER,
            base_image_sha256=CONTROL,base_receipt_sha256=file_hash(GRAPHICS/REPORT),
            control_prepared_sha256=file_hash(VM/'prepared.json'),control_bundle_sha256=bundle_digest(volumes),
            physical_graphics_sha256=PHYSICAL,physical_receipt_sha256=file_hash(E/REPORT),audit_sha256=AUDIT,
            builder_sha256=file_hash(HERE/'build_ui.py'),helpers_sha256=HELPERS,
            replacements=replacements,storage_config=storage,changed_file=ELF,entries_checked=len(after['entries']),
            comparison=exact,comparison_to_vm38=diff,installed_composer=item,inventory=after['entries'],
            identical_volumes=[v.name for v in selected if v.name!='graphics'],
            volumes={v.name:dict(sha256=v.sha,bytes=v.size) for v in selected},
            bundle_sha256=bundle_digest(selected),bundle_bytes=sum(v.size for v in selected))
        raw=(json.dumps(proof,indent=2)+'\n').encode()
        if verify:
            require(raw==(out/REPORT).read_bytes(),'Receipt does not match verification')
        else:
            with (dest/REPORT).open('xb') as f:
                f.write(raw)
            dest.rename(out)
        print(json.dumps({k:proof[k] for k in ('image_sha256','image_bytes','bundle_sha256','bundle_bytes',
            'composer_sha256','entries_checked')} | dict(receipt_sha256=sha256(raw).hexdigest())))


if __name__=='__main__':
    parser=ArgumentParser(description=__doc__)
    parser.add_argument('--output',type=Path,default=HERE/'overlay')
    parser.add_argument('--verify',action='store_true')
    args=parser.parse_args()
    run(args.output.absolute(),args.verify)
