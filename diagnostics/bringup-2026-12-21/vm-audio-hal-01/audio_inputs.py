"""Resolve only the silent SDK34 HIDL 7.1 audio path against the Motorola Android 14 system."""
from collections import deque
from contextlib import ExitStack
import json,re,subprocess,sys
import xml.etree.ElementTree as ET
from local import *

sys.dont_write_bytecode=True
sys.path[:0]=[str(ROOT/p) for p in ['health-donor-01','drm-cadence-01']]
from build import apex_mount
from health_policy import POLICY, POLICY_SHA
from check_access import query

SERVICE='bin/hw/android.hardware.audio.service'
RC='etc/init/android.hardware.audio.service.rc'
VINTF='etc/vintf/manifest/android.hardware.audio@7.1-impl.ranchu.xml'
EFFECT_VINTF='etc/vintf/manifest/android.hardware.audio.effect@7.0.xml'
LEGACY='lib64/hw/android.hardware.audio.legacy@7.1-impl.ranchu.so'
DEVICES='lib64/hw/android.hardware.audio@7.1-impl.so'
PRIMARY='lib64/hw/audio.primary.default.so'
EFFECT='lib64/hw/android.hardware.audio.effect@7.0-impl.so'
POLICY_XML='etc/audio_policy_configuration.xml'
EFFECT_XML='etc/audio_effects.xml'
XML=[POLICY_XML,'etc/primary_audio_policy_configuration.xml','etc/audio_policy_volumes.xml',
     'etc/default_volume_tables.xml',EFFECT_XML]
SDK_PINS={SERVICE:'56a736f839b9e2f3da025c6678a8ef1a8ef995b36057be7f770ab532407d9eb1',
    LEGACY:'3ffafe142a98e9fb81528469713c231552963a7e3a1c6c2d29d08c4f1d1d96aa',
    PRIMARY:'069dc4d67dfdbe395eb434ec800f169050eff2b2bcd3496bc98042bbbe5870c2',
    EFFECT:'b825b87c07e24b3a1149b1a132207842cbbeb6ea3d60870ecfe6e4984f72457b',
    VINTF:'916b5370f6b5ee9c45496d3c8cb235dad1a2b19ba343f90c435cdbe580638f2c',
    POLICY_XML:'f13fe6a3386294705e5e87de2397fa94c1caca0c6f058346e83f9b9dff9d74b3'}
STUB_IMPORTS={'__cxa_finalize','strcmp','calloc','free','strdup','clock_gettime','usleep','__stack_chk_fail','memset'}


def dynamic(path):
    data=subprocess.check_output(['readelf','-hWd',path],text=True)
    require('ELF64' in data and 'AArch64' in data,'Not an AArch64 ELF '+path.name)
    return re.findall(r'Shared library: \[([^]]+)\]',data)


def symbols(path):
    text=subprocess.check_output(['readelf','--dyn-syms','-W',path],text=True)
    imported,exported=set(),set()
    for strength,section,symbol in re.findall(r'\s(WEAK|GLOBAL)\s+(?:DEFAULT|PROTECTED)\s+(\w+)\s+([^\s]+)',text):
        if section=='UND':
            if strength=='GLOBAL':
                imported.add(symbol)
        else:
            exported.add(symbol.replace('@@','@'))
            if '@@' in symbol:
                exported.add(symbol.split('@@')[0])
    return imported,exported


