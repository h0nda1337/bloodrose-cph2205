"""Reproduce the compositor fill with the same source and libyuv used by both ARM64 builds."""
import json, os, re, subprocess as sp, sys
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
HERE=Path(__file__).resolve().parent
ROOT=HERE.parent
BASE=Path('/opt/bloodrose/build/ranchu-bootanimation-scanout-palette-17088453-01')
SOURCE=BASE/'source/goldfish-opengl/system/hwc3'
GUEST=SOURCE/'GuestFrameComposer.cpp'
YUV=Path('/opt/bloodrose/build/ranchu-composer-17088453-01/source/external/libyuv/files')
FRAMES=ROOT/'recovery-volume-bundle-01/handoff/ram14/framework-advance-01/candidate-94-ram-start-page-smp'
PINS={GUEST:'901c1f2531eb2f06e4f682360741acf1ca7facfb86c683736ca0cd9627a5fc2c',
      YUV/'source/planar_functions.cc':'ab16b9cb5b763f4c0dede5ef7df4efd7f0469152ebc4ed0b3262c4819ed22978',
      YUV/'source/row_common.cc':'a77b5a5c9e5500261ed50d4026ff3f6835255961be143d64704b01dfa3625274'}
def need(value,why):
    if not value: raise ValueError(why)
def sha(p):
    need(p.resolve(strict=True)==p,'Unresolved path '+str(p))
    return sha256(p.read_bytes()).hexdigest()
def pin(f,s):
    need(sha(f)==s,'Changed '+str(f))
    return f.read_bytes()
def once(raw,a,b):
    need(raw.count(a)==1,'Missing or ambiguous '+a[:60])
    return raw.replace(a,b)
def derive():
    src=pin(GUEST,PINS[GUEST]).decode()
    raw=src[src.index('int DoFill(const BufferSpec& dst, const Color& color) {'):src.index('int ConvertFromRGB565(',src.index('int DoFill('))]
    need('libyuv::SetPlane' in raw,'Control fill')
    block=src[src.index('struct BufferSpec {'):src.index('int ConvertFromRGB565(',src.index('int DoFill('))]
    new=once(src,raw,'#include "Fill.h"\n\n')
    new=once(new,'      ALOGE("Got error code %d from DoFill function", retval);',
                 '      ALOGE("Got error code %d from DoFill function", retval);\n      return HWC3::Error::NoResources;')
    # A full panel is an inexpensive no-op, the client target and empty handoff are unchanged.
    tag='  } else {\n    for (Layer* layer : layers) {\n      const auto layerId = layer->getId();'
    fill="""  } else {
    const auto* baseLayer = layers.front();
    const auto baseType = baseLayer->getCompositionType();
    if (baseType == Composition::DEVICE || baseType == Composition::SOLID_COLOR) {
      const auto frame = baseLayer->getDisplayFrame();
      if (ClearUncovered(compositionResultBufferData, compositionResultBufferWidth,
                         compositionResultBufferHeight, compositionResultBufferStride,
                         frame.left, frame.top, frame.right, frame.bottom) != 0) {
        return HWC3::Error::NoResources;
      }
    }
    for (Layer* layer : layers) {
      const auto layerId = layer->getId();"""
    new=once(new,tag,fill)
    new=once(new,'  bool needsBlending = LayerNeedsBlending(*srcLayer);',"""  const float solidAlpha = needsFill ? SolidOpacity(srcLayer->getPlaneAlpha()) : 1.0f;
  bool needsBlending = LayerNeedsBlending(*srcLayer) || solidAlpha < 1.0f;""")
    new=once(new,'    int retval = DoFill(dstBufferSpec, srcLayer->getColor());',"""    const auto solid = SolidWithOpacity(srcLayer->getColor(), solidAlpha,
                                        needsAttenuation,
                                        srcLayer->getBlendMode() == common::BlendMode::NONE);
    int retval = DoFill(dstBufferSpec, solid);""")
    new=once(new,'      if (ClearUncovered(compositionResultBufferData, compositionResultBufferWidth,',"""      if (baseType == Composition::SOLID_COLOR &&
          (SolidOpacity(baseLayer->getPlaneAlpha()) < 1.0f ||
           (LayerNeedsBlending(*baseLayer) && baseLayer->getColor().a < 1.0f))) {
        if (ClearUnderSolid(compositionResultBufferData, compositionResultBufferWidth,
                            compositionResultBufferHeight, compositionResultBufferStride) != 0) {
          return HWC3::Error::NoResources;
        }
      } else if (ClearUncovered(compositionResultBufferData, compositionResultBufferWidth,""")
    return once(block,'int DoFill(','int OriginalFill('),new

def check():
    for p,h in PINS.items(): pin(p,h)
    controls=[]
    digests=[]
    for suffix in ('05','20','60'):
        f=FRAMES/('window-after-tap-'+suffix+'.ppm')
        frame=json.loads(f.with_suffix('.json').read_bytes())
        pin(f,frame['ppm_sha256'])
        need(sha256(f.read_bytes()[17:]).hexdigest()==frame['rgb_sha256'],'Unmatched RGB')
        digests.append(frame['rgb_sha256'])
        controls.append(f)
    original,new=derive()
    with TemporaryDirectory(prefix='br-fill-') as dir:
        work=Path(dir)
        (work/'Original.h').write_text(original)
        exe=work/'test.bin'
        common=['-std=c++17','-O2','-ffunction-sections','-fdata-sections','-Wl,--gc-sections',
                '-I',str(HERE),'-I',str(YUV/'include'),'-I',str(work),'-DLIBYUV_DISABLE_X86']
        sp.run(['g++',*common,str(HERE/'test_fill.cpp'),str(YUV/'source/planar_functions.cc'),
               str(YUV/'source/row_common.cc'),'-o',exe],check=True,cwd=work)
        data=json.loads(sp.check_output([exe,*controls],cwd=work))
    need(data['original_touched_row_bytes']==1080 and data['corrected_touched_row_bytes']==4320 and
         data['corrected_wrong_bytes']==0 and data['stale_pixels_from_previous_caption']>200 and
         data['stale_pixels_after_border_test']==0,'Invalid result')
    return data|dict(physical=False,native_test=True,source_sha256={str(k.name):v for k,v in PINS.items()},
                     files={s:sha(HERE/s) for s in ['test_fill.cpp','Fill.h','check_fill.py']},
                     candidate_source_sha256=sha256(new.encode()).hexdigest(), frames_rgb_sha256=digests)
if __name__=='__main__':
    need(sys.argv[1:] in ([],['--save']),'Unsupported mode')
    data=check()
    proof=HERE/'tested.json'
    if proof.is_file():
        need(json.loads(proof.read_bytes())==data,'Unexpected test change')
    elif len(sys.argv)>1:
        with proof.open('x') as f:
            json.dump(data,f,indent=2)
            f.write('\n')
    print({k:v for k,v in data.items() if not isinstance(v,(list,dict))})
