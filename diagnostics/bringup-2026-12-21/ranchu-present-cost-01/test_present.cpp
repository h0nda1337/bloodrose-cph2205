// SPDX-License-Identifier: Apache-2.0
// Host stand-ins for Android interfaces. Emitted methods come from render_present.
#include "PresentCost.h"
#include <algorithm>
#include <array>
#include <cassert>
#include <cstdio>
#include <cstring>
#include <functional>
#include <memory>
#include <optional>
#include <tuple>
#include <unordered_map>
#include <vector>

#define BRHWC_TRACE_CALL() ((void)0)
#define BRHWC_TRACE(...) ((void)0)
#define DEBUG_LOG(...) ((void)0)
#define ALOGW(...) ((void)0)
#define ALOGE(...) ((void)0)
#define ALOGI(fmt,...) do { std::printf(fmt "\n", __VA_ARGS__); errno=EIO; } while(0)
namespace HWC3 { enum class Error { None,NoResources }; }
namespace android::base { using unique_fd=int; using borrowed_fd=int; }
using Err = HWC3::Error;
using namespace bloodrose::cost;
enum class Composition { CLIENT,DEVICE,SOLID_COLOR };
using Pixels = std::array<uint8_t,16>;
static Pixels input{11,22,33,44}, destination{};
static unsigned waits, locks, dstlocks;
// Empty mock calls can complete within one clock tick on virtualization hosts.
// Spend at least 2 us in each simulated operation to exercise valid durations.
static void measuredWork() {
    using Clock=std::chrono::steady_clock;
    const auto deadline=Clock::now()+std::chrono::microseconds(2);
    while (Clock::now()<deadline) {}
}
static std::function<void()> onWait;
enum class Fault { None, DstLock, Import, SrcLock, Transform, Commit };
static Fault failure;
struct GrallocBufferView {
    Pixels* buffer;
    std::optional<void*> Get() {return buffer->data();}
};
struct Layout { size_t totalSizeInBytes = sizeof(Pixels); };
struct GrallocBuffer {
    Pixels* buffer;
    std::optional<uint32_t> GetWidth() {return 2;}
    std::optional<uint32_t> GetHeight() {return 2;}
    std::optional<uint32_t> GetMonoPlanarStrideBytes() {return 8;}
    std::optional<GrallocBufferView> Lock() {
        measuredWork();
        const bool dest = buffer == &destination;
        ++(dest ? dstlocks : locks);
        if (failure == (dest ? Fault::DstLock : Fault::SrcLock)) return {};
        return GrallocBufferView{buffer};
    }
    std::optional<std::vector<Layout>> GetPlaneLayouts() {return std::vector<Layout>(1);}
};
struct Gralloc {
    std::optional<GrallocBuffer> Import(Pixels* p) {
        if (p == &input && failure == Fault::Import) return {};
        return GrallocBuffer{p};
    }
};
struct Layer {
    Composition type;
    unsigned getId() const {return 9;}
    Composition getCompositionType() const {return type;}
    Pixels* waitAndGetBuffer() { ++waits; measuredWork(); if (onWait) onWait(); return &input; }
};
struct Display {
    std::vector<Layer*> layers;
    const auto& getOrderedLayers() {return layers;}
    unsigned getId() {return 0;}
    Pixels* waitAndGetClientTargetBuffer() {++waits; measuredWork(); return &input;}
    bool hasColorTransform() {return failure == Fault::Transform;}
    int getColorTransform() {return 1;}
};
struct DrmBuffer { unsigned mDrmFramebuffer=7; bool mSimpleDrmCopy=false; };
struct Sink {
    std::tuple<Err,int> flush(int,int,const std::shared_ptr<DrmBuffer>&,const Present* brPresent) {
        Record brCost;
        brCost.begin(true);
        if (failure == Fault::Commit) return {Err::NoResources,-1};
        brCost.stamp(brCost.waitBegin);
        brCost.stamp(brCost.waitEnd);
        brCost.stamp(brCost.copyBegin);
        brCost.stamp(brCost.copyEnd);
        brCost.stamp(brCost.commitBegin);
        brCost.stamp(brCost.commitEnd);
        errno=EAGAIN;
#include "log.inc"
        assert(errno==EAGAIN);
        return {Err::None, 91};
    }
};
struct DrmClient {
    Sink sink;
    Sink* mDisplays[1] = {&sink};
    int mFd=42;
    std::tuple<Err,int> flushToDisplay(int,const std::shared_ptr<DrmBuffer>&,int,Present* = nullptr);
};
struct DisplayInfo {
    Pixels* compositionResultBuffer = &destination;
    std::shared_ptr<DrmBuffer> compositionResultDrmBuffer=std::make_shared<DrmBuffer>();
};
struct GuestFrameComposer {
    bool mPresentDisabled=false;
    Gralloc storage;
    Gralloc* mGralloc=&storage;
    DrmClient mDrmClient;
    std::unordered_map<int,DisplayInfo> mDisplayInfos{{0,{}}};
    Err presentDisplay(Display*,int*,std::unordered_map<int64_t,int>*);
    Err composeLayerInto(Layer* srcLayer,uint8_t*,uint32_t,uint32_t,uint32_t,uint32_t,Present& brPresent) {
        std::optional<GrallocBuffer> srcBufferOpt;
        std::optional<GrallocBufferView> srcBufferViewOpt;
        if (srcLayer->type == Composition::DEVICE) {
#include "layer.inc"
        }
        return Err::None;
    }
    Err applyColorTransformToRGBA(int,uint8_t*,uint32_t,uint32_t,uint32_t) {return Err::NoResources;}
};
#include "guest.inc"

