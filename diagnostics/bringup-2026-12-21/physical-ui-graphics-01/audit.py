"""Compare read-only Android graphics inputs with no guest or physical execution."""
import json, os, subprocess, sys
from pathlib import Path
from tempfile import TemporaryDirectory
from hashlib import sha256
from contextlib import contextmanager

sys.dont_write_bytecode=True
HERE=Path(__file__).resolve().parent
ROOT=HERE.parent
VM=ROOT/'recovery-volume-bundle-01/handoff/ram14/framework-advance-01/candidate-38-ram-netd'
HW=ROOT/'bootanimation-cpu-pipeline-01/launcher-01'
PHYSICAL=ROOT/'bootanimation-cpu-pipeline-01/device-overlay/image-01'
GRAPHICS=ROOT/'vm-storage-config-01/overlay'
E=ROOT/'drm-cadence-01/graphics-vector-01'
NAME='cf14-17088453-simpledrm-vendor.erofs.img'
ELF='bin/hw/android.hardware.graphics.composer3-service.ranchu'
TABLE='etc/fstab.bloodrose_virt'
HEALTH='etc/init/android.hardware.health-service.example.rc'
HEADER='source/handoff/bootstrap_assets.generated.h'
sys.path[:0]=[str(ROOT/p) for p in ('tools','android-cpu-groups-01','drm-cadence-01')]
from inventory_erofs import inventory, compare, file_hash
from profiles import decode
from check_access import query


def require(ok,msg):
    if not ok:
        raise ValueError(msg)


def pinned(file,pin):
    require(file.is_file() and file.resolve()==file and file_hash(file)==pin,'Unexpected input '+str(file))
    return file


def checked(file,pin):
    return json.loads(pinned(file,pin).read_bytes())


@contextmanager
def mount_ro(image):
    subprocess.run(['fsck.erofs','--extract',image],check=True,stdout=subprocess.DEVNULL)
    with TemporaryDirectory(dir=HERE) as temp:
        subprocess.run(['mount','-t','erofs','-o','ro,nodev,noexec,nosuid,loop',image,temp],check=True)
        try:
            yield Path(temp)
        finally:
            subprocess.run(['umount',temp],check=True)


def permissions(file):
    h='hal_health_default'
    rules=[(h,'object_r:hal_health_default_exec','file','entrypoint'),
      ('init','r:'+h,'process','transition'), (h,'object_r:hal_health_service','service_manager','add'),
      ('system_server','object_r:hal_health_service','service_manager','find'),
      ('system_server','r:'+h,'binder','call'), (h,'r:system_server','binder','call'),
      (h,'object_r:sysfs_batteryinfo','file','open read'),
      (h,'r:'+h,'netlink_kobject_uevent_socket','read'),
      (h,'object_r:vendor_file','file','map'),(h,'object_r:sysfs','file','open read')]
    for source in ['init','vold','ueventd']:
        rules += [(source,'object_r:vendor_configs_file','file','open read'),
                  (source,'object_r:metadata_file','dir','search')]
    return query(file,rules)


