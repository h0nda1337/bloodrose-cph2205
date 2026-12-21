"""Private CPH2205 RAM preview input. Replace only the VM 39 compositor with the #22 E control."""
from argparse import ArgumentParser
from contextlib import contextmanager
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

sys.dont_write_bytecode=True
HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[1]
sys.path.insert(0,str(HERE.parent))
from audit import E, VM, ELF, TABLE, NAME, compare, inventory, pinned, checked, require, permissions, query, file_hash
from build_ui import COMPOSER, ORIGINAL, PHYSICAL, AUDIT, REPORT, write_tar, Volume, bundle_digest, validate_stream
from dataclasses import replace

AUDIO=ROOT/'vm-audio-hal-01'
BASE=AUDIO/'overlay'
VM39=VM.parent/'candidate-39-ram-audio/prepared.json'
PREPARED='6fc4eaf8d11f6ba10bfb62095fdcbbfa49c5454dd779a34f9592e8204e5040c7'
BASE_IMAGE='73725f5b878882ec8c10e3b03783a1a05dd955855291cf8cb800bccfba11d92c'
BASE_RECEIPT='07bdaa964f6c2f325de74b5bfa1ba46ba7c689a99eede53339d4a121a49bc2df'
CLOSURE='697406604baaea8f441cc4b8b220b8142ed4ad682502b17413607ca9870e2c9d'
POLICY=ROOT/'drm-cadence-01/policy-01/cadence.policy30'
POLICY_PIN='ec2dda32dc75b88ac539b8de52eef6f9d7a4b09c1154cf7c8162422dcb36d7e1'
PREVIOUS='bb7c23acef0bd0a96d908e461f735052d8eb19e33c0b8e6e47e1edb070df4055'
UUID='147b0dec-365f-51c7-9911-e9cc08e59efa'
XML=['etc/audio_policy_configuration.xml','etc/primary_audio_policy_configuration.xml',
     'etc/audio_policy_volumes.xml','etc/default_volume_tables.xml','etc/audio_effects.xml']


def policy_checks(closure,control):
    # Evaluate only the permission matrix. Never load a policy into Linux.
    pinned(POLICY,POLICY_PIN)
    expected=closure['libsepol']['allowed']
    rules=[]
    for key in expected:
        domain,target,perm=key.split()
        label,kind=target.rsplit(':',1)
        rules.append((domain,label,kind,perm))
    require(len(expected)==18 and all(expected.values()) and query(POLICY,rules)==expected,
            'Missing audio permissions on #22')
    extra=query(POLICY,[
        ('init','r:hal_graphics_composer_default','process','transition'),
        ('hal_graphics_composer_default','object_r:hal_graphics_composer_default_exec','file','entrypoint'),
        ('hal_graphics_composer_default','object_r:dri_device','chr_file','open read write ioctl'),
        ('hal_audio_default','object_r:vendor_file','dir','search'),
        ('hal_audio_default','object_r:vendor_configs_file','dir','search')])
    require(all(extra.values()),'Denied extra checks '+str([k for k,v in extra.items() if not v]))
    # Check both directions of this policy restriction. Record, do not grant or assume runtime access.
    guest=pinned(ROOT/'software-hwc-cuttlefish-01/jit-policy-simpledrm-vm-01'/
        'motorola14-oppo31-cf-graphics-jit-simpledrm-vm.policy30',closure['libsepol']['policy_sha256'])
    data_rules=[('init','object_r:audioserver_data_file','dir','getattr create search read write'),
                ('audioserver','object_r:audioserver_data_file','dir','getattr create search read write'),
                ('audioserver','object_r:audioserver_data_file','file','getattr create open read write')]
    data=query(POLICY,data_rules)
    require(len(data)==15 and data==query(guest,data_rules) and
        all(v==k.startswith('init ') for k,v in data.items()), 'Audioserver data access changed')
    health=permissions(POLICY)
    require(health==control['physical_policy'],'Unexpected storage or health permissions')
    return dict(policy_sha256=POLICY_PIN,checked_audio=expected,checked_audio_and_graphics=extra,
                health_and_storage=health,audioserver_data_same_as_vm39=data,loaded_into_kernel=False)


