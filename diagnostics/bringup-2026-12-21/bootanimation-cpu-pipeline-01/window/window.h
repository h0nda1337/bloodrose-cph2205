/* SPDX-License-Identifier: Apache-2.0 */
#ifndef BLOODROSE_CPU_WINDOW_H
#define BLOODROSE_CPU_WINDOW_H

#include <stddef.h>

#ifdef __cplusplus
extern "C" {
#endif

/* Each result is 0 on success, negative on failure. Buffers do not overlap.
 * rgba is always 720*1612*4 tightly packed bytes, valid only on success.
 * Each worker owns its own compressed input and destination during decode. */
int br_decode(void *unused, const unsigned char *png, size_t bytes, unsigned char *rgba);

/* Render 1080x2400 pixels into a buffer with stride_pixels*2400*4 bytes.
 * Caller supplies a validated opaque image. Row padding is left intact. */
int br_center(unsigned char *dst, size_t stride_pixels, const unsigned char *rgba);

/* The presenter owns the ANativeWindow reference and serializes posts.
 * id is for the caller's bookkeeping only. No pointers are retained. */
int br_post(void *window, const unsigned char *rgba, unsigned id);

#ifdef __cplusplus
}
#endif
#endif
