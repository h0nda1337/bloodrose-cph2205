"""Read the pinned Motorola ART selector and #34 bootstrap without running Android."""
from argparse import ArgumentParser
import ctypes as c
from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from tempfile import TemporaryDirectory
from zipfile import ZipFile

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
SYSTEM = Path('/opt/bloodrose/erofs-vndk31-01/tree-vndk31/system')
VM = ROOT/'recovery-volume-bundle-01/handoff/ram14/framework-advance-01'
sys.path[:0] = [str(ROOT/'android-cpu-groups-01'), str(VM.parents[1]/'transition')]
from profiles import decode
from audit_transition import POLICY, POLICY_SHA, AccessDecision, bind


def require(ok, why):
    if not ok:
        raise ValueError(why)


def checked(data, pin):
    require(sha256(data).hexdigest() == pin, 'Expected SHA-256 '+pin)
    return data


def read_art_dex():
    apex = SYSTEM/'apex/com.google.android.art.apex'
    checked(apex.read_bytes(), '03e8b16508a37b360d567eead4d3befdcaab2815a14f126f158280b5b742baf2')
    fd = os.memfd_create('read_art')
    try:
        with ZipFile(apex) as archive:
            data = archive.read('apex_payload.img')
        require(os.write(fd, data)==len(data), 'Incomplete APEX')
        jar = subprocess.check_output(['debugfs','-R','cat /javalib/service-art.jar',
            f'/proc/self/fd/{fd}'],pass_fds=(fd,),stderr=subprocess.PIPE)
    finally:
        os.close(fd)
    checked(jar, 'a2ff8fae32fa2c76ef888a390fefb5af2cb48e77dc4b1cd08aa95e14824d8528')
    with ZipFile(BytesIO(jar)) as archive:
        return checked(archive.read('classes.dex'),
                       'b466a7e38cbb25fbae9d73211b9db0b8c539aeeac2b7621764abc17abd9bc72d')


def disassemble(dex, package, classes):
    # Temporary selected classes live only inside this analysis directory.
    fd = os.memfd_create('inspection.dex')
    try:
        require(os.write(fd,dex)==len(dex), 'Incomplete DEX')
        with TemporaryDirectory(dir=HERE) as temp:
            names = ','.join(f'Lcom/android/server/{package}/{cls};' for cls in classes)
            subprocess.run(['baksmali','disassemble','-j','1','--classes',names,'-o',temp,
                            f'/proc/self/fd/{fd}'],check=True,capture_output=True,pass_fds=(fd,),
                           env=dict(os.environ,JAVA_TOOL_OPTIONS='-XX:+PerfDisableSharedMem'))
            return {file.stem:file.read_text().splitlines() for file in Path(temp).rglob('*.smali')}
    finally:
        os.close(fd)


