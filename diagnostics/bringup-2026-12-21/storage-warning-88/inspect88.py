"""Read Android 14 code paths from the sealed images. No extraction to disk of APK or JAR."""
from pathlib import Path
from hashlib import sha256
import ctypes
import io
import json
import mmap
import os
import re
import subprocess
import tempfile
import zipfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
GUEST = ROOT/'recovery-volume-bundle-01/handoff/ram14/framework-advance-01/candidate-88-ram-setup-palette-smp'
IMAGES = {
    'system-ext': (ROOT/'donor/system_ext_a.img', '95e1cf3958b65ebf0dd31289ce0387e465168431e68c20b0934247e4b04843fc'),
    'system': (ROOT/'erofs-vndk31-tar-03/system_a-vndk31-experimental.erofs.img',
               '728e0adc6a2b10c5ab9e3d15a7c1882da4349503cecfa13fe4b2bd5109d45113'),
}
SYSUI = '/priv-app/SystemUI/SystemUI.apk'
SERVICES = '/system/framework/services.jar'
FRAMEWORK = '/system/framework/framework.jar'


def check_images():
    expected = json.loads((GUEST/'prepared.json').read_bytes())['volumes']
    for name,(file,digest) in IMAGES.items():
        assert expected[name] == dict(sha256=digest,bytes=file.stat().st_size)
        assert file.resolve() == file
        h=sha256()
        with file.open('rb') as f:
            for block in iter(lambda: f.read(4*1024*1024),b''):
                h.update(block)
        assert h.hexdigest() == digest


def read_erofs(name):
    image = IMAGES['system-ext' if name == SYSUI else 'system'][0]
    layout = subprocess.check_output(['dump.erofs','-e','--path='+name,str(image)],text=True)
    size = int(re.search(r'^Size: (\d+)',layout,re.M)[1])
    assert 0 < size < 128*1024**2
    lib = ctypes.CDLL('liblz4.so.1')
    data = bytearray()
    with image.open('rb') as src, mmap.mmap(src.fileno(),0,access=mmap.ACCESS_READ) as f:
        for row in layout.splitlines():
            if '|' not in row or not re.match(r'^\s*\d+:',row):
                continue
            _,a,b,d,p,q,l=map(int,re.findall(r'\d+',row))
            assert a==len(data) and a+d==b and b<=size and p+l==q and q<=len(f)
            blob=f[p:q]
            if l==d:
                data+=blob
                continue
            compressed=blob.lstrip(b'\0')
            out=ctypes.create_string_buffer(d)
            n=lib.LZ4_decompress_safe_partial(compressed,out,len(compressed),d,d)
            if n!=d and d<l:
                data+=blob[:d]
                continue
            assert n==d,(d,n,row)
            data+=out.raw
    assert len(data)==size
    return data


def disassemble(dex, names):
    # baksmali's output is temporary and confined to this directory.
    with tempfile.TemporaryDirectory(prefix='.inspect-',dir=HERE) as tmp:
        fd=os.memfd_create('dex')
        try:
            assert os.write(fd,dex)==len(dex)
            subprocess.run(['baksmali','disassemble','--classes',','.join(names),'-o',tmp,
                            f'/proc/{os.getpid()}/fd/{fd}'],check=True)
        finally:
            os.close(fd)
        return {p.stem:p.read_text() for p in Path(tmp).rglob('*.smali')}


def extract(path, classes):
    raw=read_erofs(path)
    source=zipfile.ZipFile(io.BytesIO(raw))
    assert source.testzip() is None
    output={}
    for entry in source.namelist():
        if re.fullmatch(r'classes[0-9]*\.dex',entry):
            dex=source.read(entry)
            wanted=[c for c in classes if c.encode() in dex]
            if wanted:
                result=disassemble(dex,wanted)
                for name,code in result.items():
                    assert name not in output
                    output[name]=(entry,code)
    return sha256(raw).hexdigest(),output


