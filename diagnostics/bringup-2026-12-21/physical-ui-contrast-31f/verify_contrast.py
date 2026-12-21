"""Local evidence for #31f. The phone and the live installer are never called."""
from pathlib import Path
from hashlib import sha256
import unittest, subprocess, sys, json
import trial31 as t
import profile31 as p

def verification():
    test=unittest.defaultTestLoader.loadTestsFromNames(['test_manual','test_trial31'])
    result=unittest.TextTestRunner(verbosity=1).run(test)
    p.need(result.wasSuccessful() and not result.skipped and result.testsRun==13,'All thirteen checks required')
    t.dependencies()
    folder, compiled, _ = p.review()
    names=['profile31.py','build_contrast.py','build_graphics.py','trial31.py','receive31.py','test_manual.py',
           'test_trial31.py','verify_run31.py','verify_contrast.py','graphics-01/verification.json',
           'launcher-01/compile.json','launcher-01/manifest.json','launcher-01/'+compiled['binary'],
           'test_wait.py','wait-720.json']
    def digest(f):
        return sha256(f.read_bytes()).hexdigest()
    obs_sha='7baaf4968af8da08ce54d2e7089e885dd6bdd5a4133731b38aa2eba08352378e'
    inherited=json.loads(p.read(p.OBS_DIR/'verification.json',obs_sha))
    p.need(all(digest(p.OBS_DIR/key)==val for key,val in inherited['evidence'].items())
           and inherited['linux_tests']==7 and inherited['tests_passed']==19,'Observer evidence')
    p.need(digest(p.GFX/p.GPU['image'])==p.GPU['image_sha256'] and
           compiled['pinned_source_sha256'][p.mode.SUP]==inherited['linux_wait']['supervisor_sha256'],
           'Changed graphics or different supervisor')
    wait=json.loads((p.HERE/'wait-720.json').read_bytes())
    p.need(wait['profile']=='contrast-31f' and wait['duration_ms']>=720000 and wait['requested_s']==720
           and wait['observer_stopped']==wait['reaped']==wait['interrupts']==1 and wait['problem']==0
           and wait['child_status']==41 and wait['linux_namespaces'] and wait['beyond_telemetry_and_ten_minutes']
           and not wait['physical'] and not wait['vm'] and
           all(wait[k]==inherited['linux_wait'][k] for k in ('supervisor_sha256','observer_sha256')), 'Long manual wait')
    obj=dict(profile='contrast-31f', target='CPH2205', physical_execution=False, hardware_test_required=True,
             live_installation_package=False, observed_control='physical-kernel31-client-20261220T033715Z',
             host_tests=result.testsRun,native_manual_tests=1,tests_passed=result.testsRun+1,linux_wait=wait,
             unchanged_observer_tests_inherited=7,observer_verification_sha256=obs_sha,
             observer_and_supervisor_unchanged=True,graphics_image_sha256=p.GPU['image_sha256'],
             graphics_changes=p.GPU['graphics_delta_from_31e'],idc_sha256=p.GPU['idc_sha256'],
             rro_sha256=compiled['rro_sha256'],composer_sha256=compiled['composer_sha256'],
             physical_visual_quality_verified=False,desktop_verified=False,
             kernel_build=31,kernel_sha256=p.IMAGE_SHA,elf_sha256=p.ELF31,compile_sha256=p.COMPILE31,
             manifest_sha256=p.MANIFEST31,control_compile_sha256=p.ref.COMPILE31,
             changed_sources=compiled['graphics_changed_sources'],
             input_record_protocol='BRINPUT/2',read_only_status_samples=2,
             diagnostics_output_limit_ms=compiled['diagnostic_max_after_barrier_ms'],
             unchanged_android_volumes=False,changed_volumes=['graphics'],bundle_sha256=p.BUNDLE_SHA,bundle_bytes=p.BUNDLE_BYTES,android_duration_limit_s=None,
             unchanged_staging_limit_s=compiled['staging_limit_s'],display_guard_s=compiled['handoff_guard_s'],
             automatic_return_after_telemetry=False,return_on_guest_exit=True,
             manual_exit_hardware_verified=False, real_time_battery_verified=False, thermal_reading_verified=False,
             evidence={k:digest(p.HERE/k) for k in names})
    p.need(folder==p.LAUNCHER and obj['evidence']['launcher-01/compile.json']==p.COMPILE31,'Launcher')
    return obj

if __name__=='__main__':
    p.need(sys.argv[1:] in ([],['--save']),'Options')
    data=verification()
    file=p.HERE/'verification.json'
    if file.is_file():
        p.need(data==json.loads(file.read_bytes()),'Manual evidence has changed')
    elif len(sys.argv)>1:
        with file.open('x',encoding='utf8') as f:
            json.dump(data,f,indent=2)
            f.write('\n')
    print('PASS',data['profile'],data['tests_passed'],'wait ms',data['linux_wait']['duration_ms'])
