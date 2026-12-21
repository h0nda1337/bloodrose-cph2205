"""Check what the isolated VM and CPH2205 candidate have in common, entirely offline."""
from pathlib import Path
import json, sys
from hashlib import sha256
HERE=Path(__file__).resolve().parent
ROOT=HERE.parent
VM=ROOT/'recovery-volume-bundle-01/handoff/ram14/framework-advance-01'
G=ROOT/'physical-ui-sim-31g'
F=ROOT/'physical-ui-contrast-31f'
C=ROOT/'ranchu-ui-opacity-02'
OLD=ROOT/'ranchu-ui-fill-01'
def need(x,msg):
    if not x:raise ValueError(msg)
def digest(f):
    need(f.resolve(strict=True)==f and f.is_file(),str(f))
    return sha256(f.read_bytes()).hexdigest()
def pin(f,h):
    need(digest(f)==h,str(f))
    return json.loads(f.read_bytes())
def delta(a,b):
    need(a.keys()==b.keys(),'Changed keys')
    return sorted(k for k in a if a[k]!=b[k])
def emulator(directory,seal):
    d=VM/directory
    smp=pin(d/'smp-check.json',seal)
    job=pin(d/'welcome-check.json',smp['parent_sha256'])
    doc=pin(d/'prepared.json',job['files']['prepared.json'])
    need(smp['network_adapters']==smp['disks']==0 and not smp['physical_execution']
         and job['vm_only'] and job['simulated_input_only'] and not job['mutates_battery']
         and not job['mutates_setup_flags'] and job['guest_kernel_version']==24
         and job['max_taps']==3 and doc['dt']['geometry']==[1080,2400,4352],'VM gates')
    return doc,job