MIB = 1024**2
LIMITS = dict(full=500*MIB, low=3000*MIB, trim_below=4500*MIB, trim_target=6000*MIB)
MONITOR = 'DeviceStorageMonitorService'
LOW = 'moto.action.DEVICE_STORAGE_LOW_TASK'
FULL = 'moto.action.DEVICE_STORAGE_FUll_TASK'
SERVICE_PIN = 'cf663a013340990c0dfae46923fbdae45c84ddefb3f4c9657f704695964f3b58'
SYSUI_PIN = 'd7648d5420d539350a7e48b1c8c8f04fafe39fe818d2ec97dbe51cb9ee93fe5c'
CONSOLE_PIN = 'b378a4cc820bac098dad23f421f8795f4b26da350c091384ff2edc8a8c424fad'


def classify(available):
    if not isinstance(available,int) or available < 0:
        raise ValueError('Expected nonnegative available bytes')
    level = 'FULL' if available <= LIMITS['full'] else 'LOW' if available <= LIMITS['low'] else 'NORMAL'
    return dict(level=level, requests_cache_reclamation=available < LIMITS['trim_below'])


def ordered(code, method, expected):
    rows=code.splitlines()
    starts=[i for i,line in enumerate(rows) if line.startswith('.method ') and ' '+method+'(' in line]
    assert len(starts)==1, method
    pos=starts[0]
    end=rows.index('.end method',pos)
    evidence=[]
    for step in expected:
        pos=next(i for i in range(pos+1,end) if step in rows[i])
        evidence.append(pos+1)
    return evidence


def check_services():
    digest, definitions=extract(SERVICES,['Lcom/android/server/storage/'+MONITOR+';'])
    entry, code=definitions[MONITOR]
    assert entry=='classes2.dex' and digest==SERVICE_PIN
    flow=ordered(code,'checkLow',[
        '->getWritablePrivateVolumes()', 'const/4 v4, 0x2', 'const/4 v5, 0x1', '->getPath()',
        '->getUsableSpace()',hex(LIMITS['trim_below'])+'L','cmp-long v0, v8, v10','if-gez v0, :cond_58',
        hex(LIMITS['trim_target'])+'L','->freeStorage(',':cond_58','->getUsableSpace()','move-result-wide v13',
        '->mForceLevel:I','if-eq v10, v11, :cond_77',':cond_77',hex(LIMITS['full']),
        'cmp-long v10, v13, v10','if-gtz v10, :cond_7f','goto :goto_9a',':cond_7f',
        hex(LIMITS['low'])+'L','cmp-long v4, v13, v10','if-gtz v4, :cond_8a','move v4, v5',
        ':cond_8a','->BOOT_IMAGE_STORAGE_REQUIREMENT:J','move v4, v8',':goto_9a','->updateBroadcasts('])
    assert '->getStorageLowBytes(' not in code[code.index('.method private checkLow()'):code.index('.method static dumpHelp')]
    return dict(image=SERVICES,sha256=digest,dex=entry,checkLow=flow,
        boot_reserve_250_mib=ordered(code,'<clinit>', ['MEBIBYTES','0xfa','->toBytes(','->BOOT_IMAGE_STORAGE_REQUIREMENT:J']),
        updateBroadcasts=ordered(code,'updateBroadcasts',['->getFsUuid()', 'DEVICE_STORAGE_LOW','smisEntering',
            '->need_task:Z','DEVICE_STORAGE_FULL','smisEntering','->need_task:Z','->setTriggerTask(']),
        setTriggerTask=ordered(code,'setTriggerTask',['->need_task:Z','->boot_complete:', '->setHandlerFullBraocast(',
            '->setHandlerlOWBraocast(', 'sys.boot_completed']),
        full=ordered(code,'setHandlerFullBraocast',['StorageWarningDialogReceiver',FULL,'->sendBroadcast(']),
        low=ordered(code,'setHandlerlOWBraocast',['StorageWarningDialogReceiver',LOW,'->sendBroadcast(']))


