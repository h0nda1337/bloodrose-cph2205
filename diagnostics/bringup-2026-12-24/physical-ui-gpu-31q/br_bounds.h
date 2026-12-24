/* SPDX-License-Identifier: MIT */
#ifndef BR_BOUNDS_H
#define BR_BOUNDS_H
#include "br_layers.h"
#include <math.h>

/* Linear, CPU-readable gralloc planes only. The last row need not include
 * trailing pitch bytes. Never ask GLES to read beyond the logical image. */
static inline int br_span(int w,int h,int pitch,size_t size,int pixel) {
    return w>0 && h>0 && w<=BR_DIM && h<=BR_DIM && pitch>=w*pixel &&
        pitch<=8*BR_DIM && (size_t)(h-1)*pitch+(size_t)w*pixel<=size;
}
static inline int br_validate(const struct br_target *t) {
    if (!t || t->abi!=BR_ABI || !t->base || !t->count || t->count>BR_LIMIT ||
        !br_span(t->width,t->height,t->stride,t->length,4)) return 0;
    size_t total=0;
    for (unsigned i=0;i<t->count;i++) {
        const struct br_layer *l=t->layers+i;
        if (l->format<BR_SOLID || l->format>BR_565 || l->blend<BR_REPLACE ||
            l->blend>BR_COVERAGE || l->transform<0 || l->transform>7 ||
            !(l->opacity>=0.f && l->opacity<=1.f) ||
            l->w<=0 || l->h<=0 || l->w>BR_DIM || l->h>BR_DIM ||
            l->x < -BR_DIM || l->y < -BR_DIM || l->x>BR_DIM || l->y>BR_DIM) return 0;
        if (l->format==BR_SOLID) {
            for (int j=0;j<4;j++)
                if (!(l->rgba[j]>=0.f && l->rgba[j]<=1.f)) return 0;
            continue;
        }
        if (!l->base || l->base==t->base ||
            !br_span(l->width,l->height,l->stride,l->length,l->format==BR_565?2:4) ||
            l->sw<=0 || l->sh<=0 || l->sx<0 || l->sy<0 ||
            l->sx>l->width-l->sw || l->sy>l->height-l->sh) return 0;
        total+=(size_t)l->sw*l->sh*4;
        if (total>64u*1024u*1024u) return 0;
    }
    return 1;
}
#endif
