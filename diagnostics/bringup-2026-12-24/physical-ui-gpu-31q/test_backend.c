/* SPDX-License-Identifier: MIT */
#include "br_bounds.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <limits.h>
#include <pthread.h>
#define MUST(x) do { if(!(x)){fprintf(stderr,"failed line %d: %s\n",__LINE__,#x);exit(2);} } while (0)
void br_test_end(void);
static void run(struct br_target *t) {
    int rc=br_compose_v1(t);
    if (rc) fprintf(stderr,"backend returned %d\n",rc);
    MUST(!rc);
}
static void cases(int W,int H) {
    int pitch=W*4+32;
    size_t length=(size_t)pitch*H;
    unsigned char *out=malloc(length),*src=malloc(length);
    MUST(out && src);
    memset(out,0xa7,length);
    memset(src,0x59,length);
    for (int y=0;y<H;y++) for (int x=0;x<W;x++) {
        uint8_t *p=src+(size_t)y*pitch+x*4;
        p[0]=x%256; p[1]=y%256; p[2]=(x^y)%256; p[3]=0;
    }
    struct br_target t={.abi=BR_ABI,.count=1,.base=out,.length=length,.width=W,.height=H,.stride=pitch,
        .layers={{.base=src,.length=length,.format=BR_RGBX,.blend=BR_REPLACE,.stride=pitch,.opacity=1,
                .width=W,.height=H,.sw=W,.sh=H,.w=W,.h=H}}};
    run(&t);
    size_t total=0;
    for (int y=0;y<H;y++) {
        size_t off=(size_t)y*pitch;
        for (int x=0;x<W;x++) {
            size_t o=off+4*x;
            MUST(!memcmp(out+o,src+o,3) && out[o+3]==255);
            total++;
        }
        for (int x=W*4;x<pitch;x++) MUST(out[off+x]==0xa7);
    }
    t.count=2;
    t.layers[1]=(struct br_layer){.format=BR_SOLID,.x=-10,.y=3,.w=48,.h=3,.opacity=.5f,
            .blend=BR_PREMULT,.rgba={1,0,0,1}};
    run(&t);
    for (int y=0;y<H;y++) for (int x=0;x<W;x++) {
        int blend=y>=3 && y<6 && x<38;
        size_t o=(size_t)y*pitch+x*4;
        for(int i=0;i<3;i++) {
            int v=src[o+i],goal=blend?(v+(i?0:255))/2:v;
            MUST(abs(out[o+i]-goal)<=1);
        }
        MUST(out[o+3]==255);
        total++;
    }
    uint16_t rgb[]={0xf800,0x07e0,0x001f,0xffff};
    t.layers[1]=(struct br_layer){.base=rgb,.length=8,.width=2,.height=2,.sw=2,.sh=2,.stride=4,
        .format=BR_565,.w=2,.h=2,.opacity=1.f,.blend=BR_REPLACE};
    for (int k=0;k<8;k++) {
        t.layers[1].transform=k;
        run(&t);
        const int flip_source[8][4]={{0,1,2,3},{1,0,3,2},{2,3,0,1},{3,2,1,0},
            {2,0,3,1},{3,1,2,0},{0,2,1,3},{1,3,0,2}};
        for (int j=0;j<4;j++) {
            int q=flip_source[k][j];
            const uint8_t *p=out+(j/2)*pitch+(j%2)*4;
            for (int c=0;c<3;c++) MUST(p[c]==((q==c||q==3)?255:0));
            total++;
        }
    }
    uint8_t data[]={0,0,0,0, 255,0,0,128, 0,0,0,0, 0,0,0,0, 0,255,0,128, 0,0,0,0};
    t.layers[1]=(struct br_layer){.base=data,.length=sizeof(data),.width=3,.height=2,.sx=1,.sw=1,.sh=2,.stride=12,
        .format=BR_RGBA,.w=4,.h=4,.opacity=1.f,.blend=BR_COVERAGE};
    run(&t);
    MUST(abs(out[0]-128)<=1 && out[1]==0 && abs(out[3*pitch+1]-129)<=1);
    data[4]=128;data[17]=128;
    t.layers[1].blend=BR_PREMULT;
    run(&t);
    MUST(abs(out[0]-128)<=1 && abs(out[3*pitch+1]-129)<=1);
    uint8_t z[16]; memcpy(z,out,sizeof(z));
#define REJECT(field,val) do { struct br_target bad=t; bad.field=(val); MUST(br_compose_v1(&bad)==BR_BAD && !memcmp(z,out,16)); }while(0)
    REJECT(abi,0);REJECT(count,0);REJECT(count,13);REJECT(stride,1);REJECT(length,0);
    REJECT(layers[0].w,INT_MAX);REJECT(layers[0].sx,INT_MIN);REJECT(layers[0].sw,INT_MAX);
    REJECT(layers[0].base,NULL);REJECT(layers[0].opacity,NAN);REJECT(layers[0].transform,-1);
    REJECT(layers[1].format,8);REJECT(layers[1].base,out);REJECT(layers[1].length,13);
    printf("host llvmpipe %dx%d correct=%zu crop=1 blend=1 flips=8 rejections=14 pitch=%d\n",W,H,total,pitch);
    free(out);free(src);
}
static void *thread(void *arg) {
    (void)arg;
    cases(37,17);
    return NULL;
}
int main(void) {
    cases(64,64);
    pthread_t other;
    MUST(!pthread_create(&other,NULL,thread,NULL));
    MUST(!pthread_join(other,NULL));
    cases(1080,2400);
    br_test_end();
    return 0;
}
