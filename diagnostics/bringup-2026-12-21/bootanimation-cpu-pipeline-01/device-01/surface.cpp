// SPDX-License-Identifier: Apache-2.0
// CPH2205 kernel #22 recovery diagnostic. The platform interfaces
// below are private to the pinned Motorola build, not NDK interfaces.
#include <android/log.h>
#include <android/native_window.h>
#include <android/surface_control.h>
#include <errno.h>
#include <inttypes.h>
#include <stdint.h>
#include <string.h>
#include <sys/utsname.h>

extern "C" {
#include "pipeline.h"
int br_play_surface(ANativeWindow *, unsigned, uint64_t, void (*)(void *,const br_event *));
}

#define LOG(...) __android_log_print(ANDROID_LOG_INFO,"BloodRoseCPU",__VA_ARGS__)

namespace android {
// Opaque references to this build's RefBase-first objects. sp is returned via
// the indirect result register. No copies, manually constructed services or
// non-null IBinder parents are permitted by this adapter.
struct RefBase { void decStrong(const void *) const; };
template <class T> struct sp {
    T *ptr = nullptr;
    sp() = default;
    sp(const sp &) = delete;
    sp &operator=(const sp &) = delete;
    ~sp() { if (ptr) reinterpret_cast<const RefBase *>(ptr)->decStrong(this); }
};
struct String8 {
    explicit String8(const char *);
    ~String8();
    String8(const String8 &) = delete;
    void *data;
};
namespace gui {
struct LayerMetadata {
    LayerMetadata();
    LayerMetadata(const LayerMetadata &) = delete;
    // Only the empty, moved-from metadata is destroyed here. createSurface
    // moves the map into its own instance before creating the layer.
    ~LayerMetadata() {}
    alignas(8) unsigned char storage[48];
};
}
namespace ui { struct LayerStack { uint32_t id; }; }
struct IBinder;
struct Surface;
struct SurfaceControl { sp<Surface> getSurface(); };
struct ProcessState {
    static sp<ProcessState> self();
    void startThreadPool();
};
struct SurfaceComposerClient {
    static sp<SurfaceComposerClient> getDefault();
    int initCheck() const;
    sp<SurfaceControl> createSurface(const String8 &, unsigned, unsigned, int, int,
                                    const sp<IBinder> &,gui::LayerMetadata,unsigned *);
    struct Transaction {
        Transaction &setLayerStack(const sp<SurfaceControl> &,ui::LayerStack);
        Transaction &setLayer(const sp<SurfaceControl> &,int);
        Transaction &show(const sp<SurfaceControl> &);
        int apply(bool,bool);
    };
};
static_assert(sizeof(sp<Surface>)==8 && sizeof(gui::LayerMetadata)==48 && sizeof(String8)==8);
}

static void onFrame(void *,const br_event *event) {
    if (event->number < 128)
        LOG("BRPLAYER/1 n=%" PRIu64 " id=%u ns=%" PRIu64 ",%" PRIu64 ",%" PRIu64 ",%" PRIu64 ",%" PRIu64,
            event->number,event->id,event->decode_start,event->ready,event->due,
            event->post_start,event->post_end);
}

static int play() {
    using namespace android;
    auto process = ProcessState::self();
    if (!process.ptr) return ENODEV;
    process.ptr->startThreadPool();
    auto client = SurfaceComposerClient::getDefault();
    if (!client.ptr || client.ptr->initCheck()) return ENOTCONN;
    constexpr int opaque = 0x400;
    const sp<IBinder> noParent;
    auto layer = client.ptr->createSurface(String8("BootAnimation"),1080,2400,
        WINDOW_FORMAT_RGBX_8888,opaque,noParent,gui::LayerMetadata(),nullptr);
    if (!layer.ptr) return ENOENT;
    auto *raw = ASurfaceTransaction_create();
    if (!raw) return ENOMEM;
    auto *t = reinterpret_cast<SurfaceComposerClient::Transaction *>(raw);
    t->setLayerStack(layer,{0});
    t->setLayer(layer,0x40000000);
    t->show(layer);
    const int status = t->apply(false,false);
    ASurfaceTransaction_delete(raw);
    if (status) return EIO;
    auto surface = layer.ptr->getSurface();
    if (!surface.ptr) return ENXIO;
    // libbootanimation.so passes Surface+16 to EGL on this donor. Check
    // android_native_base_t::magic before calling any native window code.
    auto *base = reinterpret_cast<unsigned char *>(surface.ptr) + 16;
    uint32_t magic;
    memcpy(&magic,base,sizeof(magic));
    if (magic != 0x5f776e64u) return EPROTO;
    auto *window = reinterpret_cast<ANativeWindow *>(base);
    int w=ANativeWindow_getWidth(window),h=ANativeWindow_getHeight(window);
    int fmt=ANativeWindow_getFormat(window);
    LOG("BRPLAYER/1 stage=window w=%d h=%d fmt=%d",w,h,fmt);
    if (w!=1080 || h!=2400 || (fmt!=WINDOW_FORMAT_RGBA_8888 && fmt!=WINDOW_FORMAT_RGBX_8888))
        return EINVAL;
    return br_play_surface(window,4,0,onFrame);
}
int main() {
    struct utsname kernel;
    if (uname(&kernel) || strcmp(kernel.sysname,"Linux") || strcmp(kernel.machine,"aarch64") ||
        strcmp(kernel.release,"6.6.89-cph2205-lab-gebbf6177d5ae-dirty") || strcmp(kernel.version,"#22 SMP PREEMPT Thu Jan 1 00:00:00 UTC 1970")) return EPERM;
    LOG("BRPLAYER/1 stage=start");
    const int result=play();
    LOG("BRPLAYER/1 stage=exit result=%d",result);
    return result;
}
