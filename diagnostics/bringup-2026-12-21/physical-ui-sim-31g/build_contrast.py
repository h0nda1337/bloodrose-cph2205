"""#31g. Build the observation-only launcher with one replacement graphics volume."""
import sys,json
from pathlib import Path
from unittest.mock import patch
from hashlib import sha256
HERE=Path(__file__).resolve().parent
OUT=HERE/'launcher-01'
OBS=HERE.parent/'physical-ui-observe-31e'
GFX=HERE/'graphics-01'
PREV='faa0fb3ece1586c2d5bd9d21ab6c445047f829a1b42e5649483f85f7993e0168'
PREV_ELF='fdd69dfbafb712e2f320870ae8ae89bff9af2fad94283fd8815484b90f369d10'
GRAPHICS='1c445335f25d20237f1699a6b2923f58911a1021b337ff77fe3e6d7d78cec2ff'
if sha256((OBS/'build_observe.py').read_bytes()).hexdigest()!='5617dfcea81d07f187a4ff55de0574e65c15c64a56b06400de1900ee12ed6640':
    raise ValueError('Changed observer')
sys.path.insert(0,str(OBS))
import build_observe as observer
from build_observe import base,need,digest,pin

def prepare():
    pin(GFX/'verification.json',GRAPHICS)
    gfx=json.loads((GFX/'verification.json').read_bytes())
    pin(GFX/gfx['image'],gfx['image_sha256'])
    data=observer.inputs()
    with patch.multiple(base, OUT=observer.OUT, HERE=observer.HERE, inputs=lambda:data,
                        report_for=observer.report_for, check_elf=observer.check_elf):
        need(base.verify(observer.OUT,data)==(PREV,PREV_ELF,2288408),'Unexpected #31e')
    ctrl,flags,before,src=data
    volumes=base.ui.prepare_volumes(GFX/gfx['image'],gfx['image_sha256'])
    changed=[v.name for v,w in zip(volumes,before,strict=True) if v!=w]
    need(changed==['graphics'] and len(volumes)==5 and volumes[3].sha==gfx['image_sha256']
         and volumes[3].size==gfx['size'] and gfx['idc_sha256']==base.IDC_SHA
         and gfx['verified'] and not gfx['physical_execution'],'Unexpected graphics')
    manifest=base.ui.manifest_for(volumes)
    msha=digest((json.dumps(manifest,indent=2)+'\n').encode('ascii'))
    bundle=manifest['bundle_sha256']
    size=manifest['bundle_bytes']
    need(bundle!=base.BUNDLE and size==sum(v.size for v in volumes) and
         size-base.SIZE==volumes[3].size-before[3].size,'Unexpected manifest')
    original=base.ui.pins_header(before).encode('ascii')
    need(src['volume_pins.h']==original,'Original header mismatch')
    after=src|{'volume_pins.h':base.ui.pins_header(volumes).encode('ascii')}
    need([k for k in after if after[k]!=src[k]]==['volume_pins.h'],'Header delta')
    def report(control,files,raw):
        return observer.report_for(control,files,raw)|dict(
            scope='CPH2205 #31g. Manual observation, localized SIM page and solid opacity.',
            immediate_parent_sha256=PREV,immediate_parent_binary_sha256=PREV_ELF,
            graphics_evidence_sha256=GRAPHICS,composer_sha256=gfx['composer_sha256'],
            rro_sha256=gfx['rro_sha256'],graphics_changed_sources=['volume_pins.h'])
    newdata=(ctrl,flags,volumes,after)
    return newdata,dict(OUT=OUT,HERE=HERE,inputs=lambda:newdata,report_for=report,
                        check_elf=observer.check_elf,MANIFEST=msha,BUNDLE=bundle,SIZE=size)

def main():
    need(sys.argv[1:] in ([],['--verify']),'Only build or --verify')
    data,params=prepare()
    with patch.multiple(base,**params):
        print('manifest',base.MANIFEST,'bundle',base.BUNDLE,'bytes',base.SIZE,flush=True)
        result=base.verify(OUT,data) if len(sys.argv)>1 else base.build()
        print('compile',result[0],'ELF',result[1],'size',result[2],flush=True)

if __name__=='__main__':
    main()
