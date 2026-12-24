// SPDX-License-Identifier: MIT
// Host differential test. A non-idempotent color operation makes accidental
// application to retained rows observable independently from GLES.
#include "BrRetainedOutput.h"
#include <cstdint>
#include <cstdio>
#include <algorithm>
#include <vector>
#include <cstdlib>
#include <cstring>
extern "C" int ref_compose(const br_target*);
extern "C" void ref_end(void);
extern "C" void br_test_end(void);

#define CHECK(x) do { if (!(x)) { fprintf(stderr,"failure %d: %s\n",__LINE__,#x); std::abort(); } } while (0)

static void matrix(uint8_t* p, int w, int pitch,int first,int last,int kind) {
    if (!kind) return;
    for (int y=first;y<last;y++) for (int x=0;x<w;x++) {
        uint8_t* b=p+size_t(y)*pitch+4*x;
        std::swap(b[0],b[2]);
        b[1]=uint8_t(b[1]>>kind);
    }
}
static uint64_t frames,pixels;
static void check(int w,int h,int pad) {
    int pitch=w*4+pad;
    size_t bytes=size_t(pitch)*h;
    std::vector<uint8_t> gold(bytes,0x5a),out(bytes,0x5a),src(bytes);
    for (size_t i=0;i<bytes;i++) src[i]=uint8_t((i*113u)^(i>>5));
    br_target t{};
    t.abi=BR_ABI;t.count=2;t.stride=pitch;t.length=bytes-pad;t.width=w;t.height=h;
    br_layer& a=t.layers[0];br_layer& b=t.layers[1];
    a.base=src.data();a.length=t.length;a.stride=pitch;a.width=a.w=a.sw=w;
    a.height=a.h=a.sh=h;a.format=BR_RGBX;a.blend=BR_REPLACE;a.opacity=1;
    b.format=BR_SOLID;b.blend=BR_COVERAGE;b.opacity=.55f;b.rgba[0]=.75f;
    b.rgba[1]=.2f;b.rgba[2]=.5f;b.rgba[3]=1;b.w=b.h=40;b.y=10;
    BrRetainedOutput history{};
    uint64_t copied=0;
    auto step=[&](int wantRows,int mode=0,bool flushed=true,bool primary=true) {
        BrRetainedOutput::Matrix mat{};
        mat[2]=float(mode);
        auto receipt=history.begin(primary,pitch,mode!=0,mat);
        CHECK(!history.serial);
        t.base=gold.data();
        CHECK(ref_compose(&t)==BR_DONE);
        matrix(gold.data(),w,pitch,0,h,mode);
        t.base=out.data();
        CHECK(br_compose_retained_v2(&t,&receipt)==BR_DONE);
        CHECK(receipt.serial && history.valid(receipt,h));
        CHECK(receipt.limit-receipt.first==wantRows);
        matrix(out.data(),w,pitch,receipt.first,receipt.limit,mode);
        CHECK(!memcmp(out.data(),gold.data(),bytes));
        copied+=uint64_t(w)*4*(receipt.limit-receipt.first);
        history.finish(primary,flushed,true,receipt,h);
        CHECK(bool(history.serial)==(primary&&flushed));
        frames++;pixels+=uint64_t(w)*h;
    };
    step(h);
    copied=0;
    int dy=h>1000?12:1;
    for (int i=1;i<=24;i++) {
        b.x=i*(w>500?26:1);b.y+=dy;
        step(40+dy);
    }
    if (h==2400) {
        CHECK(copied==5391360);
        printf("motion pitch %d, 24 frames, final commit %llu -> %llu bytes\n",pitch,
               (unsigned long long)(uint64_t(w)*h*4*24),(unsigned long long)copied);
    }
    src[0]^=11;step(1);
    src[bytes-pad-2]^=12;step(1);
    b.x++;step(h,1);
    b.x++;step(40,1);
    b.x++;step(h,2);
    b.x++;step(40,2,false);
    std::fill(out.begin(),out.end(),0x5a);
    b.x++;step(h,2);
    b.x++;step(h,0);
    b.x++;step(40);
    // A v1 writer between two retained calls must invalidate the old receipt.
    t.base=out.data();b.x++;CHECK(br_compose_v1(&t)==BR_DONE);
    std::fill(out.begin(),out.end(),0x5a);
    b.x++;step(h);
    // Intervening CLIENT or early exit consumes previous token.
    auto rr=history.begin(true,pitch,false,{});
    CHECK(rr.serial); history.finish(true,true,false,rr,h);
    std::fill(out.begin(),out.end(),0x5a);
    b.x++;step(h);
    b.x++;step(h,0,true,false);
    b.x++;step(h);
    // Simulate a display being destroyed/recreated at the same address.
    history={};std::fill(out.begin(),out.end(),0x5a);
    b.x++;step(h);b.x++;step(40);
    // A lost EGL context must not let a later receipt alias an earlier one.
    br_test_end();ref_end();std::fill(out.begin(),out.end(),0x5a);
    b.x++;step(h);
    // A malformed frame may neither touch a destination nor return a token.
    rr=history.begin(true,pitch,false,{});
    t.length--;
    CHECK(br_compose_retained_v2(&t,&rr)==BR_BAD && !rr.serial && !rr.limit);
    CHECK(!memcmp(out.data(),gold.data(),bytes)); t.length++;
    b.x++;step(h);
    // Vary edges and disappear/reappear without retaining address metadata.
    b.x=1;b.y=-10;step(40+10+24*dy);
    b.y=-9;step(31);
    b.opacity=0;step(31);
    b.opacity=1;b.y=h-3;step(3);
    b.y=h-5;step(5);
    b.y=h-5;step(h);
    br_test_end();ref_end();
}
int main() {
    check(112,113,0);check(113,114,36);check(1080,2400,32);check(1080,2400,0);
    printf("%llu retained frames %llu exact pixels incl. transform, flush failure, fallbacks and pitch\n",
           (unsigned long long)frames,(unsigned long long)pixels);
}
