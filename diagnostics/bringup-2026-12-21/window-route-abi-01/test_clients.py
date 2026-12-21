"""Verify receipt, client code, exact guest mount semantics and AIDL correspondence. No devices."""
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
import os, json, subprocess, sys
from build_clients import OUTPUT, BASE, BASE_SHA, EXPECTED, hash_file, readonly_erofs
from client_route import (ROOT, SYSTEM, SYSTEM_SHA, SERVER, WRITER, COPIES, CLIENT_FILES, CLIENT, NAMES,
                          layout, adapt, need, sha, mapped, verify_method_ranges)
from proxy_ids import inspect_proxy
import route_volume as route

import re
def thumb(path):
    out=subprocess.check_output(['llvm-objdump-19','-dC','--triple=thumbv7-linux-android',
                      '--no-show-raw-insn',path],text=True)
    regs={}
    for m in re.finditer(r"^\w+ <android::gui::BpSurfaceComposer::(\w+)\(.*?>:\n(.*?)(?:\n\n|\Z)",out,re.M|re.S):
        name=m[1]
        if name=='BpSurfaceComposer': continue
        lines=m[2].splitlines()
        ids=[]
        for i,row in enumerate(lines):
            w=re.match(r'\s*(\w+):\s+movs?\s+r1, #0x([a-f0-9]+)',row)
            if w and 1<=int(w[2],16)<=61 and any(re.search(r'\sblx\s+r\d+',x) for x in lines[i+1:i+5]):
                ids.append((int(w[2],16),w[1]))
        if len(ids)==2:
            # For oneway calls Thumb first spills the flags through r1 before loading the ID.
            need(name in ('notifyPowerBoost','setGlobalShadowSettings') and ids[0][0]==1 and
                 int(ids[1][1],16)==int(ids[0][1],16)+4, 'Unexpected transaction flags')
            ids=ids[1:]
        need(len(ids)==1 and ids[0][0] not in regs, 'Missing or duplicated Thumb code for '+name)
        regs[ids[0][0]]=name
    return regs

def arm64(path):
    return {i:v[0] for i,v in inspect_proxy(path).items()}

def denied(fn,*values):
    try:
        fn(*values)
    except ValueError:
        return
    raise AssertionError('Accepted an invalid fixture')

def mount_point(path):
    mount=next(r for r in Path('/proc/self/mountinfo').read_text().splitlines() if r.split()[4]==str(path))
    flags=set(mount.split()[5].split(','))
    need({'ro','nodev','noexec','nosuid'} <= flags and ' - erofs ' in mount,'Offline bind flags')

@contextmanager
def read_only_client(src, dst):
    need(src.resolve(strict=True)==src and dst.resolve(strict=True)==dst and src.is_file() and dst.is_file(),
         'Unexpected source or target')
    subprocess.run(['mount','--bind',src,dst],check=True)
    try:
        subprocess.run(['mount','-o','remount,bind,ro,nodev,noexec,nosuid',dst],check=True)
        need(os.path.samefile(src,dst),'Unexpected mounted file')
        mount_point(dst)
        yield
    finally:
        subprocess.run(['umount',dst],check=True)

def run():
    need(os.geteuid()==0 and os.readlink('/proc/self/ns/mnt')!=os.readlink('/proc/1/ns/mnt'),
         'Private mount namespace required')
    proof=json.loads(route.pin(OUTPUT/'verification.json',route.PROOF))
    image=OUTPUT/BASE.name
    need(hash_file(BASE)==BASE_SHA and hash_file(image)==route.NEW and hash_file(SYSTEM)==SYSTEM_SHA and
         proof['system_sha256']==SYSTEM_SHA and proof['image_sha256']==route.NEW and
         proof['image_bytes']==image.stat().st_size==route.SIZE,'Asset identity')
    denied(mapped,0)
    denied(mapped,62)
    denied(layout,b'')
    verified={}
    with TemporaryDirectory(prefix='br-route-test-') as tmp, readonly_erofs(BASE,Path(tmp)/'before') as before, \
         readonly_erofs(image,Path(tmp)/'after') as after, readonly_erofs(SYSTEM,Path(tmp)/'sys') as system:
        old_files={p.relative_to(before) for p in before.rglob('*') if p.is_file()}
        new_files={p.relative_to(after) for p in after.rglob('*') if p.is_file()}
        need(old_files|set(map(Path,COPIES.values()))==new_files and len(new_files)==len(old_files)+2,'Unexpected files')
        for name in old_files:
            need((before/name).read_bytes()==(after/name).read_bytes(),'Existing content drift')
        sf=after/'surfaceflinger'
        need(hash_file(sf)==SERVER and hash_file(after/'hw/bloodrose-libgui.so')==WRITER,'Server drift')
        server=arm64(sf)
        need(len(server)==60 and server=={int(k):v for k,v in proof['server_methods'].items()},'ISurfaceComposer')
        for bits, readmap in ((32,thumb),(64,arm64)):
            role=after/COPIES[bits]
            target=system/CLIENT_FILES[bits]
            original=target.read_bytes()
            old=readmap(target)
            need(len(old)==61 and old[48]==NAMES[0] and old[59]=='addWindowInfosListener'
                 and old[60]=='removeWindowInfosListener' and server[59]=='removeWindowInfosListener',
                 'Unable to demonstrate the control mismatch')
            need(sha(original)==CLIENT[bits] and hash_file(role)==EXPECTED[bits],'Unexpected client')
            denied(adapt,original[:-1],bits)
            denied(adapt,original,96-bits)
            denied(adapt,role.read_bytes(),bits)
            reconstructed, changes=adapt(original,bits)
            need(reconstructed==role.read_bytes() and proof['changes'][COPIES[bits]]==changes,'Rerun changed')
            with read_only_client(role,target):
                verify_method_ranges(target,bits)
                client=readmap(target)
                need(client=={**server, 61:NAMES[0]} and len(set(client.values()))==61 and
                     client=={mapped(code):method for code,method in old.items()},'Wrong binding')
                need(os.getxattr(target,'security.selinux')==b'u:object_r:system_lib_file:s0' and
                     target.stat().st_mode==0o100644,'Unexpected attribute')
                verified[str(bits)]=dict(client_sha256=hash_file(target),server_matches=60,
                    unimplemented_vendor_method=client[61],changed_operands=len(changes),
                    changed_bytes=sum(x!=y for x,y in zip(original,reconstructed,strict=True)),
                    window_register=58,window_unregister=59,temporary_readonly_bind=True)
            need(target.read_bytes()==original,'Changed original client')
    for launch in ['physical-ui-route-31b','physical-ui-route-31c']:
        src=ROOT/launch/'launcher-01/source/handoff/layout.h'
        if launch.endswith('b'):
            previous=src.read_bytes()
        else:
            need(layout(previous)==src.read_bytes(),'Physical layout')
            denied(layout,src.read_bytes())
    return dict(verified=True,host='WSL isolated mounts, target binaries not executed',physical_execution=False,
                server_sha256=SERVER,private_image_sha256=route.NEW,clients=verified,originals_preserved=True)

if __name__=='__main__':
    result=run()
    print(json.dumps(result,ensure_ascii=False))
    if sys.argv[1:]==['--save']:
        out=Path(__file__).resolve().parent/'route-readback.json'
        if out.exists():
            need(json.loads(out.read_bytes())==result,'Result changed')
        else:
            with out.open('xb') as fd:
                fd.write((json.dumps(result,indent=2)+'\n').encode())
