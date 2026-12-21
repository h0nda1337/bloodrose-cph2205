"""Build a local, read-only private-graphics volume. No device or network access."""
from pathlib import Path
import json, os, shutil, subprocess, sys
from tempfile import TemporaryDirectory
from client_route import (ROOT, SYSTEM, SYSTEM_SHA, SERVER, WRITER, CLIENT, CLIENT_FILES, COPIES,
                          need, sha, server_check, verify_method_ranges, adapt)
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT/'software-hwc-cuttlefish-01'))
from build_vendor_overlay import hash_file, load_tool, readonly_erofs

BASE = ROOT/'software-egl-cuttlefish-01/surfaceflinger-private-callback-compat-01/surfaceflinger-private-libgui.erofs.img'
BASE_SHA = '137ca3ec388eddfb79d275bcc399f160dc71881fd113c34666bb3c285e6c9b99'
WRITER_PATH = 'hw/bloodrose-libgui.so'
EXPECTED = {32:'5a2ef9ed085fd9015e2470e946abb1b2ee44edd3548c4f8e411b3da0fa6c796c',
            64:'ec1f6ac10a471a4609eefbeef5061056158234466ac043727e28cdcefcdc1c53'}
OUTPUT = HERE/'private-01'

def package():
    need(os.geteuid()==0 and os.readlink('/proc/self/ns/mnt')!=os.readlink('/proc/1/ns/mnt'),
         'Private mount namespace required')
    need(hash_file(BASE)==BASE_SHA and hash_file(SYSTEM)==SYSTEM_SHA, 'Parent volumes')
    inventory = load_tool('inventory_erofs')
    writer = load_tool('rebuild_erofs_vndk31_tar')
    with TemporaryDirectory(prefix='bloodrose-client-route-') as temp:
        work = Path(temp)
        image = work/BASE.name
        pax = work/'input.tar'
        with readonly_erofs(BASE,work/'private') as old, readonly_erofs(SYSTEM,work/'system') as system:
            expected = inventory.inventory(old)
            entries = expected['entries']
            need(expected['complete'] and entries['surfaceflinger']['sha256']==SERVER and
                 entries[WRITER_PATH]['sha256']==WRITER, 'Unexpected private contents')
            server = server_check(old/'surfaceflinger', old/WRITER_PATH, system/CLIENT_FILES[64])
            changes = {}
            for bits, name in COPIES.items():
                source = system/CLIENT_FILES[bits]
                verify_method_ranges(source,bits)
                raw = source.read_bytes()
                data, changes[name] = adapt(raw,bits)
                need(len(raw)==len(data) and sha(raw)==CLIENT[bits] and sha(data)==EXPECTED[bits] and name not in entries,
                     'Non-reproducible adaptation')
                (work/name).write_bytes(data)
                verify_method_ranges(work/name,bits)
                s = source.stat()
                need(s.st_uid==s.st_gid==0 and s.st_mode==0o100644 and s.st_nlink==1 and
                     sorted(os.listxattr(source))==['security.selinux'] and
                     os.getxattr(source,'security.selinux')==os.getxattr(old/WRITER_PATH,'security.selinux') and
                     entries[WRITER_PATH]['selinux']=='u:object_r:system_lib_file:s0','Client metadata')
                entries[name] = entries[WRITER_PATH] | dict(size=len(data),sha256=sha(data),mtime_ns=s.st_mtime_ns)
            with pax.open('xb') as fd:
                writer.write_tar(fd,entries,lambda f:(work if f in changes else old)/f)
        subprocess.run(['mkfs.erofs','--tar=f','--preserve-mtime','-b4096','-zlz4hc,9','-C4096',
                        '-T1230768000','-U7eb08981-fe0f-58e4-880d-560ebb1506cb','-E^xattr-name-filter',
                        str(image),str(pax)],check=True,capture_output=True)
        subprocess.run(['fsck.erofs','--extract',str(image)],check=True)
        with readonly_erofs(image,work/'readback') as new:
            actual = inventory.inventory(new)
            for name in changes:
                need((new/name).read_bytes()==(work/name).read_bytes(),'Unexpected client readback')
        comparison = inventory.compare(expected,actual)
        need(comparison['verified'],f'EROFS readback differed: {comparison}')
        receipt = dict(verified=True,comparison=comparison,image=image.name,image_bytes=image.stat().st_size,
                       image_sha256=hash_file(image),baseline_sha256=BASE_SHA,system_sha256=SYSTEM_SHA,
                       unchanged_surfaceflinger_sha256=SERVER,unchanged_writer_sha256=WRITER,source_clients=CLIENT,
                       guest_only=True,server_methods=server,changes=changes,entries=actual['entries'])
        data = (json.dumps(receipt,indent=2,sort_keys=True)+'\n').encode()
        if OUTPUT.exists():
            need((OUTPUT/'verification.json').read_bytes()==data and hash_file(OUTPUT/image.name)==hash_file(image),
                 'Existing output differs')
        else:
            OUTPUT.mkdir()
            shutil.copyfile(image,OUTPUT/image.name)
            (OUTPUT/'verification.json').write_bytes(data)
        print('Private volume',receipt['image_sha256'],receipt['image_bytes'],'receipt',sha(data))

if __name__=='__main__':
    package()
