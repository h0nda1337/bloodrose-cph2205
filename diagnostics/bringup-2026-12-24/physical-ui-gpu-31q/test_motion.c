/* SPDX-License-Identifier: MIT
 * Offline pixel and transfer accounting for a moving 40x40 translucent
 * marker. Do not interpret as a timing or FPS benchmark. */
#include "br_bounds.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
void br_test_end(void);
void ref_end(void);
int ref_compose(const struct br_target *);
void br_test_cost(size_t *,size_t *);
void ref_cost(size_t *,size_t *);
#define CHECK(e) do { if (!(e)) { fprintf(stderr,"bad line %d\n",__LINE__); return 1; } } while (0)
int main(void) {
    const int w=1080,h=2400,side=40,pitch=w*4+32;
    const size_t size=(size_t)pitch*h;
    uint8_t *src=malloc(size),*n=malloc(size),*o=malloc(size);
    CHECK(src&&n&&o);
    for (size_t i=0;i<size;i++) src[i]=(uint8_t)(i*37+(i>>4));
    uint8_t cursor[40*40*4];
    for (size_t i=0;i<sizeof(cursor);i++) cursor[i]=((i&3)==3)?128:255;
    struct br_target t={.abi=BR_ABI,.count=2,.stride=pitch,.length=size,.width=w,.height=h,
        .layers={{.base=src,.length=size,.width=w,.height=h,.stride=pitch,
           .sx=0,.sy=0,.sw=w,.sh=h,.w=w,.h=h,.blend=BR_REPLACE,.format=BR_RGBX,.opacity=1},
        {.base=cursor,.length=sizeof(cursor),.width=side,.height=side,.stride=side*4,
           .sw=side,.sh=side,.w=side,.h=side,.blend=BR_COVERAGE,.format=BR_RGBA,.opacity=1}}};
    size_t nr=0,nw=0,orr=0,ow=0;
    for (int i=0;i<=24;i++) {
        t.layers[1].x=100+i*27; t.layers[1].y=500+i*12;
        memset(n,0xbc,size);memset(o,0xbc,size);
        t.base=n; CHECK(!ref_compose(&t));
        t.base=o; CHECK(!br_compose_v1(&t));
        CHECK(!memcmp(n,o,size));
        size_t n0,n1,o0,o1;
        ref_cost(&n0,&n1);br_test_cost(&o0,&o1);
        if (!i) {nr=n1;nw=n0;orr=o1;ow=o0;continue;}
        CHECK(n0-nw==(size_t)(h+side)*i && n1-nr==(size_t)h*i);
        CHECK(o0==ow && o1-orr==(size_t)(side+12)*i);
        if (i==24) {
            printf("24 moves, %zu exact pixels, input bytes %zu -> %zu, readback bytes %zu -> %zu\n",
                    (size_t)i*w*h,(size_t)i*4*(w*h+side*side),o0-ow,(n1-nr)*w*4,(o1-orr)*w*4);
        }
    }
    br_test_end();ref_end();free(n);free(o);free(src);return 0;
}
