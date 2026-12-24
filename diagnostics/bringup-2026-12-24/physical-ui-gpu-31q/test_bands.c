/* SPDX-License-Identifier: MIT
 * Compare the original full-frame renderer with the stripe renderer.
 * Only synthetic inputs. No device connection, display or file output. */
#include "br_bounds.h"
#include <stdlib.h>
#include <stdio.h>
#include <string.h>
#define CHECK(e) do { if (!(e)) { fprintf(stderr,"line %d: %s\n",__LINE__,#e); exit(1); } } while (0)
int ref_compose(const struct br_target *);
void ref_end(void);
void br_test_end(void);
void br_test_cost(size_t *,size_t *);
static size_t frames,pixels;
static void pair(struct br_target *t,uint8_t *a,uint8_t *b,int uploads,int reads) {
    size_t old_w,old_r,w,r;
    br_test_cost(&old_w,&old_r);
    memset(a,0xa9,t->length); memset(b,0xa9,t->length);
    t->base=a;
    CHECK(!ref_compose(t));
    t->base=b;
    CHECK(!br_compose_v1(t));
    br_test_cost(&w,&r);
    if (memcmp(a,b,t->length)) {
        for (size_t i=0;i<t->length;++i) if (a[i]!=b[i]) {
            fprintf(stderr,"frame %zu first differing byte %zu ref=%d actual=%d\n",frames,i,a[i],b[i]);break;
        }
        exit(3);
    }
    /* The initial backend self-test uploads and reads a 2x2 pattern. */
    if (!frames) {old_w+=2;old_r+=2;}
    if ((reads>=0 && r-old_r!=(size_t)reads) || (uploads>=0 && w-old_w!=(size_t)uploads))
        fprintf(stderr,"frame %zu %dx%d expected %d/%d, got %zu/%zu\n",frames,t->width,t->height,
                uploads,reads,w-old_w,r-old_r);
    if (reads>=0) CHECK(r-old_r==(size_t)reads);
    if (uploads>=0) CHECK(w-old_w==(size_t)uploads);
    frames++; pixels+=(size_t)t->width*t->height;
}
static void exercise(int width,int height) {
    int pitch=width*4+32;
    size_t bytes=(size_t)pitch*height;
    uint8_t *a=malloc(bytes),*b=malloc(bytes),*s=malloc(bytes),*u=malloc(bytes);
    CHECK(a&&b&&s&&u);
    for (size_t i=0;i<bytes;i++) s[i]=(uint8_t)(i*73+i/127);
    struct br_target t={.abi=BR_ABI,.count=2,.length=bytes,.width=width,.height=height,.stride=pitch,
        .layers={{.base=s,.length=bytes-32,.format=BR_RGBA,.blend=BR_REPLACE,.width=width,
           .height=height,.stride=pitch,.sw=width,.sh=height,.w=width,.h=height,.opacity=1},
           {.x=-3,.y=4,.w=17,.h=32,.format=BR_SOLID,.blend=BR_PREMULT,.opacity=0.6f,.rgba={1,.2f,0,.85f}}}};
    pair(&t,a,b,height,height);
    /* Unchanged pixels in a different buffer with modified padding. */
    memcpy(u,s,bytes); u[width*4]=17; t.layers[0].base=u;
    pair(&t,a,b,0,height);
    u[0]^=100; pair(&t,a,b,1,1);
    u[bytes-34]^=100; pair(&t,a,b,1,1);
    u[10*pitch]^=101; u[13*pitch+2]^=75;
    pair(&t,a,b,4,4);
    t.layers[1].rgba[2]=.3f; pair(&t,a,b,0,32);
    t.layers[1].y=-20; pair(&t,a,b,0,36);
    t.layers[1]=t.layers[0]; t.layers[1].base=s; t.layers[1].blend=BR_COVERAGE;
    pair(&t,a,b,height,height);
    s[16*pitch+3]^=123; u[19*pitch]^=129;
    pair(&t,a,b,2,4);
    t.layers[0].opacity=0;
    pair(&t,a,b,height,height);
    t.layers[0].opacity=1;
    pair(&t,a,b,2*height,height);
    /* Handle changes of viewport, crop, format, alpha, clipping and order. */
    for (int k=0;k<(width>500?9:122);++k) {
        struct br_layer *p=&t.layers[1];
        p->transform=k%8;
        p->x=k%11-4; p->y=k%13-7;
        p->sx=4; p->sy=k%3; p->sw=width-7; p->sh=height-5;
        p->w=width-1; p->h=height-2;
        p->format=k%5==1?BR_565:(k%2?BR_RGBA:BR_RGBX);
        p->blend=k%3; p->opacity=(float)(k%8+1)/8.f;
        pair(&t,a,b,-1,-1);
        s[9*pitch+19]^=113;
        pair(&t,a,b,1,-1);
    }
    t.count=1; t.layers[0].y=-3; pair(&t,a,b,0,height);
    u[4*pitch+1]^=32; pair(&t,a,b,1,1);
    t.layers[0].y=height+2; pair(&t,a,b,0,height);
    t.layers[0].y=1; pair(&t,a,b,height,height);
    /* Add a small translucent pointer above a constant full-screen
     * buffer, walk it in two axes, fade, recolor and remove it. */
    t.count=1; t.layers[0].y=0;
    pair(&t,a,b,-1,height);
    uint8_t cursor[12*9*4];
    for (size_t k=0;k<sizeof(cursor);++k) cursor[k]=(uint8_t)(k*47);
    t.count=2;
    t.layers[1]=(struct br_layer){.base=cursor,.length=sizeof(cursor),.width=12,.height=9,
        .sw=12,.sh=9,.stride=48,.format=BR_RGBA,.blend=BR_COVERAGE,.opacity=1,
        .x=3,.y=5,.w=12,.h=9};
    pair(&t,a,b,9,9);
    for (int k=0;k<10;k++) {
        t.layers[1].x+=2;t.layers[1].y+=2;
        pair(&t,a,b,0,11);
    }
    t.layers[1].opacity=.4f; pair(&t,a,b,0,9);
    cursor[21]^=120; pair(&t,a,b,1,1);
    t.layers[1].x=-7; t.layers[1].y=-5;
    pair(&t,a,b,0,34);
    t.count=1; pair(&t,a,b,0,4);
    /* Resizing the first crop shifts packed offsets below it. The second
     * texture is the same shape but cannot reuse the overwritten bytes. */
    t.count=2;
    t.layers[1].x=1;t.layers[1].y=1;
    pair(&t,a,b,9,9);
    t.layers[0].sh-=3; pair(&t,a,b,height-3+9,height);
    t.layers[0].sh+=3; pair(&t,a,b,height+9,height);
    t.layers[0].base=s; t.layers[1].opacity=0;
    pair(&t,a,b,-1,-1);
    t.layers[1].opacity=1; pair(&t,a,b,9,9);
    t.layers[0].base=u; t.count=1;
    pair(&t,a,b,-1,-1);
    if (width>500) {
        t.count=3;t.layers[1]=t.layers[0];t.layers[2]=t.layers[0];
        pair(&t,a,b,3*height,height); pair(&t,a,b,3*height,height);
        t.count=1;pair(&t,a,b,height,height);
    }
    free(a);free(b);free(s);free(u);
}
int main(void) {
    exercise(49,53); exercise(1080,2400);
    printf("Reference 31l vs 31q: %zu frames, %zu exact pixels, stride padding intact\n",frames,pixels);
    br_test_end(); ref_end(); return 0;
}