def check():
    seal105='d136d2206705c21b9e4afce3d4c8a6a7ebd8a1c9b2491f6c6ada8938db848183'
    seal107='d75f53c8dc60d993bfaa147cf513cca6c8ece9a03f224a936c0a4d0cf092c7e4'
    before,old=emulator('candidate-105-ram-dialog-wait-smp',seal105)
    after,new=emulator('candidate-107-ram-sim-readable-smp',seal107)
    need(before['dt']==after['dt'] and before['sources_sha256']==after['sources_sha256']
         and old['tap']==new['tap'] and old['dialog_button']==new['dialog_button']
         and old['guest_kernel_image_sha256']==new['guest_kernel_image_sha256']
         and new['control_smp_sha256']==seal105 and new['max_input_command_seconds']==96
         and delta(before['volumes'],after['volumes'])==['graphics'],'Wrong comparison')
    tests=pin(C/'tested.json','81f03dcc437f4c830162c89ad4ec4038f440e39e8d80567cb77ca02f630d6b4b')
    rro=pin(HERE/'signed/manifest.json','e7e4576014fd22aedfd284db6d6b600eb75bb7b2cd9e548c169cc258354e98b6')
    sig=pin(HERE/'signed/verification.json','33598053cd814d904b58417fd49fc499a977de8d5375599b6334f13e28618067')
    need(set(rro['files'])=={'BloodRoseMoto.apk','BloodRoseGoogle.apk'} and sig['overlays']['Moto']['locale_count']==62,
         'Unexpected language count or packages')
    profiles={}
    for name,receipt,binary in [
      ('vm','91c41b266dc5b22b1beaebb76e16ae9db89ca51d0870dbda3b3f1b9e6c5e83d2','d504682c6b96539bb878ba762c2b9ebed3b72106b7e27bd8f1c6caa5b83ac620'),
      ('physical','4a46d8812dc2d73f528c5775ffc9cb20f9b20baa90ed08bcfa8a551ff3452e1c','f7b20d0b8b5676c0c483a6c06c2c8e940b2420812c13714bee420cbc3eff834d')]:
        work=C/(name+'-binary')
        build=pin(work/'build.json',binary)
        folder=C/name/'overlay'
        data=pin(folder/'verification.json',receipt)
        prev=OLD/name/'overlay'/'verification.json'
        first=pin(prev,before['graphics_overlay']['receipt_sha256'] if name=='vm' else
                       '7aa0112f528a538ff25884e7ffcb46667e69046b2a290294bb99c86f3f4916cb')
        diff=delta(first['inventory'],data['inventory'])
        need(diff==['bin/hw/'+build['binary'],'overlay/BloodRoseMoto.apk'],'Unrelated resource changed')
        need(data['profile']==name and data['vm_only']==(name=='vm') and not data['physical_execution']
             and data['verified'] and data['fsck_verified'] and data['offline_required'] and not data['accounts_allowed']
             and digest(folder/data['image'])==data['image_sha256'] and data['rro']['files']==rro['files']
             and build['guest_sha256']==digest(work/'GuestFrameComposer.cpp')==tests['candidate_source_sha256']
             and build['header_sha256']==digest(work/'Fill.h')==digest(C/'Fill.h')==tests['files']['Fill.h']
             and build['trial_binary_sha256']==digest(work/build['binary'])==data['composer_sha256']
             and build['changed_units']==['GuestFrameComposer.o'],'Composer mismatch')
        for apk,h in rro['files'].items():
            need(h==digest(HERE/'signed'/apk)==data['inventory']['overlay/'+apk]['sha256'],'Signed overlay changed')
        profiles[name]=dict(receipt_sha256=receipt,build_sha256=binary,graphics_sha256=data['image_sha256'],
                            composer_sha256=data['composer_sha256'],delta_from_fill=diff)
    need(after['graphics_overlay']['receipt_sha256']==profiles['vm']['receipt_sha256']
         and after['volumes']['graphics']['sha256']==profiles['vm']['graphics_sha256'] and
         profiles['vm']['composer_sha256']!=profiles['physical']['composer_sha256'],'VM linkage')
    gfx=pin(G/'graphics-01/verification.json','1c445335f25d20237f1699a6b2923f58911a1021b337ff77fe3e6d7d78cec2ff')
    prior=pin(F/'verification.json','9c984aeb055eff2b75dea4a18985376a58e9fe5c009601609e83433a63c10bcf')
    setup=pin(G/'launcher-01/compile.json','52f832b6aadb9904d6f08f731c5fab5b82112af9c84976adaa34efaa79b9c9fa')
    control=pin(F/'launcher-01/compile.json',prior['compile_sha256'])
    newvol=pin(G/'launcher-01/manifest.json',setup['manifest_sha256'])
    oldvol=pin(F/'launcher-01/manifest.json',prior['manifest_sha256'])
    need(setup['manual_exit'] and setup['observation_deadline_s'] is None and not setup['return_after_telemetry']
         and delta(control['pinned_source_sha256'],setup['pinned_source_sha256'])==['volume_pins.h']
         and [a['name'] for a,b in zip(newvol['volumes'],oldvol['volumes'],strict=True) if a!=b]==['graphics']
         and setup['idc_sha256']==gfx['idc_sha256']==prior['idc_sha256']
         and gfx['control_sha256']==profiles['physical']['receipt_sha256']
         and gfx['control_image_sha256']==profiles['physical']['graphics_sha256']
         and setup['graphics_evidence_sha256']==digest(G/'graphics-01/verification.json')
         and digest(G/'graphics-01'/gfx['image'])==newvol['volumes'][3]['sha256']==gfx['image_sha256']
         and setup['elf_sha256']==digest(G/'launcher-01'/setup['binary']),'Physical linkage')
    return dict(scope='Offline. Same UI resources and composer sources. Two separate binaries.',
        physical_execution=False,vm_runtime_evaluated=False,vm_control=seal105,vm_trial=seal107,
        kernel_vm=24,kernel_phone=31,vm_input_timeout_seconds=[36,96],physical_has_injected_input=False,
        images=profiles,shared_apks_sha256=rro['files'],shared_composer_source_sha256=tests['candidate_source_sha256'],
        shared_header_sha256=tests['files']['Fill.h'],touch_idc_sha256=gfx['idc_sha256'],
        phone_graphics_with_idc_sha256=gfx['image_sha256'],phone_elf_sha256=setup['elf_sha256'],
        launcher_changed=['volume_pins.h'],phone_bundle_sha256=newvol['bundle_sha256'],
        phone_bundle_bytes=newvol['bundle_bytes'],android_deadline_s=None)
if __name__=='__main__':
    need(sys.argv[1:] in ([],['--save']),'Options')
    info=check()
    result=HERE/'profiles.json'
    data=(json.dumps(info,indent=2)+'\n').encode()
    if result.exists():need(result.read_bytes()==data,'Different profiles')
    elif len(sys.argv)>1:
        with result.open('xb') as f:f.write(data)
    print('Verified, profiles',sha256(data).hexdigest())