@contextmanager
def mounted(image,pin):
    pinned(image,pin)
    subprocess.run(['fsck.erofs','--extract',image],check=True,stdout=subprocess.DEVNULL)
    with TemporaryDirectory(dir=HERE) as path:
        subprocess.run(['mount','-t','erofs','-o','ro,loop,nodev,noexec,nosuid',image,path],check=True)
        try:
            yield Path(path)
        finally:
            subprocess.run(['umount',path],check=True)


def sources():
    prior=checked(BASE/REPORT,BASE_RECEIPT)
    vm=checked(VM39,PREPARED)
    closure=checked(AUDIO/'closure-01.json',CLOSURE)
    control=checked(HERE.parent/'audit-01.json',AUDIT)
    previous=checked(HERE.parent/'overlay'/REPORT,PREVIOUS)
    require(prior['image_sha256']==vm['graphics_overlay']['sha256']==BASE_IMAGE and
            prior['composer_sha256']==vm['graphics_overlay']['composer_sha256']==ORIGINAL and
            vm['graphics_overlay']['receipt_sha256']==BASE_RECEIPT and vm['volumes']==prior['volumes']
            and vm['bundle_sha256']==prior['bundle_sha256'] and vm['bundle_bytes']==prior['bundle_bytes']
            and prior['verified'] and prior['fsck_verified'] and prior['comparison']['verified']
            and prior['closure_sha256']==CLOSURE and prior['audio_hal']['config_files']==XML==closure['config_bindings']
            and not closure['dynamic']['strong_unresolved'] and not closure['dynamic']['alsa_included']
            and prior['base_image_sha256']==previous['base_image_sha256'] and previous['composer_sha256']==COMPOSER,
            'Unexpected image lineage')
    config=policy_checks(closure,control)
    witnesses=['system/build.prop','etc/build.prop','etc/build.prop','etc/vintf/manifest.xml','surfaceflinger']
    selection=tuple(Volume(name,Path('.'),vm['volumes'][name]['bytes'],vm['volumes'][name]['sha256'],w)
                    for name,w in zip(['system','system-ext','product','graphics','private-graphics'],witnesses,strict=True))
    require(bundle_digest(selection)==vm['bundle_sha256'],'Invalid source stream')
    return prior,control,previous,config,selection


def expected(old,prior,control,previous):
    entries=old['entries']
    require(old['complete'] and len(entries)==89 and not old['hardlink_groups'] and not old['errors']
            and entries[ELF]==control['vm_elf'] and entries[TABLE]==prior['storage_config']['metadata']
            and all(entries[n]==v for group in ('audio_hal','health_hal') for n,v in prior[group]['entries'].items())
            and all(entries[n]['mode']=='0644' and not entries[n]['uid'] and not entries[n]['gid'] and
                    entries[n]['selinux']=='u:object_r:vendor_configs_file:s0' for n in XML),
            'Unexpected HAL, XML or graphics')
    new=control['physical_elf']
    require(new==previous['installed_composer']==entries[ELF] | dict(sha256=COMPOSER,size=new['size'])
            and new['selinux']=='u:object_r:hal_graphics_composer_default_exec:s0' and
            new['mode']=='0755' and new['uid']==0 and new['gid']==2000 and not new['capability_present'],
            'Unexpected composer metadata')
    return old | dict(entries=entries | {ELF:new})


def compare_to_39(old,new,goal,previous):
    exact=compare(goal,new)
    require(exact['verified'] and new['entries']==goal['entries'] and not new['errors']
            and new['summary']['selinux_labeled_entries']==len(new['entries'])==89, 'Unexpected difference')
    diff=compare(old,new)
    require(not diff['removed'] and not diff['added'] and len(diff['mismatches'])==1
            and diff['mismatches'][0]['path']==ELF and set(diff['mismatches'][0]['fields'])=={'size','sha256'},
            'Expected only one changed ELF')
    # Compare to the separate physical E-only overlay too.
    old_e=previous['inventory']
    require(set(old_e)<=set(new['entries']) and all(v==new['entries'][n] for n,v in old_e.items()
            if v['type']=='regular'), 'A non-audio file from the prior E candidate changed')
    return exact,dict(verified=True,changed=[ELF],added=[],removed=[],entries_checked=89,
        fields=diff['mismatches'][0]['fields'],exact_directory_sizes=True,hardlink_groups_preserved=True,
        sound_xml_identical=XML,unchanged_original_e_regular_files=True)