int main() {
    GuestFrameComposer guest;
    Layer client{Composition::CLIENT}, layer{Composition::DEVICE}, solid{Composition::SOLID_COLOR};
    const auto submit = [&](std::vector<Layer*> source, Err expected=Err::None) {
        Display display{std::move(source)};
        int fence=-1;
        assert(guest.presentDisplay(&display,&fence,nullptr)==expected);
        assert(fence==(expected==Err::None && !guest.mPresentDisabled ? 91 : -1));
    };
    const auto direct = [&] {
        auto& info=guest.mDisplayInfos.at(0);
        auto [rc,fd]=guest.mDrmClient.flushToDisplay(0,info.compositionResultDrmBuffer,-1);
        assert(rc==Err::None && fd==91);
    };
    direct(); // n=1
    const auto original=input;
    submit({&client}); // n=2
    assert(input==original && destination==input && waits==1 && locks==1 && dstlocks==1);
    submit({&layer,&solid,&layer}); // n=3
    assert(waits==3 && locks==3 && dstlocks==2);
    submit({&solid}); // n=4
    submit({}); // n=5
    guest.mPresentDisabled=true;
    submit({&layer});
    guest.mPresentDisabled=false;
    for (auto f : {Fault::DstLock,Fault::Import,Fault::SrcLock,Fault::Transform,Fault::Commit}) {
        failure=f;
        submit({&layer}, Err::NoResources);
    }
    // Commit failed at n=6. All preceding failures returned before the DRM submit.
    failure=Fault::None;
    onWait=[&]{submit({&client});}; // n=7 inside the outer layer's wait
    submit({&layer}); // n=8
    onWait={};
    direct(); // n=9, no record leaked out of the nested path
    Present invalid;
    invalid.choose(3);
    invalid.destination(invalid.start());
    invalid.beginFlush();
    guest.mDrmClient.flushToDisplay(0,guest.mDisplayInfos.at(0).compositionResultDrmBuffer,-1,&invalid);
    assert(Record::sequence().load()==10);
    for (int i=0;i<132;++i) submit({&client});
    assert(Record::sequence().load()==128);
    assert(input==original && destination==input);
    return 0;
}
