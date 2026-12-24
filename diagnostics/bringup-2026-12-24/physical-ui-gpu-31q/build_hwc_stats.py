#!/usr/bin/env python3
"""Offline derivative of the verified 31g HWC build. No vendor files are modified."""
from pathlib import Path
import os,sys,hashlib,shutil,json,subprocess as sp
from tempfile import TemporaryDirectory
from concurrent.futures import ThreadPoolExecutor
from build_renderer import HERE,need,digest as sha,pinned

OLD=HERE.parent/'ranchu-ui-opacity-02'
pinned(OLD/'build_physical.py','a9b9901646bf73650f44c7d6c5606bdcb013c1f0588d9bb39c3f65aef6cb3d50')
sys.path.insert(0,str(OLD))
import build_physical as p
SOURCE=p.SOURCE
OUT=HERE/'composer-02'
def insert(path,needle,new):
    old=path.read_text()
    need(old.count(needle)==1,'anchor '+needle)
    path.write_text(old.replace(needle,new))
def derive(src):
    p.prev.render_c(src)
    p.prev.correction(src)
    p.prev.enable_vector(src)
    for k in ['Fill.h','GuestFrameComposer.cpp']:
        shutil.copyfile(p.OUT/k,src/k)
    guest=pinned(src/'GuestFrameComposer.cpp','0208604a58af7eb874fddad8d075574e0245922faae1d10e7539b8d43014c3cd')
    for k in ['GuestGlesStats.h','br_layers.h','br_bounds.h','BrRetainedOutput.h']:
        shutil.copyfile(HERE/k,src/k)
    header=pinned(src/'GuestFrameComposer.h','8de363a460c780ef2ae96787a58b88b8cfe8811c1c94c6c37a4f72edc67785b0')
    top=header.read_text()
    need('namespace aidl::android::hardware::graphics::composer3::impl {' in top,'HWC namespace')
    insert(header,'namespace aidl::android::hardware::graphics::composer3::impl {',
           '#include "BrRetainedOutput.h"\nnamespace aidl::android::hardware::graphics::composer3::impl {')
    field='    buffer_handle_t compositionResultBuffer = nullptr;'
    insert(header,field,field+'\n    BrRetainedOutput retained;')
    init='  displayInfo.compositionResultBuffer = bufferHandle;'
    insert(guest,init,init+'\n  displayInfo.retained = {};')
    insert(guest,'#include "BloodRoseTrace.h"','''#include "BloodRoseTrace.h"
#include <dlfcn.h>
#include <time.h>
#include <unistd.h>
#include "br_bounds.h"''')
    insert(guest,'}  // namespace\n\nHWC3::Error GuestFrameComposer::init()', '''#include "GuestGlesStats.h"
}  // namespace

HWC3::Error GuestFrameComposer::init()''')
    insert(guest,'  if (noOpComposition) {','''  const bool brReady=!noOpComposition;
  const bool brPrimary = displayId == 0;
  const bool brTransform = display->hasColorTransform();
  const auto brMatrix = brTransform ? display->getColorTransform() : BrRetainedOutput::Matrix{};
  br_retained brRows = displayInfo.retained.begin(brPrimary,compositionResultBufferStride,
                                                  brTransform,brMatrix);
  int brResult=30;
  uint64_t brElapsed=0;
  auto brGpu=[&] {
    if (!brReady) return false;
    uint64_t start=BrNanos();
    brResult=BrTryLayers(*mGralloc,layers,*compositionResultBufferOpt,compositionResultBufferData,
                         compositionResultBufferWidth,compositionResultBufferHeight,compositionResultBufferStride,brRows);
    uint64_t end=BrNanos();
    brElapsed=end>start?end-start:0;
    return brResult==BR_DONE;
  };
  if (noOpComposition) {''')
    insert(guest,'  *outDisplayFence = std::move(fence);',
        '''  displayInfo.retained.finish(brPrimary,error==HWC3::Error::None,brResult==BR_DONE,brRows,
                              compositionResultBufferHeight);
  if (brPrimary && brReady && brResult>=0 && error==HWC3::Error::None)
      BrPresented(brResult,layers.size(),brElapsed,brRows);
  *outDisplayFence = std::move(fence);''')
    insert(guest,'''  if (display->hasColorTransform()) {
    HWC3::Error error =
        applyColorTransformToRGBA(display->getColorTransform(),   //
                                  compositionResultBufferData,    //
                                  compositionResultBufferWidth,   //
                                  compositionResultBufferHeight,  //
                                  compositionResultBufferStride);''','''  if (brTransform) {
    // Only the freshly committed band still has raw RGBA. All retained
    // rows were already transformed by this exact same matrix.
    const auto first = brResult==BR_DONE ? static_cast<uint32_t>(brRows.first) : 0u;
    const auto limit = brResult==BR_DONE ? static_cast<uint32_t>(brRows.limit)
                                          : compositionResultBufferHeight;
    HWC3::Error error =
        applyColorTransformToRGBA(brMatrix,
            compositionResultBufferData+static_cast<size_t>(first)*compositionResultBufferStride,
            compositionResultBufferWidth,limit-first,compositionResultBufferStride);''')
    anchor='  } else {\n    const auto* baseLayer = layers.front();'
    insert(guest,anchor,'''  } else if (!brGpu()) {
    const auto* baseLayer = layers.front();''')
    insert(src/'Gralloc.h','  std::optional<uint32_t> GetWidth();',
            '  bool BrReadable();\n  std::optional<uint32_t> GetWidth();')
    insert(src/'Gralloc.cpp','std::optional<uint32_t> GrallocBuffer::GetWidth() {','''bool GrallocBuffer::BrReadable() {
  if (!gralloc_ || !buffer_) return false;
  hidl_vec<uint8_t> encoded;
  uint64_t usage = 0;
  if (gralloc_->GetMetadata(buffer_, ::android::gralloc4::MetadataType_Usage, &encoded) != Error::NONE ||
      ::android::gralloc4::decodeUsage(encoded, &usage) != 0) return false;
  return !(usage & static_cast<uint64_t>(BufferUsage::PROTECTED));
}

std::optional<uint32_t> GrallocBuffer::GetWidth() {''')
def build():
    need(os.geteuid()!=0 and not OUT.exists(),'unprivileged fresh output')
    recipe,_=p.vm.inputs()
    pins,_,tests=p.lineage()
    original=pinned(p.OUT/'build.json','f7b20d0b8b5676c0c483a6c06c2c8e940b2420812c13714bee420cbc3eff834d')
    meta=json.loads(original.read_bytes())
    control=pinned(p.OUT/meta['binary'],meta['trial_binary_sha256'])
    with TemporaryDirectory(prefix='br-guest-gpu-') as temp:
        root=Path(temp)
        src=root/'hwc3'
        derive(src)
        need(all(sha(src/k)==h for k,h in pins.items()),'retirement or movie drift')
        host=p.prev.test(src,root,True)
        def compile_unit(item):
            cmd=[k.replace(str(SOURCE),str(src)) for k in item['command']]
            before=cmd[cmd.index('-o')+1]
            need(sha(Path(before))==item['sha256'],'original object')
            obj=root/item['object']
            cmd[cmd.index('-o')+1]=str(obj)
            cmd.insert(1,'-fdebug-prefix-map='+temp+'=/bloodrose/ui-gles')
            out=sp.run(cmd,cwd=root,stdout=sp.PIPE,stderr=sp.STDOUT)
            if out.returncode: raise ValueError(item['object']+'\n'+out.stdout.decode()[-1400:])
            return before,str(obj)
        with ThreadPoolExecutor(max_workers=3) as pool:
            objects=list(pool.map(compile_unit,sorted(recipe['recompiled'],key=lambda i:i['object'] not in ('GuestFrameComposer.o','Gralloc.o'))))
        link=list(recipe['command'])
        for old,new in objects: link[link.index(old)]=new
        binary=root/control.name
        link[link.index('-o')+1]=str(binary)
        sp.run(link,cwd=root,check=True)
        before,after=p.vm.abi(control),p.vm.abi(binary)
        new=sorted(set(after[1])-set(before[1]))
        print('New imports',new,flush=True)
        need(sha(binary)!=sha(control) and before[0]==after[0] and
            all('decodeUsage' in n or n.split('@')[0] in ['access','clock_gettime','__errno','__memset_chk'] for n in new)
            and b'libbr_gles.so\0' in binary.read_bytes(),'unexpected ABI')
        with TemporaryDirectory(dir=HERE) as tempout:
            d=Path(tempout)/'result';d.mkdir()
            changed=['GuestFrameComposer.h','BrRetainedOutput.h','GuestFrameComposer.cpp','GuestGlesStats.h','Gralloc.h','Gralloc.cpp','br_layers.h','br_bounds.h']
            for f in changed: shutil.copyfile(src/f,d/f)
            shutil.copyfile(binary,d/binary.name)
            info=dict(parent=sha(original),inputs={k:sha(HERE/k) for k in
                ['build_hwc_stats.py','GuestGlesStats.h','br_layers.h','br_bounds.h','BrRetainedOutput.h']},sources={k:sha(d/k) for k in changed},
                retained=pins,files={binary.name:sha(binary)},recipe=p.vm.RECIPE,abi=after[0],
                additional_imports=new,movie_test=host)
            (d/'build.json').write_text(json.dumps(info,indent=2)+'\n')
            d.rename(OUT)
    print('HWC',sha(OUT/'build.json'),info['files'])
if __name__=='__main__':
    build()
