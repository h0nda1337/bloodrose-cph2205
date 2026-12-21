"""Offline inspection of Motorola Android 14 audio requirements, VM #38."""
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
SYS = Path('/opt/bloodrose/erofs-vndk31-01/tree-vndk31/system')
VM = ROOT/'recovery-volume-bundle-01/handoff/ram14/framework-advance-01/candidate-38-ram-netd'
sys.path.insert(0,str(ROOT/'android-cpu-groups-01'))
from profiles import decode


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def pinned(path, expected):
    blob = path.read_bytes()
    require(sha256(blob).hexdigest() == expected, str(path))
    return blob


INVENTORY = json.loads(pinned(ROOT/'erofs-vndk31-tar-03/candidate-inventory.json',
                              '3a7c63d0e134d52273ff7659006c8a630921904ae28df8ed7933f74ce40f3885'))['entries']
INPUTS = {}


def donor(name):
    pin = INVENTORY['system/'+name]['sha256']
    INPUTS[name] = pin
    return pinned(SYS/name, pin)


def classes(name, member, names):
    with ZipFile(BytesIO(donor('framework/'+name))) as jar:
        dex = jar.read(member)
    fd = os.memfd_create('audio-profile.dex')
    try:
        require(os.write(fd,dex)==len(dex),'Incomplete DEX')
        with TemporaryDirectory(dir=HERE) as tmp:
            subprocess.run(['baksmali','disassemble','-j','1','--classes',','.join('L'+n+';' for n in names),
                            '-o',tmp,'/proc/self/fd/'+str(fd)],pass_fds=(fd,),check=True,capture_output=True,
                           env=dict(os.environ,JAVA_TOOL_OPTIONS='-XX:+PerfDisableSharedMem'))
            data = {f.stem:f.read_text() for f in Path(tmp).rglob('*.smali')}
            require(len(data)==len(names), 'Unexpected DEX selection')
            return data
    finally:
        os.close(fd)


def ordered(text,*tokens):
    offset = 0
    for token in tokens:
        offset = text.index(token, offset) + len(token)


def dex_paths():
    src = classes('services.jar','classes.dex',['com/android/server/'+s for s in
                  ['SystemServer','audio/AudioService$Lifecycle','audio/AudioService',
                   'audio/AudioDeviceBroker','audio/AudioDeviceInventory']])
    server = src['SystemServer']
    arc = server.index('"org.chromium.arc"')
    start = server.index('"StartAudioService"')
    end = server.index('"StartSoundTriggerMiddlewareService"', start)
    ordered(server[arc:start], '->hasSystemFeature(', 'move-result v7')
    # The register holding the ARC feature survives to the branch.
    rest = server[server.index('move-result v7',arc)+len('move-result v7'):start]
    require(not re.search(r'\bv7\b',rest),'Unexpected change to ARC feature register')
    ordered(server[start:end],'.line 2375','if-nez v7, :cond_9e7','.line 2377',
            'Lcom/android/server/audio/AudioService$Lifecycle;', '->startService(Ljava/lang/Class;)',
            ':cond_9e7\n','0x1040236','->getString(I)','"$Lifecycle"','->startService(Ljava/lang/String;)')
    require('SystemProperties;' not in server[start:end], 'Unexpected property check at StartAudioService')
    ordered(src['AudioService$Lifecycle'],'.line 959','Lcom/android/server/audio/AudioService;-><init>')
    ordered(src['AudioService'],'.line 1052','Lcom/android/server/audio/AudioDeviceBroker;-><init>')
    ordered(src['AudioDeviceBroker'],'.line 172','Lcom/android/server/audio/AudioDeviceInventory;-><init>')
    ordered(src['AudioDeviceInventory'],'.line 280','AudioProductStrategy;->getAudioProductStrategies()',
            'persist.bluetooth.enable_dual_mode_audio')
    product = classes('framework.jar','classes2.dex',['android/media/audiopolicy/AudioProductStrategy'])
    ordered(product['AudioProductStrategy'], '.line 77','->initializeAudioProductStrategies()',
            '.line 189','->native_list_audio_product_strategies(')
    return dict(feature='org.chromium.arc', other_branch='AudioService$Lifecycle',
                policy_query='native_list_audio_product_strategies', system_server_java_line=2377)


