"""Local evidence for #31d. The phone and the live installer are never called."""
from pathlib import Path
from hashlib import sha256
import unittest, subprocess, sys, json
import trial31 as t
import profile31 as p

def verification():
    test=unittest.defaultTestLoader.loadTestsFromNames(['test_manual','test_trial31'])
    result=unittest.TextTestRunner(verbosity=1).run(test)
    p.need(result.wasSuccessful() and not result.skipped and result.testsRun==12,'All twelve checks required')
    t.dependencies()
    folder, compiled, _ = p.review()
    names=['profile31.py','build_manual.py','manual_mode.py','trial31.py','receive31.py','test_manual.py',
           'test_trial31.py','verify_run31.py','test_wait.py','wait_test.c','wait-405.json','verify_manual.py',
           'launcher-01/compile.json','launcher-01/manifest.json','launcher-01/'+compiled['binary']]
    def digest(f):
        return sha256(f.read_bytes()).hexdigest()
    obj=dict(profile='manual-31d', target='CPH2205', physical_execution=False, hardware_test_required=True,
             live_installation_package=False, observed_control='physical-kernel31-client-20261220T033715Z',
             tests_passed=result.testsRun, linux_wait=json.loads((p.HERE/'wait-405.json').read_bytes()),
             kernel_build=31,kernel_sha256=p.IMAGE_SHA,elf_sha256=p.ELF31,compile_sha256=p.COMPILE31,
             manifest_sha256=p.MANIFEST31,control_compile_sha256=p.ref.COMPILE31,
             changed_sources=compiled['manual_changed_sources'],android_duration_limit_s=None,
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