def main():
    require(os.geteuid()==0 and 'microsoft' in os.uname().release.lower() and
            os.readlink('/proc/self/ns/mnt')!=os.readlink('/proc/1/ns/mnt'),'Use private WSL mount namespace')
    vm=checked(VM/'prepared.json','fc9c4ac957acfa3fbff399b21289f9bcbdda8be9d284d0d73e88c8c6e05a8686')
    hw=checked(HW/'compile.json','491d4e0fe20f77bd3b285415fc915143549f392bd7e7ad18cdc2061f73104bc3')
    trace=checked(ROOT/'physical-kernel22-movie-player-01/capture/run.json',
                  'e49922ef5a9ca329edf47b24cddac425d797e514b894b3bd587667ed42e1b1c1')
    require(trace['staged'] and trace['kernel_build']==22 and trace['manifest_sha256']==hw['manifest_sha256']
        and trace['policy_sha256']==hw['policy_sha256'] and trace['launcher_sha256']==hw['elf_sha256'],
        'Unexpected control')
    live=checked(PHYSICAL/'manifest.json',trace['manifest_sha256'])
    base=checked(E/'verification.json','2d637c9367673cdc4e2aa97e4ce0e49deaee8404281d5c5e03e719cf73e977de')
    modern=checked(GRAPHICS/'verification.json',vm['graphics_overlay']['receipt_sha256'])
    require(trace['volume_sha256']=={v['name']:v['sha256'] for v in live['volumes']}
        and trace['volume_sha256']['graphics']==base['graphics_sha256']
        and vm['volumes']['graphics']['sha256']==modern['image_sha256']
        and vm['graphics_overlay']['composer_sha256']==modern['replacements'][ELF]['new_sha256'],
        'Inconsistent source pins')
    old=pinned(E/NAME,base['graphics_sha256'])
    fresh=pinned(GRAPHICS/NAME,modern['image_sha256'])
    with mount_ro(old) as m:
        a=inventory(m)
    with mount_ro(fresh) as m:
        b=inventory(m)
        special={p:(m/p).read_text() for p in (TABLE,HEALTH)}
    require(a['complete'] and b['complete'] and not a['hardlink_groups'] and not b['hardlink_groups'],
            'Incomplete inventory')
    require(a['entries'][ELF]['sha256']==base['composer_sha256'] and
            b['entries'][ELF]['sha256']==vm['graphics_overlay']['composer_sha256'] and
            b['entries'][TABLE]==modern['storage_config']['metadata'],'Unverified compositor or fstab')
    diff=compare(a,b)
    diff.pop('verified')
    exact_sizes={k:[a['entries'][k]['size'],b['entries'][k]['size']] for k in a['entries'].keys()&b['entries'].keys()
                 if a['entries'][k]['type']=='directory' and a['entries'][k]['size']!=b['entries'][k]['size']}
    phys=decode(pinned(HW/HEADER,hw['pinned_source_sha256'][HEADER[7:]]).read_bytes())
    virt=decode(pinned(VM/HEADER,'778637b8389a154d9237b8a7fdfcc86fff01a22946b3e1dad2bd2c33d7834cd5').read_bytes())
    require(vm['assets']=={k:dict(bytes=len(v),sha256=sha256(v).hexdigest()) for k,v in virt.items()},
            'Unexpected VM assets')
    def details(data):
        keys=['health','idmap','vold','apexd.status=ready','mount_all','vendor/overlay','ro.hardware',
              'ro.boot.hardware','ro.product','/metadata','ro.board','hardware.platform','/dev/block','fstab',
              'setprop service.bootanim','start zygote','start netd','start installd','start bootanim']
        return {name:[dict(line=n,text=line.strip()) for n,line in enumerate(content.decode().splitlines(),1)
                        if any(word in line for word in keys)] for name,content in data.items()
                if name.endswith('.rc') or name=='vendor/build.prop'}
    policy=pinned(ROOT/'drm-cadence-01/policy-01/cadence.policy30',hw['policy_sha256'])
    result=dict(scope='Offline comparison only. No image creation or guest execution.',script_sha256=file_hash(Path(__file__)),
        hashes={str(p.relative_to(ROOT)):file_hash(p) for p in [VM/'prepared.json',HW/'compile.json',PHYSICAL/'manifest.json',
             ROOT/'physical-kernel22-movie-player-01/capture/run.json',GRAPHICS/'verification.json',E/'verification.json',
             fresh,old,policy]},physical_bundle_bytes=live['bundle_bytes'],vm_bundle_bytes=vm['bundle_bytes'],
        physical_volumes={v['name']:v['sha256'] for v in live['volumes']},
        vm_volumes={name:v['sha256'] for name,v in vm['volumes'].items()},
        physical_summary=a['summary'],vm_summary=b['summary'],physical_to_vm=diff,encoded_directory_sizes=exact_sizes,
        additions={n:b['entries'][n] for n in diff['added']},source= special,
        physical_elf=a['entries'][ELF],vm_elf=b['entries'][ELF],
        physical_policy=permissions(policy),assets_phys=details(phys),assets_vm=details(virt),
        physical_vendor_build=phys['vendor/build.prop'].decode(),vm_vendor_build=virt['vendor/build.prop'].decode(),
        asset_delta=sorted(name for name in set(phys)|set(virt) if phys.get(name)!=virt.get(name)),fsck_verified=True)
    print(json.dumps(result,sort_keys=True,indent=2))


if __name__=='__main__':
    main()