def config(sdk):
    for file,pin in SDK_PINS.items():
        checked(sdk/file,pin)
    require((sdk/LEGACY).read_bytes()[0x16dd7:0x16ddf]==b'default\0','Expected legacy default instance')
    audio=ET.parse(sdk/VINTF).getroot().find('hal')
    require(audio.get('format')=='hidl' and audio.findtext('name')=='android.hardware.audio' and
            audio.findtext('version')=='7.1' and audio.findtext('interface/name')=='IDevicesFactory' and
            audio.findtext('interface/instance')=='default','Unexpected audio VINTF declaration')
    effects=ET.parse(sdk/'etc/vintf/manifest.xml').getroot()
    fragment,=[h for h in effects.findall('hal') if h.findtext('name')=='android.hardware.audio.effect']
    require(fragment.get('format')=='hidl' and fragment.findtext('transport')=='hwbinder' and
            fragment.findtext('fqname')=='@7.0::IEffectsFactory/default','Wrong effects VINTF source')
    effect=ET.Element('manifest',version='1.0',type='device')
    effect.append(fragment)
    ET.indent(effect,space='    ')
    node=ET.parse(sdk/POLICY_XML).getroot()
    modules=node.find('modules')
    require([m.get('href') for m in modules]==['primary_audio_policy_configuration.xml',
        'r_submix_audio_policy_configuration.xml','bluetooth_audio_policy_configuration_7_0.xml'],
        'Unexpected module set')
    for addition in list(modules)[1:]:
        modules.remove(addition)
    ET.register_namespace('xi','http://www.w3.org/2001/XInclude')
    require({'etc/'+item.attrib['href'] for item in node.iter() if 'href' in item.attrib}==set(XML[1:4]),
            'Unknown XML include')
    ET.indent(node,space='    ')
    effects=ET.parse(sdk/EFFECT_XML).getroot()
    names=[n.get('path') for n in effects.findall('./{*}libraries/{*}library')]
    require(len(names)==7 and all(re.fullmatch('lib[a-z0-9]+[.]so',s) for s in names),'Unexpected effect plugins')
    return {POLICY_XML:ET.tostring(node,encoding='utf-8',xml_declaration=True)+b'\n',
            EFFECT_VINTF:ET.tostring(effect,encoding='utf-8')+b'\n'}, ['lib64/soundfx/'+s for s in names]


def gather(sdk):
    modified,plugins=config(sdk)
    source={n:n for n in [SERVICE,PRIMARY,EFFECT,RC,VINTF]+XML+plugins}
    source[DEVICES]=LEGACY
    source[EFFECT_VINTF]=VINTF
    pending=deque([SERVICE,PRIMARY,DEVICES,EFFECT]+plugins)
    visited={}
    while pending:
        entry=pending.popleft()
        if entry in visited:
            continue
        src=sdk/source[entry]
        visited[entry]=dynamic(src)
        for lib in visited[entry]:
            require(re.fullmatch(r'[a-zA-Z0-9_+@.-]+\.so',lib),'Bad SONAME')
            n='lib64/'+lib
            if (sdk/n).is_file() and n not in source:
                source[n]=n
                pending.append(n)
    require(not any(any(word in name for word in ('alsa','bluetooth','r_submix')) for name in source),
            'Unwanted audio path')
    return source,modified,visited


def security(system):
    policy=checked(POLICY,POLICY_SHA)
    rules=[('init','r:hal_audio_default','process','transition'),('init','r:audioserver','process','transition'),
        ('hal_audio_default','object_r:hal_audio_default_exec','file','entrypoint'),
        ('audioserver','object_r:audioserver_exec','file','entrypoint'),
        ('hal_audio_default','object_r:vendor_file','file','read open execute map'),
        ('hal_audio_default','object_r:hal_audio_hwservice','hwservice_manager','add'),
        ('audioserver','object_r:hal_audio_hwservice','hwservice_manager','find'),
        ('audioserver','object_r:audioserver_service','service_manager','add'),
        ('system_server','object_r:audioserver_service','service_manager','find'),
        ('system_server','r:audioserver','binder','call'),('audioserver','r:hal_audio_default','binder','call')]
    for name in ['audioserver','hal_audio_default']:
        rules.append((name,'object_r:vendor_configs_file','file','open read'))
    matrix=query(policy,rules)
    require(all(matrix.values()),'Denied static policy check '+str([k for k,v in matrix.items() if not v]))
    return dict(policy_sha256=POLICY_SHA,allowed=matrix)