def resources():
    name = 'framework/framework-res.apk'
    donor(name)
    dump = subprocess.check_output(['aapt2','dump','resources',SYS/name], text=True)
    key = '0x01040236 string/config_deviceSpecificAudioService'
    require(re.search(re.escape(key)+r'\s+\(\) ""',dump), 'Unexpected base audio service resource')
    return dict(resource=key, default_value='', scope='Base resource only')


def native():
    rt = donor('lib64/libandroid_runtime.so')
    require(b'native_list_audio_product_strategies\0' in rt and
            b'_ZN7android11AudioSystem26listAudioProductStrategies' in rt,'JNI linkage')
    name = 'lib64/libaudioclient.so'
    blob = donor(name)
    require(blob[0x28907:].startswith(b'media.audio_policy\0') and
            blob[0x28fa6:].startswith(b'AudioPolicyService not published, waiting...\0'), 'Policy client strings')
    def dis(lo,hi):
        return subprocess.check_output(['aarch64-linux-gnu-objdump','-Cd','--start-address='+hex(lo),
                                        '--stop-address='+hex(hi),SYS/name],text=True)
    ordered(dis(0xd88a0,0xd88a4),'AudioSystem::listAudioProductStrategies(', '\tb\t90180 ')
    ordered(dis(0x90180,0x901c0),'901b0:', 'AudioSystem::get_audio_policy_service()@plt')
    ordered(dis(0xd8624,0xd8628),'AudioSystem::get_audio_policy_service()', '\tb\t795b0 ')
    ordered(dis(0x795b0,0x79710),'defaultServiceManager()@plt','x20, 28000','x20, x20, #0x907',
            'x22, 28000','x22, x22, #0xfa6','79644:', 'x1, x20','String16::String16(char const*)@plt',
            '796ec:', 'cbnz','x23, 79728','__android_log_print@plt', 'w0, #0xa120','w0, #0x7, lsl #16',
            'usleep@plt','\tb\t79644 ')
    require(b'ro.audio.silent is ignored since no output device is set' in donor('lib64/libaudioflinger.so'),
            'AudioFlinger silent mode string')
    require(all(name in donor('bin/audioserver') for name in (b'media.audio_policy\0',b'media.audio_flinger\0')),
            'Expected audio services')
    require(b'service audioserver /system/bin/audioserver' in donor('etc/init/audioserver.rc'),
            'Original audioserver declaration')
    return dict(binder='media.audio_policy', retry_sleep_us=0x7a120, retries_in_client=True)


def evidence():
    assets = decode(pinned(VM/'source/handoff/bootstrap_assets.generated.h',
                           '778637b8389a154d9237b8a7fdfcc86fff01a22946b3e1dad2bd2c33d7834cd5'))
    rc = b'\n'.join(v for k,v in assets.items() if k.endswith('.rc'))
    require(b'setprop persist.sys.bootanim.play_sound false' in rc and b'audioserver' not in rc,
            'Unexpected VM audio selection')
    log = VM/'guest-console.log'
    if not log.is_file():
        log = Path(json.loads((VM/'live-paths.json').read_bytes())['linux_console_path'])
        require(re.fullmatch(r'/tmp/br-ram14-runtime-[a-z0-9_-]+/guest-console.log',str(log)) and
                log.resolve()==log, 'Unexpected live path')
    lines = log.read_text(errors='replace').splitlines()
    items = ('WATCHDOG KILLING SYSTEM PROCESS','AudioProductStrategy.native_list_audio_product_strategies',
             'AudioProductStrategy.java:189','AudioProductStrategy.java:77','AudioDeviceInventory.java:280',
             'AudioDeviceBroker.java:172','AudioService.java:1052','AudioService.java:959')
    found = {x:next(i for i,line in enumerate(lines,1) if x in line) for x in items}
    require(list(found.values())==sorted(found.values()) and max(found.values())-min(found.values()) < 40,
            'Unexpected watchdog trace')
    return found


if __name__=='__main__':
    print(json.dumps(dict(scope='Offline donor framework and original VM38 evidence only',
                          watchdog=evidence(), java=dex_paths(), native=native(), resource=resources(),
                          input_sha256=INPUTS),indent=2))