def probes():
    art = read_art_dex()
    svc = checked((SYSTEM/'framework/services.jar').read_bytes(),
                  'cf663a013340990c0dfae46923fbdae45c84ddefb3f4c9657f704695964f3b58')
    with ZipFile(BytesIO(svc)) as archive:
        dex2 = checked(archive.read('classes2.dex'),
                       'faf780dda50b9e8fe46008081e172c2526455b8d9dd38d85a60bc99b0fa9a2d4')
        callbacks = [n for n in archive.namelist() if n.endswith('.dex')
                     and b'setBatchDexoptStartCallback' in archive.read(n)]
    classes = disassemble(dex2,'pm',['DexOptHelper','dex/DexoptOptions','PackageManagerServiceCompilerMapping'])
    classes.update(disassemble(art,'art',['ArtManagerLocal','model/DexoptParams$Builder','ReasonMapping',
                                         'Utils','Dexopter']))
    result = {}
    def trace(name, method, *markers):
        src = classes[name]
        start, = [i for i,s in enumerate(src) if s.startswith('.method ') and ' '+method+'(' in s]
        end = src.index('.end method', start)
        cursor, hits = start, []
        for token in markers:
            cursor = next(j for j in range(cursor+1,end) if token in src[j])
            hits.append(cursor+1)
        result[name+'.'+method] = hits
    trace('DexOptHelper','useArtService','"dalvik.vm.useartservice"', 'const/4 v1, 0x0', '->getBoolean(')
    trace('DexOptHelper','performPackageDexOptUpgradeIfNeeded','->isFirstBoot(', 'const/4 v2, 0x0',
          'move v0, v2', '->isDeviceUpgrading(', '->hasBcpApexesChanged(', '->useArtService(',
          '->convertToArtServiceDexoptReason(', '->onBoot(')
    trace('DexoptOptions','convertToArtServiceDexoptReason',':pswitch_52','"first-boot"',
          '.packed-switch 0x0',':pswitch_52')
    trace('ArtManagerLocal','onBoot','->dexoptPackages(')
    trace('ArtManagerLocal','dexoptPackages','DexoptParams$Builder;-><init>(', 'DexoptParams$Builder;->build(',
          '->getBatchDexoptStartCallback(', '->getConcurrencyForReason(', 'DexoptHelper;->dexopt(')
    trace('DexoptParams$Builder','build','->getCompilerFilterForReason(', '->isValidArtServiceCompilerFilter(')
    trace('ReasonMapping','getCompilerFilterForReason','"pm.dexopt."','SystemProperties;->get(',
          '->isValidArtServiceCompilerFilter(', 'return-object v0')
    trace('Utils','isValidArtServiceCompilerFilter','"skip"', '->equals(', 'const/4 p0, 0x1',
          'return p0', '->isValidCompilerFilter(')
    trace('Dexopter','adjustCompilerFilter','->isSystemUiPackage(', '->getSystemUiCompilerFilter(',
          '->isLauncherPackage(', '"speed-profile"', '->isVmSafeMode(', '->isDebuggable(',
          '->isUseEmbeddedDex(', '->getSafeModeCompilerFilter(')
    trace('Dexopter','getSystemUiCompilerFilter','"dalvik.vm.systemuicompilerfilter"')
    trace('Dexopter','dexopt',':goto_17', '->getCompilerFilter(', '->adjustCompilerFilter(', '"skip"',
          '->equals(', 'if-eqz v1, :cond_40','goto :goto_17',':cond_40','->needsToBeShared(')
    return dict(services_dex2_sha256=sha256(dex2).hexdigest(), service_art_dex_sha256=sha256(art).hexdigest(),
                method_marker_lines=result, services_dex_with_batch_setter_name=callbacks)


def policy():
    checked(POLICY.read_bytes(),POLICY_SHA)
    lib, libc = c.CDLL('libsepol.so.2'), c.CDLL('libc.so.6')
    load = bind(lib,'sepol_set_policydb_from_file',[c.c_void_p],c.c_int)
    fp = bind(libc,'fopen',[c.c_char_p,c.c_char_p],c.c_void_p)(bytes(POLICY),b'rb')
    require(fp, 'Offline policy missing')
    try:
        require(load(fp)==0, 'Failed to parse offline policy')
    finally:
        bind(libc,'fclose',[c.c_void_p],c.c_int)(fp)
    ctx = bind(lib,'sepol_context_to_sid',[c.c_char_p,c.c_size_t,c.POINTER(c.c_uint32)],c.c_int)
    cls = bind(lib,'sepol_string_to_security_class',[c.c_char_p,c.POINTER(c.c_uint16)],c.c_int)
    bit = bind(lib,'sepol_string_to_av_perm',[c.c_uint16,c.c_char_p,c.POINTER(c.c_uint32)],c.c_int)
    calc = bind(lib,'sepol_compute_av',[c.c_uint32,c.c_uint32,c.c_uint16,c.c_uint32,
                                      c.POINTER(AccessDecision)],c.c_int)
    def sid(name):
        val = c.c_uint32()
        require(ctx(name,len(name)+1,c.byref(val))==0 and val.value, 'Unknown context')
        return val.value
    target = sid(b'u:object_r:exported_pm_prop:s0')
    result = {}
    for domain,kind,perm in [('vendor_init','property_service','set'),('init','property_service','set'),
                             ('system_server','file','read')]:
        typ, mask, answer = c.c_uint16(), c.c_uint32(), AccessDecision()
        source = sid(f'u:r:{domain}:s0'.encode())
        require(cls(kind.encode(),c.byref(typ))==0 and bit(typ,perm.encode(),c.byref(mask))==0 and
                calc(source,target,typ,mask,c.byref(answer))==0,'Cannot resolve access vector')
        result[f'{domain} {kind} {perm}'] = bool(mask.value & answer.allowed)
    return dict(policy_sha256=POLICY_SHA, exported_pm_prop=result)


