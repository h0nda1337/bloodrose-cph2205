"""Compare #31k and #31l without a phone. Check only original project records."""
from pathlib import Path as P
from hashlib import sha256
import json, re
HERE=P(__file__).resolve().parent
WORK=HERE.parents[2]/'work/bloodrose'
K=WORK/'physical-ui-gpu-31k'
L=WORK/'physical-ui-gpu-31l'
K_RUN=WORK/'physical-kernel31-glesk-20261224T014233Z'
SYNC='etc/ueventd.rc'
SAVED=b'/dev/pvr_sync 0660 root graphics\n'
def require(yes,what):
    if not yes: raise ValueError(what)
def load(path,pin=None):
    raw=path.read_bytes()
    if pin: require(sha256(raw).hexdigest()==pin,'Digest '+path.name)
    return json.loads(raw)
def record(base,receipt,compile_id):
    src=base/'launcher-01'
    comp=load(src/'compile.json',compile_id)
    gfx=base/'graphics-02'
    meta=load(gfx/'verification.json',receipt)
    manifest=load(src/'manifest.json',comp['manifest_sha256'])
    require(meta['verified'] and meta['image_sha256']==manifest['volumes'][3]['sha256']
            and sha256((gfx/meta['image']).read_bytes()).hexdigest()==meta['image_sha256']
            and comp['graphics_evidence_sha256']==receipt,'Volume')
    for file,digest in comp['pinned_source_sha256'].items():
        require(sha256((src/'source'/file).read_bytes()).hexdigest()==digest,file)
    require(sha256((src/comp['binary']).read_bytes()).hexdigest()==comp['elf_sha256'],'Binary')
    return comp,meta,manifest
def check():
    k,ki,km=record(K,'9770fb7dbcb5ecfcd36528a2199f54cea6e0b5adec0d0b6f9bfbb98209cc773f','dd16c7664fb1230ccb3d7f2b26b3353b486aab41c4b2037760af02f7c045a435')
    l,li,lm=record(L,'2b2ea8701a27d4c1b1ba44b10a013218415d65e6f49c90277a323af646cac596','6e847ac1e39e059661e3ec25548846fe0c8c003748158507172214af7b1b5dfb')
    require(k['policy_sha256']==l['policy_sha256']=='422f6d1ed289a803c608a037f36e677955133d1c8aea41143a6a69afdf6dc403','Policy')
    require([x['name'] for x,y in zip(km['volumes'],lm['volumes'],strict=True) if x!=y]==['graphics'],'Volume delta')
    require({f for f,h in l['pinned_source_sha256'].items() if h!=k['pinned_source_sha256'].get(f)}
            =={'volume_pins.h','handoff/ram14/physical_ram14.c'},'Launcher delta')
    for item in ['composer_sha256','renderer','hwc','f72','idc_sha256','rro_sha256']:
        require(ki[item]==li[item],item)
    before,after=ki['inventory'],li['inventory']
    require(after.keys()==before.keys()|{SYNC} and [p for p in before if before[p]!=after[p]]==['etc'],'Inventory')
    config=after[SYNC]
    require(config['type']=='regular' and config['uid']==config['gid']==0 and
            config['mode']=='0444' and config['selinux']=='u:object_r:vendor_configs_file:s0'
            and not config['capability_present'] and config['nlink']==1 and
            config['sha256']==sha256(SAVED).hexdigest()==li['sync_config']
            and (L/'ueventd.rc').read_bytes()==SAVED,'New rule')
    donor=load(WORK/'erofs-vndk31-tar-03/candidate-inventory.json')['entries']['system/etc/ueventd.rc']
    cfg=load(WORK/'system-init-ueventd-erofs-01/ueventd-config-analysis.json')
    require(cfg['sha256']==donor['sha256']=='448643d97931883b908e8989aed594c9d31bcb8295da39c954ca3879b26ca5e5'
            and 'import /vendor/etc/ueventd.rc' in cfg['imports'],'Import')
    def rows(base):
        return (base/'launcher-01/source/handoff/ram14/physical_ram14.c').read_text(encoding='utf8').splitlines()
    lines=rows(L)
    require([z for z in lines if 'ueventd.rc' not in z]==rows(K) and
            [z.strip() for z in lines if 'ueventd.rc' in z]==[
            '{{3, "etc/ueventd.rc", "vendor/etc/ueventd.rc", 1, 0}, 33, 0444},',
            'if (bootstrap_xattr("/vendor/etc/ueventd.rc", "u:object_r:vendor_configs_file:s0")) return 107;'],
            'Binding and type check')
    wire=(K_RUN/'capture/input-wire.bin').read_bytes()
    event=load(K_RUN/'capture/input.json')
    require(sha256(wire).hexdigest()==event['sha256']=='e0b8450de5bde91b8148af308c837bdca46f46b035f5d477a4bea6dd380a1e17'
            and re.fullmatch(rb'BRINPUT/4(?: [0-9]{1,10}){8}\n',wire),'Physical record')
    for name,word in zip(('android_a','android_b'),map(int,wire.split()[2:4]),strict=True):
        x=event[name]
        require(word>>28==8 and word&9==1 and (word>>8)&0xfffff==(4|(23<<5)|(13<<10)|(1<<16))
                and x['stage']=='sync_permissions' and x['detail']==13 and x['egl_error']=='0x3001'
                and x['shown']==x['multi']==0,'Sync access classification')
    print('31k: EACCES on sync access x2. 31l: one vendor rule, same userspace binaries and policy.')
    print('Physical success must be checked against independent HWC3 output.')
if __name__=='__main__':check()