def check_systemui():
    names=['StorageWarningDialogReceiver','StorageWarningActivity']
    digest,defs=extract(SYSUI,['Lcom/android/systemui/storage/'+n+';' for n in names])
    assert digest==SYSUI_PIN and all(defs[n][0]=='classes.dex' for n in names)
    fd=os.memfd_create('resources')
    try:
        raw=read_erofs(SYSUI)
        assert sha256(raw).hexdigest()==digest and os.write(fd,raw)==len(raw)
        def dump(*args):
            return subprocess.check_output(['aapt2','dump',*args,f'/proc/{os.getpid()}/fd/{fd}']).decode()
        resources=dump('resources')
        for key,name,value in [('7f130272','confirm_message_full','500MB'),('7f130273','confirm_message_low','3GB')]:
            assert re.search('resource 0x'+key+' string/'+name+r'\n[^\n]*'+value, resources)
        layout=dump('xmltree','--file','res/layout/confirm_repeat.xml')
        assert 'text(0x0101014f)=@0x7f130273' in layout
    finally:
        os.close(fd)
    return dict(image=SYSUI,sha256=digest,dex='classes.dex',
        receiver=ordered(defs[names[0]][1],'onReceive',[LOW,FULL,'StorageWarningActivity;','->setAction(','->startActivity(']),
        activity=ordered(defs[names[1]][1],'onCreate',[FULL,'->isFullWarning:Z','0x7f0d006b','->inflate(',
            '0x104051c','->isFullWarning:Z','if-eqz v0, :cond_b8','0x7f130274','0x7f130272','->setText(']),
        low_resource='0x7f130273 (3GB)',full_resource='0x7f130272 (500MB)')


def evidence():
    raw=(GUEST/'guest-console.log').read_bytes()
    assert sha256(raw).hexdigest()==CONSOLE_PIN
    rows=raw.decode(errors='replace').splitlines()
    usage=[]
    for i,row in enumerate(rows,1):
        found=re.search(r'^tmpfs\s+(\d+)\s+(\d+)\s+(\d+)\s+\d+% /data/user/0\s*$',row)
        if found:
            total, used, available=map(int,found.groups())
            assert used+available==total==768*1024
            usage.append(dict(line=i,used_kib=used,available_kib=available,**classify(available*1024)))
    assert [u['available_kib'] for u in usage]==[758808,753464,751080]
    raw=(GUEST/'window-complete-300.ppm').read_bytes()
    shot=json.loads((GUEST/'window-complete-300.json').read_bytes())
    assert shot['ppm_sha256']==sha256(raw).hexdigest() and shot['trigger']=='complete'
    assert 'BLOODROSE_ANDROID_BOOT_COMPLETED' in rows[shot['line']-1]
    displayed=[i for i,line in enumerate(rows,1) if 'Displayed com.android.systemui/.storage.StorageWarningActivity' in line]
    assert displayed
    return dict(console_sha256=CONSOLE_PIN,usage=usage,displayed=displayed,complete=shot['line'],
                warning_frame_ppm_sha256=shot['ppm_sha256'],exact_motorola_action_logged=any(LOW in l or FULL in l for l in rows))


def main():
    if not __debug__:
        raise RuntimeError('Assertions are required')
    check_images()
    result=dict(source='VM88 frozen firmware and log, read-only',limits_bytes=LIMITS,
                guest=evidence(),services=check_services(),systemui=check_systemui())
    highest=max(s['used_kib'] for s in result['guest']['usage'])
    result['models_at_peak_sample']=[dict(tmpfs_mib=size,available_kib=size*1024-highest,
        **classify((size*1024-highest)*1024)) for size in (768,3072,4096,5120)]
    print(json.dumps(result,indent=2))


if __name__=='__main__':
    main()
