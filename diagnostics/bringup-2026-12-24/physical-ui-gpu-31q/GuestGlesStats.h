// SPDX-License-Identifier: Apache-2.0
// Included in the anonymous namespace after GetBufferSpec().
// One lock per mapper buffer, retained until GLES readback is complete.
// Neither pointers nor buffer contents are logged or exported.
struct BrBackend { br_retained_fn fn; int error; };
static BrBackend BrLoadComposer() {
    if (access("/dev/dri/renderD128", R_OK | W_OK) != 0) return {nullptr,17};
    void* lib = dlopen("/vendor/lib64/libbr_gles.so", RTLD_LOCAL | RTLD_NOW);
    if (!lib) {
        ALOGW("BRGLES vendor backend unavailable");
        return {nullptr,18};
    }
    auto fn=reinterpret_cast<br_retained_fn>(dlsym(lib, "br_compose_retained_v2"));
    return {fn,fn?0:19};
}

static size_t BrPlaneSize(GrallocBuffer& b) {
    auto planes = b.GetPlaneLayouts();
    if (!planes || planes->size() != 1) return 0;
    const auto& p = planes->front();
    if (p.offsetInBytes != 0 || p.totalSizeInBytes <= 0 || p.totalSizeInBytes > (128LL << 20)) return 0;
    return static_cast<size_t>(p.totalSizeInBytes);
}

// The existing 720x1612 movie goes straight to the tested vectorized
// path. Never request a system boot property from a vendor HAL. This
// conservative check only selects a fallback and never modifies pixels.
static bool BrPossibleMovie(const br_target& frame) {
    if (!br_validate(&frame)) return false;
    for (unsigned i=0;i<frame.count;++i) {
        const auto& p=frame.layers[i];
        if ((p.format!=BR_RGBA && p.format!=BR_RGBX) || p.transform) continue;
        if (p.sw==720 && p.sh==1612) return true;
        if (p.sw!=1080 || p.sh!=2400) continue;
        const auto* first=static_cast<const uint8_t*>(p.base)+p.sy*p.stride+4*p.sx;
        bool outsideBlack=true;
        for (int y : {240,580,1040,1560,1860,2160}) {
            const auto* row=first+y*p.stride;
            for (int x : {45,120,960,1035}) {
                const auto* pix=row+4*x;
                if (pix[0] || pix[1] || pix[2]) outsideBlack=false;
            }
        }
        if (outsideBlack) return true;
    }
    return false;
}
static uint64_t BrNanos() {
    timespec ts{};
    if (clock_gettime(CLOCK_MONOTONIC,&ts)) return 0;
    return uint64_t(ts.tv_sec)*1000000000u+uint64_t(ts.tv_nsec);
}
// Called only after a successful flush on the primary, non-virtual display.
// The observer filters this one tag and exports only bounded status fields.
static void BrPresented(int rc, unsigned layers, uint64_t ns, const br_retained& rows) {
    static std::atomic<uint64_t> avoided{0};
    static std::atomic<unsigned> shown{0}, multi{0}, lastErr{0}, fallback{0}, startup{0};
    static std::atomic<uint64_t> cost{0}, lastLog{0};
    unsigned index;
    if (rc==BR_DONE) {
        if (layers>1) multi.fetch_add(1);
        cost.fetch_add(ns);
        // Count final CPU copies only, after a successful flush. BrTryLayers
        // accepts only the primary 1080x2400 composition geometry.
        if (BrRetainedOutput::valid(rows,2400))
            avoided.fetch_add(2400-(rows.limit-rows.first));
        index=shown.fetch_add(1)+1;
    } else {
        // Keep the startup result visible even if later frames were CLIENT.
        if (rc>=32 || rc==BR_EGL || (rc>=BR_DRIVER && rc<=BR_CHECK))
            startup.store(static_cast<unsigned>(rc));
        lastErr.store(static_cast<unsigned>(rc));
        index=fallback.fetch_add(1)+1;
    }
    uint64_t now=BrNanos();
    if (index>4 && (index&(index-1)) && now-lastLog.load()<1000000000u) return;
    lastLog.store(now);
    unsigned count=shown.load();
    unsigned ms=count?static_cast<unsigned>(cost.load()/count/1000000):0;
    unsigned reason=(!count && startup.load())?startup.load():lastErr.load();
    uint64_t rowsSaved=avoided.load();
    uint64_t allRows=uint64_t(count)*2400;
    unsigned bucket=count && rowsSaved<allRows ? 1+unsigned((rowsSaved*50)/allRows) : 0;
    __android_log_print(ANDROID_LOG_INFO,"BloodRoseGLES","br31q %u %u %u %u %u %u",
                        count,multi.load(),reason,ms,fallback.load(),bucket);
}

