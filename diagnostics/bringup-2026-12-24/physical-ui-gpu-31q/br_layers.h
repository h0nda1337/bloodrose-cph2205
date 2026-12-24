/* SPDX-License-Identifier: MIT
 * Stable private ABI between the vendor compositor and its optional EGL backend.
 * Pixels are borrowed only until compose() returns. No acquire fences or
 * buffer handles cross this boundary. All byte offsets use the real pitch.
 */
#ifndef BR_LAYERS_H
#define BR_LAYERS_H
#include <stdint.h>
#include <stddef.h>
#ifdef __cplusplus
extern "C" {
#endif
enum { BR_ABI = 0x42524701, BR_LIMIT=12, BR_DIM=4096 };
enum { BR_SOLID, BR_RGBA, BR_RGBX, BR_565 };
enum { BR_REPLACE, BR_PREMULT, BR_COVERAGE };
struct br_layer {
    const void *base;
    size_t length;
    int32_t format,blend,transform;
    int32_t width,height,stride;
    int32_t sx,sy,sw,sh;
    int32_t x,y,w,h;
    float rgba[4],opacity;
};
struct br_target {
    uint32_t abi,count;
    void *base;
    size_t length;
    int32_t width,height,stride;
    struct br_layer layers[BR_LIMIT];
};
enum br_status {
    BR_DONE=0, BR_BAD=1, BR_NO_DEVICE=2, BR_DRIVER=3, BR_EGL=4, BR_CONFIG=5,
    BR_CURRENT=6, BR_ID=7, BR_SHADER=8, BR_LIMITS=9, BR_STORAGE=10,
    BR_DRAW=11, BR_READ=12, BR_DETACH=13, BR_REJECTED=14, BR_CHECK=15
};
typedef int (*br_compose_fn)(const struct br_target *);
__attribute__((visibility("default"))) int br_compose_v1(const struct br_target *);
/* Retained output is opt-in. A nonzero serial is valid only for the same
 * exclusive composition buffer since the last acknowledged present. The
 * backend never retains the borrowed CPU address. On success it returns
 * the actual committed rows [first,limit) and a new serial. */
struct br_retained {
    uint64_t serial;
    int32_t first,limit;
};
typedef int (*br_retained_fn)(const struct br_target *, struct br_retained *);
__attribute__((visibility("default"))) int br_compose_retained_v2(
    const struct br_target *, struct br_retained *);
#ifdef __cplusplus
}
#endif
#endif