def closure(sdk,system,vndk,runtime,source,visited):
    vlibs=set()
    for name in ('vndkcore','vndksp'):
        vlibs.update((vndk/f'etc/{name}.libraries.34.txt').read_text().splitlines())
    llndk=set((vndk/'etc/llndk.libraries.34.txt').read_text().splitlines())
    def resolve(lib,namespace):
        name='lib64/'+lib
        if namespace=='vendor' and name in source:
            return '/vendor/'+name,sdk/source[name],'vendor'
        if namespace in ('vendor','vndk'):
            if lib in vlibs:
                return '/apex/com.android.vndk.v34/'+name,vndk/name,'vndk'
            require(lib in llndk,'Missing VNDK '+lib)
        if (runtime/'lib64/bionic'/lib).is_file():
            return '/apex/com.android.runtime/lib64/bionic/'+lib,runtime/'lib64/bionic'/lib,'platform'
        return '/system/'+name,system/name,'platform'
    objects,imports,exports={},{},{}
    pending=deque([('/vendor/'+n,sdk/source[n],'vendor') for n in visited])
    while pending:
        label,path,ns=pending.popleft()
        if label in objects:
            continue
        require(path.resolve()==path and path.is_file(),'Missing provider '+label)
        libs=dynamic(path)
        refs=[resolve(lib,ns) for lib in libs]
        imports[label],exports[label]=symbols(path)
        pending.extend(refs)
        objects[label]=dict(sha256=filehash(path),namespace=ns,needed=libs,provider_paths=[p[0] for p in refs])
    require('HIDL_FETCH_IDevicesFactory' in exports['/vendor/'+DEVICES] and
        'HIDL_FETCH_IEffectsFactory' in exports['/vendor/'+EFFECT] and 'HMI' in exports['/vendor/'+PRIMARY] and
        {n.split('@')[0] for n in imports['/vendor/'+PRIMARY]}==STUB_IMPORTS,
        'Unexpected factory export or stub imports')
    missing={}
    for root in sorted('/vendor/'+n for n in visited):
        queue=[root]
        loaded=set()
        provided=set()
        for label in queue:
            if label in loaded: continue
            loaded.add(label)
            provided.update(exports[label])
            queue.extend(objects[label]['provider_paths'])
        unresolved=imports[root]-provided
        if unresolved:
            missing[root]=sorted(unresolved)
        objects[root]['strong_imports']=len(imports[root])
        objects[root]['verified_provider_count']=len(loaded)
    require(not missing,'Unresolved symbols '+str(missing)[:1100])
    return dict(provider_count=len(objects),sdk_elf_count=len(visited),providers=objects,
        strong_unresolved=missing,primary_stub_imports=sorted(imports['/vendor/'+PRIMARY]),
        alsa_included=False,bluetooth_included=False,submix_included=False)


def audit():
    guard()
    with ExitStack() as stack:
        sdk=stack.enter_context(mount(SDK))
        source,modified,visited=gather(sdk)
        system=stack.enter_context(mount(SYSTEM))/'system'
        work=Path(stack.enter_context(TemporaryDirectory(dir=HERE)))
        vndk=stack.enter_context(apex_mount(system/'apex/com.android.vndk.current.apex',work,'vndk'))
        runtime=stack.enter_context(apex_mount(system/'apex/com.android.runtime.apex',work,'runtime'))
        result=closure(sdk,system,vndk,runtime,source,visited)
        return dict(scope='Static Android 14 ARM64 SDK audio HAL closure against donor VNDK/LLNDK. Diskless VM only.',
                    sdk_sha256=PINS[SDK],system_sha256=PINS[SYSTEM],
                    audioserver_sha256=filehash(system/'bin/audioserver'),
                    audioserver_rc_sha256=filehash(system/'etc/init/audioserver.rc'),
                    config_bindings=XML,sources=source,libsepol=security(system),dynamic=result,
                    generated_xml_sha256={k:sha256(v).hexdigest() for k,v in modified.items()},
                    source_sha256={n:filehash(HERE/n) for n in ('local.py','audio_inputs.py')},
                    static_only=True,launched=False)


if __name__=='__main__':
    print(json.dumps(audit(),sort_keys=True,indent=2))