def properties():
    props = checked((SYSTEM/'build.prop').read_bytes(),
                    'a2fe39df4fabf8b3ff7bfa30797fdd57d76aa7930c0641d1942f9957fbf9b071')
    context = checked((SYSTEM/'etc/selinux/plat_property_contexts').read_bytes(),
                      '3d24eb8827bb21ce6dc3df7820a89267c0357f5ebdda54e9ed3f4e24feaf721c')
    require(re.search(rb'(?m)^pm\.dexopt\.first-boot\s+u:object_r:exported_pm_prop:s0 exact string$',context),
            'Unexpected platform property type')
    vm = VM/'candidate-34-ram-long'
    assets = decode(checked((vm/'source/handoff/bootstrap_assets.generated.h').read_bytes(),
                    '947ca3c9d3ebbd9e86c734ce4ebaf2aa23175b802b524a86e31ef8c0799f3372'))
    require(b'pm.dexopt' not in assets['vendor/etc/selinux/vendor_property_contexts'] and
            b'on early-init && property:ro.boot.hardware=bloodrose_virt' in assets['bloodrose/init.rc'],
            'Changed guest assets')
    def select(raw):
        require(b'import ' not in raw, 'Unreviewed property import')
        return dict(row.split('=',1) for row in raw.decode().splitlines() if row.startswith(
            ('pm.dexopt.first-boot=', 'dalvik.vm.useartservice=', 'dalvik.vm.systemuicompilerfilter=')))
    partitions = {'system':select(props), 'vendor':select(assets['vendor/build.prop'])}
    # Plain inline extents from dump.erofs -e --path=/etc/build.prop. Pin the bytes we actually read.
    for image,start,n,pin in [
        ('product',76613168,2460,'c18f386de92771d8582078e3af722755f332b8053efb3b405a29211335fea7ee'),
        ('system_ext',111917072,1978,'212baf4edb4583bd1096eb00b33dd37165b6b289d05a265b54a9a67112996f3c')]:
        with (ROOT/'donor'/f'{image}_a.img').open('rb') as f:
            f.seek(start)
            partitions[image] = select(checked(f.read(n),pin))
    init = SYSTEM/'bin/init'
    binary = checked(init.read_bytes(), '3b15692327ce9e30c7556ed3aeea67612dd53938bd27dd4b08c6949e34fdb64e')
    raw = subprocess.check_output(['aarch64-linux-gnu-objdump','--no-show-raw-insn','-d',
        '--start-address=0x14db80','--stop-address=0x14de18',str(init)]).decode()
    order = []
    for pc,rel in [('14db84',0x20174),('14dc54',0x1b021),('14dc8c',0x1cae5)]:
        require(re.search(r'\b'+pc+r':\s+add\s+x0, x0, '+hex(rel%4096).replace('0x','#0x'),raw),
                'Changed property path reference')
        order.append(binary[rel:].split(b'\0',1)[0].decode())
    require(order == ['/system/build.prop','/vendor/default.prop','/vendor/build.prop']
            and b'Overriding previous property' in binary,'Unexpected property loader')
    log = checked((VM/'candidate-32-ram-fstab/guest-console.log').read_bytes(),
                  '2e956b20aee9a340664670dce477528d74d40852b95ce43cd6d065367f06fae7')
    return dict(guest_34_properties=partitions, init_direct_references_in_order=order,
                guest_32_observed_first_boot_verify_commands=sum(
                    b'Running dex2oat:' in s and b'--compiler-filter=verify' in s and
                    b'--compilation-reason=first-boot' in s for s in log.splitlines()))


if __name__ == '__main__':
    cli = ArgumentParser()
    cli.add_argument('--output',type=Path)
    name = cli.parse_args().output
    result = dict(scope='Offline analysis of pinned files. No guest launch or property changes.',
                  **properties(), **policy(), **probes())
    encoded = json.dumps(result,indent=2)+'\n'
    if name:
        require(name.resolve().parent==HERE and name.suffix=='.json','Use a fresh local JSON filename')
        with name.open('x') as f:
            f.write(encoded)
    print(encoded,end='')
