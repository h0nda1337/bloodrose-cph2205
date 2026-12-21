"""Generate a bounded diagnostic from the sealed E source recipe in an isolated tree."""
import json
from pathlib import Path
import shutil
import sys

HERE = Path(__file__).resolve().parent
E = HERE.parent / "ranchu-cover-vector-01"
sys.path.insert(0, str(E))
from build_e import BASE, C, D, SOURCE, correction, digest, enable_vector, imports, needed, render_c, replace

E_SHA = "80dc399e427aca67c313b73d142a809938af345f0527e7a4c6653b192ab7c8cd"
TABLE_SHA = "f5785f330d250247e770ad8789d6a2e40c7ca371214eb7fc54c492a774829996"
FILES = ("FrameCost.h", "DirectMovieCover.h", "DrmBuffer.h", "DrmBuffer.cpp", "DrmDisplay.cpp")


def checked(path, pin):
    if digest(path) != pin:
        raise ValueError("Changed source receipt: " + str(path))
    return json.loads(path.read_bytes())


def baseline(src):
    c = checked(C / "artifacts-01/build.json", "41be165c425b23f83d9e108ca29ad250f27e9c57d4373ff706fc59cc3294fbec")
    d = checked(D / "artifacts-01/build.json", "0e4a8209ad9cebdc8e9befdf2ff012b8f3768629014a7af590d9fd9c7fa7a748")
    e = checked(E / "artifacts-01/build.json", "d3720bbae17fcffd9d11af46e817f3b93d96e60abfcb9454178d2639c71298a3")
    elf = E / "artifacts-01" / e["binary"]
    if digest(elf) != E_SHA or e["candidate_sha256"] != E_SHA:
        raise ValueError("Changed E baseline")
    render_c(src)
    correction(src)
    enable_vector(src)
    expected = c["source_sha256"] | d["source_sha256"] | e["source_sha256"] | {"bootanimation-rgb-fingerprints.h": TABLE_SHA}
    for name, pin in expected.items():
        if digest(src / name) != pin:
            raise ValueError("Unexpected E ingredient: " + name)
    return elf


def instrument(src):
    shutil.copyfile(HERE / "FrameCost.h", src / "FrameCost.h")

    def edit(name, pairs):
        path = src / name
        text = path.read_text()
        for before, after in pairs:
            text = replace(text, before, after)
        path.write_text(text)

    old = "copySimpleDrmClientTarget(DrmBuffer& destination)"
    new = "copySimpleDrmClientTarget(DrmBuffer& destination, ::bloodrose::cost::Record& brCost)"
    edit("DrmBuffer.h", [("#pragma once", '#pragma once\n#include "FrameCost.h"'), (old, new)])
    edit("DirectMovieCover.h", [
        ("#pragma once", '#pragma once\n#include "FrameCost.h"'),
        ("uint64_t outBytes) {", "uint64_t outBytes,\n                              ::bloodrose::cost::Record& brCost) {"),
        ("    constexpr int top = 394,", "    brCost.stamp(brCost.exteriorBegin);\n    constexpr int top = 394,"),
        ("    const auto* movie = src", "    brCost.stamp(brCost.digestBegin);\n    const auto* movie = src"),
        ("""    if (std::find(kBootAnimationRgbDigests.begin(),kBootAnimationRgbDigests.end(),digest) ==
        kBootAnimationRgbDigests.end()) return ContentTint::Content;
    cover(movie,pitch,out,stride);""", """    static_assert(kBootAnimationRgbDigests.size() == 102);
    const auto hit = std::find(kBootAnimationRgbDigests.begin(),kBootAnimationRgbDigests.end(),digest);
    if (hit == kBootAnimationRgbDigests.end()) return ContentTint::Content;
    brCost.id = static_cast<int>(hit - kBootAnimationRgbDigests.begin());
    brCost.stamp(brCost.scaleBegin);
    cover(movie,pitch,out,stride);
    brCost.stamp(brCost.scaleEnd);"""),
    ])
    edit("DrmBuffer.cpp", [
        (old + " {", new + " {\n    brCost.stamp(brCost.copyBegin);"),
        ("destination.mPlanePitches[0], destination.mCopyDestinationBytes);",
         "destination.mPlanePitches[0], destination.mCopyDestinationBytes, brCost);"),
        ("    return copied && ended;", """    brCost.category = static_cast<unsigned>(decision);
    brCost.stamp(brCost.copyEnd);
    return copied && ended;"""),
    ])
    edit("DrmDisplay.cpp", [
        ('#include "BloodRoseTrace.h"', '#include "BloodRoseTrace.h"\n#include "FrameCost.h"'),
        ("    const std::shared_ptr<DrmBuffer>& buffer) {\n  BRHWC_TRACE_CALL();",
         """    const std::shared_ptr<DrmBuffer>& buffer) {
    ::bloodrose::cost::Record brCost;
    brCost.begin(mSimpleDrm && buffer->mSimpleDrmCopy);
  BRHWC_TRACE_CALL();"""),
        ("        const int brWaitRc =", """        brCost.fence = inSyncFd.get() >= 0 ? 1u : 0u;
        brCost.stamp(brCost.waitBegin);
        const int brWaitRc ="""),
        ('        BRHWC_TRACE("phase=display.fence.end', '        brCost.stamp(brCost.waitEnd);\n        BRHWC_TRACE("phase=display.fence.end'),
        ("buffer->copySimpleDrmClientTarget(*output)", "buffer->copySimpleDrmClientTarget(*output, brCost)"),
        ("        brCommitted = request->Commit(drmFd);", """        brCost.stamp(brCost.commitBegin);
        brCommitted = request->Commit(drmFd);
        brCost.stamp(brCost.commitEnd);"""),
        ("    mScanout.presented(output, canRecycle);", """    mScanout.presented(output, canRecycle);
    if (brCost.number) {
        const int saved = errno;
        ALOGI("BRHWCOST/1 n=%u id=%d c=%u f=%u ns=%llu,%llu,%llu,%llu,%llu,%llu,%llu,%llu,%llu,%llu,%llu",
              brCost.number, brCost.id, brCost.category, brCost.fence,
              brCost.flushBegin, brCost.waitBegin, brCost.waitEnd, brCost.copyBegin,
              brCost.exteriorBegin, brCost.digestBegin, brCost.scaleBegin, brCost.scaleEnd,
              brCost.copyEnd, brCost.commitBegin, brCost.commitEnd);
        errno = saved;
    }"""),
    ])