static int BrTryLayers(Gralloc& gralloc, const std::vector<Layer*>& layers,
                        GrallocBuffer& destination, uint8_t* base,
                        uint32_t width, uint32_t height, uint32_t pitch, br_retained& update) {
    if (width != 1080 || height != 2400 || pitch < width*4 || pitch>BR_DIM*8 ||
        !base || layers.empty() || layers.size()>BR_LIMIT) return 16;
    for (Layer* layer : layers) {
        if (!layer) return 16;
        auto type = layer->getCompositionType();
        if (type != Composition::SOLID_COLOR && type != Composition::DEVICE) return 16;
    }
    static const auto compose = BrLoadComposer();
    if (!compose.fn) return compose.error;
    const auto fmt = destination.GetDrmFormat();
    if (!fmt || (*fmt != DRM_FORMAT_ABGR8888 && *fmt != DRM_FORMAT_XBGR8888)) return 20;
    br_target out{};
    out.abi = BR_ABI;
    out.width = static_cast<int32_t>(width);
    out.height = static_cast<int32_t>(height);
    out.stride = static_cast<int32_t>(pitch);
    out.base = base;
    out.length = BrPlaneSize(destination);
    if (!out.length) return 20;
    std::optional<GrallocBuffer> inputs[BR_LIMIT];
    std::optional<GrallocBufferView> locks[BR_LIMIT];
    bool texture = false;
    for (Layer* layer : layers) {
        const auto frame = layer->getDisplayFrame();
        if (frame.right <= frame.left || frame.bottom <= frame.top ||
            frame.left < -BR_DIM || frame.top < -BR_DIM ||
            frame.right > BR_DIM || frame.bottom > BR_DIM) return 22;
        const auto index = out.count++;
        auto& plane = out.layers[index];
        plane.x = frame.left;
        plane.y = frame.top;
        plane.w = frame.right - frame.left;
        plane.h = frame.bottom - frame.top;
        plane.opacity = layer->getPlaneAlpha();
        switch (layer->getBlendMode()) {
            case common::BlendMode::NONE: plane.blend=BR_REPLACE; break;
            case common::BlendMode::PREMULTIPLIED: plane.blend=BR_PREMULT; break;
            case common::BlendMode::COVERAGE: plane.blend=BR_COVERAGE; break;
            default: return 21;
        }
        if (layer->getCompositionType() == Composition::SOLID_COLOR) {
            auto color = layer->getColor();
            plane.format = BR_SOLID;
            plane.rgba[0] = color.r; plane.rgba[1] = color.g;
            plane.rgba[2] = color.b; plane.rgba[3] = color.a;
            continue;
        }
        auto crop = layer->getSourceCropInt();
        if (crop.left<0 || crop.top<0 || crop.right<=crop.left || crop.bottom<=crop.top ||
            crop.right>BR_DIM || crop.bottom>BR_DIM) return 23;
        auto handle = layer->waitAndGetBuffer();
        if (!handle) return 24;
        auto& b=inputs[index];
        auto& v=locks[index];
        b=gralloc.Import(handle);
        if (!b || !b->BrReadable()) return 25;
        plane.length = BrPlaneSize(*b);
        if (!plane.length) return 26;
        v=b->Lock();
        if (!v) return 27;
        auto spec=GetBufferSpec(*b,*v,crop);
        if (!spec) return 28;
        switch (spec->drmFormat) {
            case DRM_FORMAT_ABGR8888: plane.format=BR_RGBA; break;
            case DRM_FORMAT_XBGR8888: plane.format=BR_RGBX; break;
            case DRM_FORMAT_RGB565: plane.format=BR_565; break;
            default: return 28;
        }
        plane.base=spec->buffer;
        plane.width=spec->width;
        plane.height=spec->height;
        plane.stride=spec->strideBytes;
        plane.sx=spec->cropX; plane.sy=spec->cropY;
        plane.sw=spec->cropWidth; plane.sh=spec->cropHeight;
        plane.transform=static_cast<int32_t>(layer->getTransform());
        texture=true;
    }
    if (!texture) return 29;
    if (BrPossibleMovie(out)) return -1;
    int rc=compose.fn(&out,&update);
    return rc==BR_DONE && !BrRetainedOutput::valid(update,height) ? 28 : rc;
}