def run(check):
    require(os.geteuid()==0 and 'microsoft' in os.uname().release.lower() and os.nice(0)==19 and
            os.readlink('/proc/self/ns/mnt')!=os.readlink('/proc/1/ns/mnt'),'Use a private WSL namespace, nice -n 19')
    for p in (HERE/NAME,HERE/REPORT):
        require(p.resolve()==p and not p.is_symlink() and (p.is_file() if check else not p.exists()),
                'No overwrites. Use --verify to check an existing candidate.')
    prior,control,prev,policy,volumes=sources()
    with mounted(E/NAME,PHYSICAL) as original:
        elf=pinned(original/ELF,COMPOSER).read_bytes()
        require(inventory(original)['entries'][ELF]==control['physical_elf'], 'Wrong physical E ELF')
    with TemporaryDirectory(dir=HERE) as folder:
        work=Path(folder)
        image=(HERE if check else work)/NAME
        with mounted(BASE/NAME,BASE_IMAGE) as vm:
            old=inventory(vm)
            goal=expected(old,prior,control,prev)
            if not check:
                with (work/'vendor.tar').open('xb') as fp:
                    write_tar(fp,goal['entries'],lambda n:elf if n==ELF else vm/n)
        if not check:
            subprocess.run(['mkfs.erofs','--tar=f','--preserve-mtime','-b4096','-zlz4hc,9','-C4096',
                '-T1230768000','-U'+UUID,'-E^xattr-name-filter',image,work/'vendor.tar'],check=True,
                stdout=subprocess.DEVNULL,env=dict(os.environ,TMPDIR=folder))
        pin=file_hash(image)
        with mounted(image,pin) as result:
            new=inventory(result)
            exact,diff=compare_to_39(old,new,goal,prev)
            require((result/ELF).read_bytes()==elf,'Unexpected linked ELF')
        graphic=replace(volumes[3],path=HERE/NAME,sha=pin,size=image.stat().st_size)
        with image.open('rb') as fp:
            validate_stream(graphic,fp)
        selected=volumes[:3]+(graphic,volumes[4])
        replacements=prior['replacements'].copy()
        replacements[ELF]=replacements[ELF] | dict(old_sha256=ORIGINAL,new_sha256=COMPOSER)
        proof={k:prior[k] for k in ('image','audio_hal','health_hal','framework_overlay','product_overlay',
            'health_image_sha256','health_receipt_sha256','storage_config','closure_sha256','sdk_sha256',
            'stock_composer_control','identical_volumes')}
        proof.update(scope='Offline #22 RAM input with VM 39 silent HAL and physical E compositor. No device execution.',
            vm_started=False,physical_execution=False,recovery_created=False,verified=True,fsck_verified=True,
            base_image_sha256=BASE_IMAGE,base_receipt_sha256=BASE_RECEIPT,composer_sha256=COMPOSER,
            image_sha256=pin,image_bytes=graphic.size,replacements=replacements,changed_file=ELF,
            control_prepared_sha256=PREPARED,control_bundle_sha256=prior['bundle_sha256'],
            physical_control_graphics_sha256=PHYSICAL,physical_ui_receipt_sha256=PREVIOUS,
            comparison=exact,comparison_to_vm39=diff,inventory=new['entries'],entries_checked=89,
            physical_selinux=policy,installed_composer=new['entries'][ELF],builder_sha256=file_hash(Path(__file__)),
            volumes={v.name:dict(sha256=v.sha,bytes=v.size) for v in selected},
            bundle_sha256=bundle_digest(selected),bundle_bytes=sum(v.size for v in selected))
        raw=(json.dumps(proof,indent=2)+'\n').encode()
        if check:
            require((HERE/REPORT).read_bytes()==raw,'Receipt changed')
        else:
            with (work/REPORT).open('xb') as fp:
                fp.write(raw)
            image.rename(HERE/NAME)
            (work/REPORT).rename(HERE/REPORT)
        print(json.dumps({k:proof[k] for k in ('image_sha256','image_bytes','composer_sha256','bundle_sha256',
            'bundle_bytes','entries_checked')} | {'receipt_sha256':sha256(raw).hexdigest()}))


if __name__=='__main__':
    parser=ArgumentParser(description=__doc__)
    parser.add_argument('--verify',action='store_true')
    run(parser.parse_args().verify)
