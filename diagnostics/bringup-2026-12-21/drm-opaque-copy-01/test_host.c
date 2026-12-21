/* SPDX-License-Identifier: GPL-2.0-only */
/* The reference alpha transform, new helper, dispatcher and timing publisher
 * come from the real sources. Replace the WC mapping by guarded ordinary RAM.
 */
#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
typedef uint64_t u64;
typedef uint32_t u32;
typedef uint16_t u16;
typedef u32 __le32;
#define le32_to_cpu(x) (x)
#define cpu_to_le32(x) (x)
#define GENMASK(high, low) ((UINT32_MAX >> (31-(high))) & (UINT32_MAX << (low)))
#include "reference.h"

#define __iomem
#define noinline __attribute__((noinline))
#define IS_ALIGNED(x,n) (!((x) & ((n)-1)))
#define PAGE_SIZE 4096
#define READ_ONCE(x) (x)
#define WRITE_ONCE(x,y) ((x) = (y))
#define DEFINE_SPINLOCK(name) int name
#define spin_lock_irqsave(lock, flags) ((void)(lock), (flags) = 0)
#define spin_unlock_irqrestore(lock, flags) ((void)(lock), (void)(flags))
#define DRM_FORMAT_MOD_LINEAR 0
#define DRM_FORMAT_XRGB8888 0x34325258u
#define DRM_FORMAT_ARGB8888 0x34325241u
struct drm_rect { int x1, y1, x2, y2; };
struct fmt { u32 format, num_planes; };
struct iosys_map { union { void *vaddr; void *vaddr_iomem; }; bool is_iomem; };
struct obj { size_t size; void *import_attach; };
struct drm_framebuffer {
    unsigned width, height, pitches[1], offsets[1];
    u64 modifier;
    struct fmt *format;
    struct obj *obj[1];
};
struct simpledrm_device {
    bool br_cadence_enabled;
    struct { unsigned hdisplay, vdisplay; } mode;
    unsigned pitch;
    struct fmt *format;
    struct iosys_map screen_base;
};
struct shadow { struct iosys_map data[1]; };
static u64 now;
static unsigned stores, fallbacks;
static inline u64 ktime_get_ns(void) { return now += 100; }
static inline void __raw_writeq(u64 value, u64 *out) { ++stores; *out = value; }
#include "implementation.h"

enum { WIDTH = 1080, HEIGHT = 2400, PITCH = 4320, WC = 4352, GUARD = 64 };
static const struct drm_rect full = {0, 0, WIDTH, HEIGHT};
static unsigned char *source, *destination, *expected;
static unsigned rejected;

static void reference(unsigned char *out, unsigned dp, const unsigned char *in,
                      unsigned sp, struct drm_rect area) {
    for (int y = area.y1; y < area.y2; ++y)
        drm_fb_xrgb8888_to_argb8888_line(out + dp * (y - area.y1), in + y * sp + 4 * area.x1,
                                         area.x2 - area.x1);
}

static void drm_fb_blit(struct iosys_map *dst, unsigned *pitch, u32 format,
                        struct iosys_map *src, struct drm_framebuffer *fb, struct drm_rect *damage) {
    assert(format == DRM_FORMAT_ARGB8888 && fb->format->format == DRM_FORMAT_XRGB8888);
    ++fallbacks;
    reference(dst->vaddr_iomem, *pitch, src->vaddr, fb->pitches[0], *damage);
}

static void dispatch(struct simpledrm_device *sdev, struct drm_framebuffer *fb, struct shadow *shadow_plane_state,
                     struct drm_rect *rects, unsigned count, bool timing) {
    struct br_phase_update phase = {0};
    for (unsigned i = 0; i < count; ++i) {
        struct drm_rect damage = rects[i], dst_clip = damage;
        struct iosys_map dst = sdev->screen_base;
        dst.vaddr_iomem = destination + damage.y1 * sdev->pitch + damage.x1 * 4;
        u64 start_ns = timing ? ktime_get_ns() : 0;
#include "dispatch.h"
    }
    if (timing) br_cadence_copied(sdev, &phase);
}

static void verify_options(struct simpledrm_device device, struct drm_framebuffer fb, struct iosys_map src) {
    struct iosys_map dst = device.screen_base;
    struct drm_rect damage = full, clip = full;
    unsigned last = stores;
#define REJECT(field, value) do { \
    __typeof__(field) saved = (field); (field) = (value); \
    assert(!br_opaque_frame(&device, &fb, &src, &dst, &damage, &clip) && stores == last); \
    (field) = saved; ++rejected; \
} while (0)
    REJECT(device.br_cadence_enabled, false);
    REJECT(damage.x1, -1); REJECT(damage.y1, 1); REJECT(damage.x2, 1079); REJECT(damage.y2, 2401);
    REJECT(clip.x1, 1); REJECT(clip.y1, -1); REJECT(clip.x2, 1081); REJECT(clip.y2, 0);
    REJECT(device.mode.hdisplay, 1920); REJECT(device.mode.vdisplay, 2399);
    REJECT(device.pitch, 4320); REJECT(device.pitch, 4351); REJECT(device.pitch, 4384);
    REJECT(device.format->format, DRM_FORMAT_XRGB8888);
    REJECT(device.screen_base.is_iomem, false); REJECT(dst.is_iomem, false);
    REJECT(dst.vaddr_iomem, NULL); REJECT(dst.vaddr_iomem, destination+8);
    device.screen_base.vaddr_iomem = destination+4;
    REJECT(dst.vaddr_iomem, destination+4); device.screen_base = dst;
    REJECT(fb.width, 1081); REJECT(fb.height, 2399);
    REJECT(fb.pitches[0], 4319); REJECT(fb.pitches[0], 4352);
    REJECT(fb.offsets[0], 4); REJECT(fb.modifier, 1);
    REJECT(fb.format->format, DRM_FORMAT_ARGB8888); REJECT(fb.format->num_planes, 2);
    REJECT(fb.obj[0], NULL); REJECT(fb.obj[0]->import_attach, source);
    REJECT(fb.obj[0]->size, PITCH * HEIGHT - 1);
    REJECT(src.is_iomem, true); REJECT(src.vaddr, NULL); REJECT(src.vaddr, source+4);
