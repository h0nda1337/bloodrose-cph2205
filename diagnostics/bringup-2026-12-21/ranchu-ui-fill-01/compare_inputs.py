"""Cross-check the local VM comparison and the physical candidate without running either."""
import sys,json
from pathlib import Path
from hashlib import sha256
from measure_frames import ROOT, VM, DIRS, need, load

ARM=ROOT.parent/'physical-ui-contrast-31f'
THEME=ROOT.parent/'ui-setup-contrast-02/signed'
RUNS={103:'304ac03420a06822c9ee67438bb508d923c5ea861b84a20c5ba70cff4395c3e4',104:'9d1a2f564635a1c4ee1d32edf86f8095f841ba8f8d801f655005fb903ee54be4'}
OVERLAYS={'vm':'cc81a3b636b7a02c0a044f4059c7ae12b331481365f46b84f8d713879a479d2b',
          'physical':'7aa0112f528a538ff25884e7ffcb46667e69046b2a290294bb99c86f3f4916cb'}
def digest(p):
    need(p.is_file() and p.resolve()==p,'Unexpected file '+p.name)
    return sha256(p.read_bytes()).hexdigest()
def check(p,h):
    need(digest(p)==h,'Unexpected contents '+p.name)
def vm(n):
    folder=VM/DIRS[n]
    seal=load(folder/'smp-check.json',RUNS[n])
    pr=load(folder/'welcome-check.json',seal['parent_sha256'])
    for name,h in pr['files'].items():
        check(folder/name,h)
    doc=load(folder/'prepared.json')
    check(folder/'runtime-init',doc['elf_sha256'])
    check(folder/'run_smp.py.snapshot',seal['monitor_sha256'])
    need(pr['guest_kernel_version']==24 and pr['vm_only'] and not pr['physical']
         and pr['initrd']==seal['guest_initrd_sha256'] and pr['policy']==seal['guest_policy_sha256']
         and seal['disks']==seal['network_adapters']==0 and not seal['physical_execution']
         and pr['test_battery_vm_only'] is False and not pr['mutates_battery'] and not pr['mutates_setup_flags']
         and pr['max_taps']==3 and pr['simulated_input_only'] and pr['watchdog_enabled'],'Uncontrolled run')
    sources={p.relative_to(folder/'source').as_posix():digest(p)
             for p in (folder/'source').rglob('*') if p.is_file()}
    return pr,doc,sources
def compare():
    arm_sha='9c984aeb055eff2b75dea4a18985376a58e9fe5c009601609e83433a63c10bcf'
    arm=load(ARM/'verification.json',arm_sha)
    for n,h in arm['evidence'].items():
        check(ARM/n,h)
    gfx=load(ARM/'graphics-01/verification.json')
    check(ARM/'graphics-01'/gfx['image'],arm['graphics_image_sha256'])
    need(arm['tests_passed']==14 and arm['linux_wait']['duration_ms']>=720000
         and arm['android_duration_limit_s'] is None and not arm['automatic_return_after_telemetry']
         and arm['return_on_guest_exit'] and not arm['physical_execution']
         and arm['changed_volumes']==['graphics'] and arm['kernel_build']==31,'Manual profile mismatch')
    tests=load(ROOT/'tested.json','504cab68eb160633cd1c92426cbf94ac65c2582c1cd334f334b582ce84cca2ee')
    for n,h in tests['files'].items():
        check(ROOT/n,h)
    theme=load(THEME/'manifest.json',arm['rro_sha256'])
    spec=load(THEME/'verification.json','76674b407fb3951a6a925cdcf523860864b28dc3cfbfc7ceca18121a0f435630')
    for tag in ['Google','Moto']:
        k='BloodRose'+tag+'.apk'
        entry=spec['overlays'][tag]
        need(entry['signature_v2_v3'] and not entry['permissions'] and not entry['code']
             and entry['sha256']==theme['files'][k],'Overlay contents')
        check(THEME/k,entry['sha256'])
    comp={}
    for label,h in OVERLAYS.items():
        path=ROOT/label/'overlay'
        v=load(path/'verification.json',h)
        check(path/v['image'],v['image_sha256'])
        check(path.parent/'manifest.json',v['manifest_sha256'])
        b=ROOT/(label+'-binary')
        binary=load(b/'build.json',v['composer_trial_receipt_sha256'])
        check(b/'GuestFrameComposer.cpp',binary['guest_sha256'])
        check(b/binary['binary'],v['composer_sha256'])
        need(v['verified'] and not v['physical_execution'] and v['profile']==label
             and v['vm_only']==(label=='vm') and binary['vm_only']==v['vm_only']
             and binary['trial_binary_sha256']==v['composer_sha256'] and binary['changed_units']==['GuestFrameComposer.o']
             and binary['guest_sha256']==tests['candidate_source_sha256']
             and binary['tests_sha256']==digest(ROOT/'tested.json') and binary['header_sha256']==digest(ROOT/'Fill.h')
             and v['rro']['files']==theme['files'] and v['rro']['manifest_sha256']==arm['rro_sha256'],'Graphic mismatch')
        comp[label]=dict(elf=v['composer_sha256'],source=binary['guest_sha256'],libyuv=binary['libyuv_sha256'],
                         overlay=v['image_sha256'])
    need(comp['physical']['elf']==arm['composer_sha256']==gfx['composer_sha256']!=comp['vm']['elf']
         and comp['physical']['overlay']==gfx['control_image_sha256'] and gfx['control_sha256']==OVERLAYS['physical']
         and comp['vm']['libyuv']==comp['physical']['libyuv'],'Role crossover')
    a,x,s=vm(103)
    b,y,t=vm(104)
    need(s.keys()==t.keys() and {k for k in s if s[k]!=t[k]}=={'volume_pins.h'}
         and {k for k in x['volumes'] if x['volumes'][k]!=y['volumes'][k]}=={'graphics'}
         and set(x)==set(y) and {k for k in x if x[k]!=y[k]}=={'elf_sha256','bundle_sha256','graphics_overlay','volumes'}
         and all(a[k]==b[k] for k in ('start_preview_sha256','guest_kernel_image_sha256','policy',
                                     'client_overlay_sha256','max_taps','data_tmpfs_mib','tap','dialog_button'))
         and b['overlay']==OVERLAYS['vm'] and b['composer_sha256']==comp['vm']['elf']
         and y['volumes']['graphics']['sha256']==comp['vm']['overlay'],'Unpaired VMs')
    return dict(executed_on_hardware=False,phone_verification_sha256=arm_sha,phone_kernel=31,vm_kernel=24,
                comparison=[103,104],vm_seals=RUNS,only_changed_volume='graphics',identical_input_program=True,
                shared_composer_source=True,shared_overlays=True,distinct_runtime_binaries=True,roles=comp,
                phone_duration_s=None,temporary_data_mib=a['data_tmpfs_mib'],colors=spec['colors'],
                source_sha256=digest(Path(__file__).resolve()))
if __name__=='__main__':
    need(sys.argv[1:] in ([],['--save']),'Use --save or no parameters')
    out=ROOT/'comparison-inputs.json'
    result=compare()
    body=(json.dumps(result,indent=2)+'\n').encode()
    if out.exists():
        need(body==out.read_bytes(),'Evidence changed')
    elif len(sys.argv)>1:
        with out.open('xb') as f:f.write(body)
    print('Paired graphics, same emulated input and same compositor source. No phone calls.')
