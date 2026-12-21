"""Render bounded presentation timings in a fresh copy of compositor E."""
from pathlib import Path
import shutil
import sys

HERE = Path(__file__).resolve().parent
COST = HERE.parent / 'ranchu-frame-cost-01'
sys.path.insert(0, str(COST))
from render_cost import (BASE, C, E, E_SHA, SOURCE, TABLE_SHA, FILES as COST_FILES, checked,
                         digest, imports, needed, replace, baseline, instrument as cost)

FILES = COST_FILES + ('PresentCost.h', 'GuestFrameComposer.h', 'GuestFrameComposer.cpp',
                      'DrmClient.h', 'DrmClient.cpp', 'DrmDisplay.h')


def instrument(src):
    if src.resolve() == SOURCE.resolve() or (src/'PresentCost.h').exists():
        raise ValueError('Use a fresh private source tree')
    for path, pin in (
        (COST/'render_cost.py', '7b3580cafc0d5ec9fefde24f2fdaae9d7281e43e10e6fd248870163ceec84846'),
        (COST/'FrameCost.h', '590086eb7f1d1b0c95301f6e6807068a8be954a62d25ea92e12a5ae9f0ea39d9'),
        (src/'GuestFrameComposer.cpp', '901c1f2531eb2f06e4f682360741acf1ca7facfb86c683736ca0cd9627a5fc2c'),
        (src/'GuestFrameComposer.h', '8de363a460c780ef2ae96787a58b88b8cfe8811c1c94c6c37a4f72edc67785b0'),
    ):
        if digest(path) != pin:
            raise ValueError('Changed diagnostic input ' + path.name)
    cost(src)
    shutil.copyfile(HERE/'PresentCost.h', src/'PresentCost.h')

    def edit(name, pairs):
        path = src / name
        text = path.read_text()
        for before, after in pairs:
            text = replace(text, before, after)
        path.write_text(text)

    # Reuse the exact same per-process attempt counter. Guest timestamps stop
    # once the DRM path has consumed the budget, including failed attempts.
    edit('FrameCost.h', [
        ('        static std::atomic<unsigned> count{0};', '        auto& count = sequence();'),
        ('    void begin(bool eligible) {', '''    static std::atomic<unsigned>& sequence() {
        static std::atomic<unsigned> count{0};
        return count;
    }
    void begin(bool eligible) {'''),
    ])
    guard = '#define ANDROID_HWC_GUESTFRAMECOMPOSER_H'
    layer = 'std::uint32_t dstBufferBytesPerPixel)'
    layer_ext = 'std::uint32_t dstBufferBytesPerPixel, ::bloodrose::cost::Present& brPresent)'
    edit('GuestFrameComposer.h', [
        (guard, guard + '\n#include "PresentCost.h"'), (layer + ';', layer_ext + ';'),
    ])
    edit('GuestFrameComposer.cpp', [
        ('::android::base::unique_fd>* /*outLayerFences*/) {\n  if (!mGralloc)',
         '::android::base::unique_fd>* /*outLayerFences*/) {\n  ::bloodrose::cost::Present brPresent;\n  if (!mGralloc)'),
        ('  std::optional<GrallocBufferView> compositionResultBufferViewOpt =',
         '  const auto brDst = brPresent.start();\n  std::optional<GrallocBufferView> compositionResultBufferViewOpt ='),
        ('      compositionResultBufferOpt->Lock();', '      compositionResultBufferOpt->Lock();\n  brPresent.destination(brDst);'),
        ('  if (noOpComposition) {',
         '  brPresent.choose(noOpComposition ? 3u : (allLayersClientComposed ? 1u : 2u));\n  if (noOpComposition) {'),
        ('''    auto clientTargetBufferOpt =
        mGralloc->Import(display->waitAndGetClientTargetBuffer());''',
         '''    const auto brWait = brPresent.start();
    const auto brClientHandle = display->waitAndGetClientTargetBuffer();
    brPresent.waited(brWait);
    auto clientTargetBufferOpt = mGralloc->Import(brClientHandle);'''),
        ('    auto clientTargetBufferViewOpt = clientTargetBuffer.Lock();',
         '''    const auto brLock = brPresent.start();
    auto clientTargetBufferViewOpt = clientTargetBuffer.Lock();
    brPresent.locked(brLock);'''),
        ('                                           4);\n      if (error != HWC3::Error::None)',
         '                                           4, brPresent);\n      if (error != HWC3::Error::None)'),
        ('  auto [error, fence] = mDrmClient.flushToDisplay(\n      displayId, displayInfo.compositionResultDrmBuffer, -1);',
         '  auto [error, fence] = mDrmClient.flushToDisplay(\n      displayId, displayInfo.compositionResultDrmBuffer, -1, &brPresent);'),
        (layer + ' {', layer_ext + ' {'),
        ('    const auto brSourceHandle = srcLayer->waitAndGetBuffer();',
         '''    const auto brWait = brPresent.start();
    const auto brSourceHandle = srcLayer->waitAndGetBuffer();
    brPresent.waited(brWait);'''),
        ('    srcBufferViewOpt = srcBuffer.Lock();',
         '''    const auto brLock = brPresent.start();
    srcBufferViewOpt = srcBuffer.Lock();
    brPresent.locked(brLock);'''),
    ])
    decl = ('#pragma once', '#pragma once\n#include "PresentCost.h"')
    edit('DrmClient.h', [decl, (
        '::android::base::borrowed_fd inWaitSyncFd);',
        '::android::base::borrowed_fd inWaitSyncFd, ::bloodrose::cost::Present* brPresent = nullptr);')])
    edit('DrmClient.cpp', [
        ('    ::android::base::borrowed_fd inSyncFd) {\n    ATRACE_CALL();',
         '''    ::android::base::borrowed_fd inSyncFd, ::bloodrose::cost::Present* brPresent) {
    if (brPresent) brPresent->beginFlush();
    ATRACE_CALL();'''),
        ('->flush(mFd, inSyncFd, buffer);', '->flush(mFd, inSyncFd, buffer, brPresent);'),
    ])
    edit('DrmDisplay.h', [decl, (
        'const std::shared_ptr<DrmBuffer>& buffer);',
        'const std::shared_ptr<DrmBuffer>& buffer, const ::bloodrose::cost::Present* brPresent = nullptr);')])
    edit('DrmDisplay.cpp', [
        ('    const std::shared_ptr<DrmBuffer>& buffer) {\n    ::bloodrose::cost::Record brCost;',
         '''    const std::shared_ptr<DrmBuffer>& buffer, const ::bloodrose::cost::Present* brPresent) {
    ::bloodrose::cost::Record brCost;'''),
        ('        errno = saved;\n    }\n\n    DEBUG_LOG("%s: submitted atomic update,',
         '''        const auto brLine = brPresent ? brPresent->line(brCost.flushBegin)
                                      : ::bloodrose::cost::PresentLine{};
        ALOGI("BRPRESENT/1 n=%u p=%u w=%u l=%u ns=%llu,%llu,%llu,%llu,%llu",
              brCost.number, brLine.path, brLine.waits, brLine.locks, brLine.entry,
              brLine.destination, brLine.wait, brLine.lock, brLine.flush);
        errno = saved;
    }

    DEBUG_LOG("%s: submitted atomic update,'''),
    ])
