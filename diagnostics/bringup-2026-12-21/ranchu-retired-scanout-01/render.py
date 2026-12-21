"""Separate source ownership from the bounded simpledrm destination pair."""
from hashlib import sha256
from pathlib import Path
import shutil

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
PROFILE = ROOT / "ranchu-bootanimation-cover-profile-01/artifacts-01"
SOURCE = Path("/opt/bloodrose/build/ranchu-bootanimation-scanout-palette-17088453-01/source/goldfish-opengl/system/hwc3")


def replace(text,before,after):
    if text.count(before)!=1:
        raise ValueError(f"Unexpected source anchor {before!r}")
    return text.replace(before,after)


def render(target):
    shutil.copytree(SOURCE,target)
    for name in ("DrmBuffer.cpp","BootScanoutPalette.h","BootMovieCover.h","MovieSystemSha256.h"):
        shutil.copy2(PROFILE/"review-source"/name,target/name)
    shutil.copy2(HERE/"RetiredScanout.h",target)
    def edit(name,changes):
        p=target/name
        source=p.read_text()
        for before,after in changes:
            source=replace(source,before,after)
        p.write_text(source)

    edit("DrmClient.h",[("    friend class DrmBuffer;","""    friend class DrmBuffer;
    friend class DrmDisplay;
    std::shared_ptr<DrmBuffer> createSimpleDrmScanout(uint32_t width, uint32_t height);""")])
    edit("DrmBuffer.h",[("bool copySimpleDrmClientTarget();","bool copySimpleDrmClientTarget(DrmBuffer& destination);")])
    edit("DrmBuffer.cpp",[
        ("bool DrmBuffer::copySimpleDrmClientTarget()","bool DrmBuffer::copySimpleDrmClientTarget(DrmBuffer& destination)"),
        ("static_cast<uint8_t*>(mCopyDestinationMap), mCopyDestinationBytes,\n        mPlanePitches[0]",
         "static_cast<uint8_t*>(destination.mCopyDestinationMap), destination.mCopyDestinationBytes,\n        destination.mPlanePitches[0]"),
        ("static_cast<uint8_t*>(mCopyDestinationMap), mCopyDestinationBytes,\n            mWidth, mHeight, mPlanePitches[0], mDrmFormat",
         "static_cast<uint8_t*>(destination.mCopyDestinationMap), destination.mCopyDestinationBytes,\n            mWidth, mHeight, destination.mPlanePitches[0], destination.mDrmFormat"),
        ("names[category], mWidth, mHeight, mPlanePitches[0], mDrmFormat",
         "names[category], mWidth, mHeight, destination.mPlanePitches[0], destination.mDrmFormat")])

    p=target/"DrmClient.cpp"
    source=p.read_text()
    start=source.index("    drm_mode_create_dumb create = {};")
    end=source.index("\n}",start)
    create=source[start:end]
    if create.count("return std::make_tuple(HWC3::Error::NoResources, nullptr);")!=5:
        raise ValueError("Unexpected allocation cleanup")
    create=create.replace("return std::make_tuple(HWC3::Error::NoResources, nullptr);","return nullptr;")
    create=replace(create,"return std::make_tuple(HWC3::Error::None, buffer);","return buffer;")
    create=replace(create,"    mapped = mmap","    void* mapped = mmap")
    create=create.replace("cros->width","width").replace("cros->height","height")
    p.write_text(source[:start]+"""    return std::make_tuple(HWC3::Error::None, buffer);
}

std::shared_ptr<DrmBuffer> DrmClient::createSimpleDrmScanout(uint32_t width, uint32_t height) {
    BRHWC_TRACE_CALL();
    auto buffer = std::shared_ptr<DrmBuffer>(new DrmBuffer(*this));
    buffer->mSimpleDrmCopy = true;
    buffer->mWidth = width;
    buffer->mHeight = height;
    buffer->mDrmFormat = DRM_FORMAT_XRGB8888;
"""+create+source[end:])

    edit("DrmDisplay.h",[('#include "DrmBuffer.h"','#include "DrmBuffer.h"\n#include "RetiredScanout.h"'),
                         ('std::shared_ptr<DrmBuffer> mPreviousBuffer;',
                          '::ranchu::simpledrm::RetiredScanout<DrmBuffer> mScanout;')])
    edit("DrmDisplay.cpp",[
        ('#include "DrmAtomicRequest.h"','#include "DrmAtomicRequest.h"\n#include "DrmClient.h"'),
        ('buffer->mHeight, buffer->mPlanePitches[0], buffer->mDrmFormat);',
         'buffer->mHeight, buffer->mSimpleDrmCopy ? buffer->mCopySourcePitch : buffer->mPlanePitches[0], buffer->mDrmFormat);'),
        ('    int flushFenceFd = -1;', '''    // Imports retain their original FB. Owned ABGR sources get a separate destination.
    std::shared_ptr<DrmBuffer> output = buffer;
    int flushFenceFd = -1;'''),
        ('''        if (!buffer->copySimpleDrmClientTarget()) {
            return std::make_tuple(HWC3::Error::NoResources, ::android::base::unique_fd());
        }
        if (!mPreviousBuffer)''', '''        if (buffer->mSimpleDrmCopy) {
            output = mScanout.writable(
                [&](const DrmBuffer& item) {
                    return item.mWidth == buffer->mWidth && item.mHeight == buffer->mHeight;
                },
                [&] { return buffer->mDrmClient.createSimpleDrmScanout(buffer->mWidth, buffer->mHeight); });
            if (!output || !buffer->copySimpleDrmClientTarget(*output)) {
                return std::make_tuple(HWC3::Error::NoResources, ::android::base::unique_fd());
            }
        }
        if (!mScanout.active())'''),
        ('*buffer->mDrmFramebuffer','*output->mDrmFramebuffer'),
        ('    mPreviousBuffer = buffer;', '''    const auto& previouslyActive = mScanout.active();
    const bool canRecycle = mSimpleDrm && previouslyActive && previouslyActive->mSimpleDrmCopy;
    mScanout.presented(output, canRecycle);'''),
        ('    mPreviousBuffer.reset();','    mScanout.disconnected(okay || !mSimpleDrm);')])
    # Do not try a partial plane disable if either property could not be installed.
    p=target/"DrmDisplay.cpp"
    src=p.read_text()
    index=src.index("bool DrmDisplay::onDisconnect")
    p.write_text(src[:index]+replace(src[index:],"    okay &= request->Commit(drmFd);",
        "    if (mSimpleDrm) okay = okay && request->Commit(drmFd);\n    else okay &= request->Commit(drmFd);"))

    return [name for name in ("RetiredScanout.h","DrmBuffer.cpp","DrmBuffer.h","DrmDisplay.cpp","DrmDisplay.h",
                              "DrmClient.cpp","DrmClient.h") if (target/name).is_file()]
