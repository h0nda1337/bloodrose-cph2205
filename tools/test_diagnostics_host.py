#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause
# Copyright (c) 2026 h0nda1337
"""Run actual diagnostic C with syscall/loader mocks and synthetic files only.

No Android ELF, USB/ADB/SSH, I2C, BPF syscall or target binary is executed.
All generated C, synthetic files and native host executables stay temporary.
"""
import argparse
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

sys.dont_write_bytecode=True
ROOT=Path(__file__).resolve().parents[1]
DIAG=ROOT/'diagnostics'
sys.path.insert(0,str(DIAG))
from bloodrose_identity import HOST_TEST_SERIAL, c_header


def run(argv, **kwargs):
    result=subprocess.run([str(x) for x in argv],capture_output=True,**kwargs)
    if result.returncode:
        raise RuntimeError('Host command failed: '+str(argv[0])+'\n'+result.stderr.decode(errors='replace'))
    return result


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--cc',default='gcc')
    parser.add_argument('--report',type=Path)
    args=parser.parse_args()
    cases=json.loads((DIAG/'host-cases.json').read_text())
    records=[]
    identity={'model':'CPH2205','serial':HOST_TEST_SERIAL,'host_test_only':True}
    preflight=('BLOODROSE_HOST_PREFLIGHT_V1\nmodel=CPH2205\nserial='+HOST_TEST_SERIAL+
               '\nnormal_boot_completed=1\nbattery_percent=80\nobserved_utc=2026-12-02T05:00:00Z\n')
    flags=['-std=c11','-Wall','-Wextra','-Werror','-Wno-misleading-indentation','-O1','-g',
           '-fsanitize=address,undefined','-fno-omit-frame-pointer','-fno-pie','-no-pie']
    with tempfile.TemporaryDirectory(prefix='bloodrose-host-mocks-') as directory:
        work=Path(directory)
        (work/'bloodrose_private_identity.h').write_text(c_header(identity))
        # A host fixture cannot be used to crossbuild the ARM/Android helper.
        blocked=subprocess.run([args.cc,'-x','c','-fsyntax-only','-D__aarch64__=1','-include',str(work/'bloodrose_private_identity.h'),'-'],input=b'',capture_output=True)
        assert blocked.returncode and b'Host-test identity cannot compile' in blocked.stderr
        for kind,source,harness in [('identity','i2c_identity.c','test_identity_host.c'),
                                    ('crc','i2c_crc.c','test_crc_host.c'),
                                    ('observe','mt6360_observe.c','test_sysfs_host.c'),
                                    ('hmi','gralloc_hmi.c','test_client_host.c')]:
            here=work/kind;here.mkdir()
            for path in (DIAG/'helpers'/kind).iterdir():
                if path.suffix in ('.c','.h'):
                    shutil.copyfile(path,here/path.name)
            generated=(here/harness).read_text()
            generated=generated.replace('/* PREFLIGHT_PRIVATE_INSERTED */','strcpy(preflight,'+json.dumps(preflight)+');')
            generated=generated.replace('/* PRIVATE_PREFLIGHT_INSERTED */','strcpy(preflight,'+json.dumps(preflight)+');')
            if kind=='observe':
                generated=generated.replace('#define PARENT_PATH','#define ARRAY_SIZE(a) (sizeof(a)/sizeof((a)[0]))\n#define PARENT_PATH')
            extra=['-DHELPER_SOURCE="'+source+'"'] if kind in ('identity','crc') else []
            if kind=='hmi':
                # Keep actual client functions, replacing only the fixed input
                # identity table for this mock translation unit. No real ELF.
                text=(here/source).read_text()
                payload=here/'synthetic-runtime';payload.mkdir()
                pattern=r'\{PREFIX "([^"\n]+)", (\d+), "([0-9a-f]{64})"\}'
                counter=[0]
                def synthetic(match):
                    number=counter[0];counter[0]+=1
                    data=bytes([number])*64+b'HOST_MOCK_NOT_AN_ELF'
                    path=payload/match[1].lstrip('/');path.parent.mkdir(parents=True,exist_ok=True);path.write_bytes(data)
                    return '{PREFIX "'+match[1]+'", '+str(len(data))+', "'+hashlib.sha256(data).hexdigest()+'"}'
                text=re.sub(pattern,synthetic,text)
                assert counter[0]==9
                (here/source).write_text(text)
                extra=['-DLOCAL_RUNTIME="'+str(payload)+'"']
            (here/harness).write_text(generated)
            executable=here/'host-test'
            run([args.cc,*flags,'-I'+str(work),*extra,here/harness,'-o',executable])
            for case in cases[kind]:
                result=run([executable,case])
                assert b'HOST_' in result.stdout,(kind,case)
                records.append({'helper':kind,'case':case,'passed':True})
            if kind=='hmi':
                vectors=[b'',b'abc',b'a'*55,b'a'*56,b'a'*63,b'a'*64,b'a'*65,bytes(range(256)),bytes(range(256))*16]
                for data in vectors:
                    result=run([executable,'hash-stdin'],input=data)
                    assert result.stdout.decode().strip()==hashlib.sha256(data).hexdigest()
        # Parse/type-check source without running PID1 or issuing BPF calls.
        for relative in ('probe-source-v4-mt6360-observe/capture_init.c','helpers/bpf/bpf_probe.c'):
            run([args.cc,'-std=c11','-Wall','-Wextra','-Werror','-I'+str(work),'-fsyntax-only',DIAG/relative])
    report={'scope':'Host mocks and synthetic files only; not Android/Bionic execution or physical evidence',
            'cases':records,'case_count':len(records),'SHA256_vectors':9,'ASan_UBSan':True,
            'fixture_ARM_build_rejected':True,'PID1_BPF_syntax_only':True,
            'actual_Android_ELF_executions':0,'real_I2C_BPF_USB_SSH_operations':0,'device_images_created':0}
    if args.report:
        args.report.write_text(json.dumps(report,indent=2)+'\n')
    print(json.dumps({key:value for key,value in report.items() if key!='cases'}))


if __name__=='__main__':
    main()
