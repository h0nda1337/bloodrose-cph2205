// SPDX-License-Identifier: Apache-2.0
// Exercise the exact Android entry method with a simulated DMA synchronizer.
#include <atomic>
#include <cassert>
#include <cerrno>
#include <fstream>
#include <string>
#include <vector>
#include <linux/dma-buf.h>
#include <sys/ioctl.h>
#include "DirectMovieCover.h"
using namespace bloodrose::palette;
namespace android::base {
std::string GetProperty(const char*, const char*) { return std::string(kSystemFingerprint); }
}
namespace bloodrose::diagnostic {
bool FirstThree(std::atomic<unsigned>&) { return true; }
}
#define DRM_FORMAT_MOD_LINEAR 0
#define BRHWC_TRACE_CALL() ((void)0)
#define BRHWC_TRACE(...) ((void)0)
#define ALOGI(fmt, category, ...) do { decisionLog = category; } while(false)
#define ALOGE(...) ((void)0)
static std::string decisionLog;
static int calls, fail;
struct DrmBuffer {
    struct FD { int get() {return 50;} } mCopySourceFd;
    bool mSimpleDrmCopy = true;
    uint32_t mWidth = 1080, mHeight = 2400, mCopySourceOffset = 9, mCopySourcePitch = 4335;
    uint32_t mDrmFormat = kXrgb8888, mPlanePitches[1] = {4371};
    uint64_t mCopySourceBytes = 0, mCopyDestinationBytes = 0;
    void* mCopySourceMap = nullptr;
    void* mCopyDestinationMap = nullptr;
    bool copySimpleDrmClientTarget(DrmBuffer& destination);
};
int fake_sync(int fd, unsigned long op, dma_buf_sync* sync) {
    assert(fd == 50 && op == DMA_BUF_IOCTL_SYNC && calls < 2);
    assert(sync->flags == (DMA_BUF_SYNC_READ | (calls ? DMA_BUF_SYNC_END : DMA_BUF_SYNC_START)));
    return (++calls == fail) ? -1 : 0;
}
#define ioctl fake_sync
#include "method.generated.inc"
#undef ioctl

int main(int argc, char** argv) {
    assert(argc == 2);
    DrmBuffer src, dst;
    src.mCopySourceBytes = 9 + 2399*4335 + 4320;
    dst.mCopyDestinationBytes = 2399*4371 + 4320;
    std::vector<uint8_t> in(src.mCopySourceBytes);
    std::vector<uint8_t> out(dst.mCopyDestinationBytes+21,0xbd);
    std::ifstream reader(argv[1],std::ios::binary);
    assert(reader.read(reinterpret_cast<char*>(in.data()), in.size()));
    const auto original = in, originalOut = out;
    src.mCopySourceMap = in.data();
    dst.mCopyDestinationMap = out.data()+7;
    auto check = [&](int error, bool success, int expectedCalls) {
        std::fill(out.begin(),out.end(),0xbd);
        calls=0; fail=error; decisionLog.clear();
        assert(src.copySimpleDrmClientTarget(dst) == success);
        assert(calls == expectedCalls);
        if (!success || !expectedCalls) assert(decisionLog.empty());
        if (!expectedCalls || (!success && error!=2)) assert(out==originalOut);
    };
    auto reference = [&](ContentTint expected) {
        auto golden = originalOut;
        assert(ranchu::simpledrm::AbgrToXrgb(in.data(),in.size(),4335,9,golden.data()+7,
            dst.mCopyDestinationBytes,4371,1080,2400));
        assert(TintKnownXrgbMovie(golden.data()+7,dst.mCopyDestinationBytes,1080,2400,
            4371,kXrgb8888,0,kSystemFingerprint) == expected);
        check(0,true,2);
        assert(out == golden);
    };
    reference(ContentTint::Covered);
    assert(decisionLog == "swap_rb_exact_movie_cover");
    check(1,false,1);
    check(2,false,2);
    --src.mCopySourceBytes; check(0,false,2); ++src.mCopySourceBytes;
    --dst.mCopyDestinationBytes; check(0,false,2); ++dst.mCopyDestinationBytes;
    src.mSimpleDrmCopy=false;check(0,true,0);src.mSimpleDrmCopy=true;
    assert(in==original);
    for (int i: {9, 9+394*4335+179*4+2, 9+2005*4335+900*4, int(in.size())-2}) {
        in[i]^=1;
        reference(ContentTint::Exterior);
        assert(decisionLog=="untinted_exterior");
        in[i]^=1;
    }
    in[9+394*4335+180*4]^=1;
    reference(ContentTint::Content);
    assert(decisionLog=="untinted_rgb");
}
