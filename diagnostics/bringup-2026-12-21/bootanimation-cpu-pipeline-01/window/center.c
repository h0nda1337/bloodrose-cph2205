/* SPDX-License-Identifier: Apache-2.0 */
#include "window.h"

#include <errno.h>
#include <stdint.h>
#include <string.h>

enum { W = 1080, H = 2400, MW = 720, MH = 1612, X = (W - MW) / 2, Y = (H - MH) / 2 };
_Static_assert(X == 180 && Y == 394, "Unexpected movie placement");

static inline void black(unsigned char *row, size_t pixels)
{
    static const unsigned char opaque[4] = {0, 0, 0, 255};
    for (size_t x = 0; x < pixels; ++x)
        memcpy(row + 4*x, opaque, sizeof(opaque));
}

int br_center(unsigned char *dst, size_t stride_pixels, const unsigned char *rgba)
{
    if (!dst || !rgba || stride_pixels < W)
        return -EINVAL;
    /* Match the composer's maximum accepted client target size. */
    if (stride_pixels > (64u * 1024u * 1024u) / (H * 4u))
        return -EOVERFLOW;
    const size_t stride = stride_pixels * 4;
    const uintptr_t d = (uintptr_t)dst, s = (uintptr_t)rgba;
    const size_t dst_bytes = H * stride, src_bytes = MW * MH * 4u;
    if (d > UINTPTR_MAX - dst_bytes || s > UINTPTR_MAX - src_bytes)
        return -EOVERFLOW;
    if (d < s + src_bytes && s < d + dst_bytes)
        return -EINVAL;
    for (size_t y = 0; y < Y; ++y)
        black(dst + y * stride, W);
    for (size_t y = 0; y < MH; ++y) {
        unsigned char *out = dst + (y + Y) * stride;
        black(out, X);
        memcpy(out + X * 4u, rgba + y * MW * 4u, MW * 4u);
        black(out + (X + MW) * 4u, W - X - MW);
    }
    for (size_t y = Y + MH; y < H; ++y)
        black(dst + y * stride, W);
    return 0;
}
