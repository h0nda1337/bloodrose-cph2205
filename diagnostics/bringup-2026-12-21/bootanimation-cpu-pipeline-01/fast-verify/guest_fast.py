"""Build a clean #33 reproduction with the full-ZIP SHA256 provider from trial-01 in QEMU only."""
from argparse import ArgumentParser
from contextlib import ExitStack
from copy import deepcopy
from hashlib import sha256
import json
import os
from pathlib import Path
import sys
from unittest.mock import patch

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent))
import guest as g
from guest import base, pinned, require
from start_times import CANDIDATE as NEW, FAST_ELF, GUEST as OLD, RUN33, CHECK

PROOF='69857dbfc4732891d78dbf139141948d63a06fdab90e033716ee364b266d73bd'
BUILD='0c41d3109d6408c0ca40b04acd372ac3bd99dc7c78859864665b2e752d787944'
SOURCE='be76929bd309a5d426a2aa2754ef2785d4dad5e4403db3c1c0ce6f9c71bb69a7'
VALIDATOR='799b1f58d81d73c761974eae06249b34a6d3de2649b381a5d2405265facf7183'
PIE=HERE/'trial-01/bootanimation'
OVERLAY=HERE/'overlay/image-01'

def reference():
    pinned(g.HERE/'guest.py',SOURCE)
    pinned(g.HERE/'guest-check/verify_cpu.py',VALIDATOR)
    check=json.loads(pinned(OLD/'cpu-guest-check.json',CHECK))
    control=json.loads(pinned(OLD/'prepared.json',check['prepared_sha256']))
    result=json.loads(pinned(OLD/'run.json',RUN33))
    require(result['passed'] and result['block_inventory_checked_before_cpu_start'] and
            result['attached_block_drives']==0 and result['rgb_verification']['correlated_exact_count']>=10
            and result['initrd_sha256']==check['initrd_sha256'] and check['vm_only'] and
            result['console_sha256']==base.digest(OLD/'guest-console.log'),'Invalid earlier guest')
    build=json.loads(pinned(PIE.parent/'build.json',BUILD))
    binary=pinned(PIE,FAST_ELF)
    info=json.loads(pinned(OVERLAY/'verification.json',PROOF))
    change=info['comparison_to_vm33']
    require(change['verified'] and change['run_sha256']==RUN33 and change['seal_sha256']==CHECK
            and change['receipt_sha256']==check['receipt_sha256'] and change['changed']==['bootanimation']
            and not change['added'] and not change['removed'] and change['added_dependencies']==['libcrypto.so']
            and info['provider_check']['verified'] and build['vm33_prepared_sha256']==result['prepared_sha256']
            and build['zip_sha256']==result['rgb_verification']['zip_sha256']
            and b'SHA256\x00' in binary and b'bloodrose_virt\x00' in binary,'Unexpected CPU player')
    require({k for k,v in info['volumes'].items() if control['volumes'][k]!=v}=={'private-graphics'}
            and set(control['volumes'])==set(info['volumes']),'Changed non-private volume')
    return control,info

def paired(control,info):
    a=deepcopy(control)
    b=g.verify(NEW)
    a.update(bundle_bytes=info['bundle_bytes'],bundle_sha256=info['bundle_sha256'],volumes=info['volumes'],
             elf_sha256=base.digest(NEW/'runtime-init'),elf_bytes=(NEW/'runtime-init').stat().st_size)
    require(a==b and b['physical_recovery_packaged'] is False,'Prepared guest differs from #33')
    seal=json.loads((NEW/'cpu-guest-check.json').read_bytes())
    require(seal==g.seal(NEW) and seal['bootanimation_sha256']==FAST_ELF and
            seal['receipt_sha256']==PROOF,'Guest seal differs')
    for name in ('runtime-panel.dtb','source/'+g.HEADER,'source/'+g.LAYOUT):
        require(base.digest(NEW/name)==base.digest(OLD/name),'Unexpected guest change: '+name)

def main():
    cli=ArgumentParser(description=__doc__,allow_abbrev=False)
    cli.add_argument('action',choices=['prepare','verify','run'])
    cli.add_argument('--seal')
    args=cli.parse_args()
    require('microsoft' in os.uname().release.lower() and os.geteuid()==0 and
            os.readlink('/proc/self/ns/mnt')!=os.readlink('/proc/1/ns/mnt') and
            NEW.parent==g.RAM and NEW.resolve()==NEW and NEW.exists()==(args.action!='prepare')
            and not any((NEW/k).exists() for k in ['run.json','live-paths.json','guest-console.log','cpu_runner.py']),
            'Use an isolated private namespace and an unlaunched VM 36')
    control,info=reference()
    with ExitStack() as ctx:
        for k,v in dict(OVERLAY=OVERLAY,PIN=PROOF,PIE=PIE,NATIVE=FAST_ELF).items():
            ctx.enter_context(patch.object(g,k,v))
        ctx.enter_context(patch.object(base,'with_callback_writer',g.private))
        if args.action=='prepare':
            g.prepare(NEW)
        paired(control,info)
        pin=base.digest(NEW/'cpu-guest-check.json')
        print('Verified VM 36; seal',pin,flush=True)
        if args.action=='run':
            require(args.seal==pin,'Specify guest seal')
            g.start(NEW,args.seal)

if __name__=='__main__':
    main()