#undef REJECT
}

static void compare(void) {
    assert(!memcmp(destination-GUARD, expected-GUARD, WC*HEIGHT + 2*GUARD));
}

int main(void) {
    source = malloc(PITCH * HEIGHT);
    unsigned char *input_copy = malloc(PITCH * HEIGHT);
    unsigned char *a = malloc(WC * HEIGHT + 2 * GUARD);
    unsigned char *b = malloc(WC * HEIGHT + 2 * GUARD);
    assert(source && input_copy && a && b);
    destination = a + GUARD; expected = b + GUARD;
    memset(a, 0xa3, WC * HEIGHT + 2 * GUARD);
    memset(b, 0xa3, WC * HEIGHT + 2 * GUARD);
    struct fmt xrgb = {DRM_FORMAT_XRGB8888, 1}, argb = {DRM_FORMAT_ARGB8888, 1};
    struct obj object = { PITCH * HEIGHT, NULL };
    struct drm_framebuffer fb = { WIDTH, HEIGHT, {PITCH}, {0}, 0, &xrgb, {&object} };
    struct simpledrm_device device = { true, {WIDTH, HEIGHT}, WC, &argb, {{destination}, true} };
    struct shadow shadow = { { {{source}, false} } };
    br_cadence_owner = &device;
    verify_options(device, fb, shadow.data[0]);
    unsigned seed = 0x17629a8b;
    struct drm_rect all = full;
    for (unsigned i = 0; i < 4; ++i) {
        for (unsigned j = 0; j < PITCH*HEIGHT; ++j) {
            seed = seed*1664525 + 1013904223;
            source[j] = (unsigned char)(seed >> 24);
            if ((j & 3) == 3 && i < 3) source[j] = (unsigned char)(i == 0 ? 0 : i == 1 ? 255 : j/4);
        }
        memcpy(input_copy, source, PITCH * HEIGHT);
        reference(expected, WC, source, PITCH, full);
        dispatch(&device, &fb, &shadow, &all, 1, true);
        assert(stores == (i+1)*WIDTH*HEIGHT/2 && !fallbacks);
        assert(br_phases.clips[i] == 1 && br_phases.low[i] == 100 && !br_phases.high[i]);
        assert(!memcmp(input_copy, source, PITCH*HEIGHT));
        compare();
    }
    struct drm_rect parts[] = { {0,0,1,1}, {3,15,1079,2381}, {1079,2399,1080,2400} };
    memset(destination, 0x7e, WC*HEIGHT); memset(expected, 0x7e, WC*HEIGHT);
    for (unsigned i = 0; i < 3; ++i)
        reference(expected + parts[i].y1 * WC + parts[i].x1*4, WC, source, PITCH, parts[i]);
    dispatch(&device, &fb, &shadow, parts, 3, true);
    compare();
    struct drm_rect mixed1[] = {full, parts[0]}, mixed2[] = {parts[2], full};
    reference(expected, WC, source, PITCH, full);
    dispatch(&device, &fb, &shadow, mixed1, 2, true); compare();
    dispatch(&device, &fb, &shadow, mixed2, 2, true); compare();
    for (unsigned i = 4; i <= 6; ++i)
        assert(br_cadence_ns[i] && !br_phases.clips[i] && !br_phases.low[i] && !br_phases.high[i]);
    assert(fallbacks == 5 && br_cadence_count == 7 && br_phases.count == 7);
    dispatch(&device, &fb, &shadow, &all, 1, true);
    assert(br_phases.clips[7] == 1 && br_phases.low[7] == 100);
    dispatch(&device, &fb, &shadow, &all, 1, false);
    assert(stores == 8u * WIDTH * HEIGHT / 2 && br_cadence_count == 8 && fallbacks == 5);
    compare();
    free(input_copy); free(source); free(a); free(b);
    printf("{\"alpha_cases\":4,\"guarded_layout_rejections\":%u,\"mixed_orders\":2,"
           "\"generic_clips\":%u,\"optimized_frames\":8,\"non_timed_path\":true,"
           "\"guard_bytes_per_end\":64,\"row_padding_unchanged\":32,\"zero_marker_updates\":3}\n",
           rejected, fallbacks);
    return 0;
}
