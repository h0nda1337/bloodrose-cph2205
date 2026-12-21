// SPDX-License-Identifier: Apache-2.0
#include <libyuv/planar_functions.h>
#include <cassert>
#include <algorithm>
#include <cstdint>
#include <limits>
#include <optional>
#include <fstream>
#include <iostream>
#include <random>
#include <string>
#include <vector>
#define ATRACE_CALL() do {} while (0)
struct android_ycbcr {};
struct Color { float r,g,b,a; };
constexpr uint32_t DRM_FORMAT_ABGR8888=0x34324241u;
#include "Original.h"
#include "Fill.h"

using Bytes=std::vector<uint8_t>;
using std::uint32_t;
static unsigned differences(const Bytes& a,const Bytes& b) {
  assert(a.size()==b.size());
  unsigned n=0;
  for(size_t i=0;i<a.size();i++) n+=a[i]!=b[i];
  return n;
}
static void refFill(BufferSpec d,Color c) {
  const auto byte=[](float f)->uint8_t {
    return !(f>0)?0:f>=1?255:uint8_t(f*255.0f);
  };
  for(int y=d.cropY;y<d.cropY+d.cropHeight;++y) {
    for(int x=d.cropX;x<d.cropX+d.cropWidth;++x) {
      uint8_t *p=d.buffer+y*d.strideBytes+x*4;
      p[0]=byte(c.r); p[1]=byte(c.g); p[2]=byte(c.b); p[3]=byte(c.a);
    }
  }
}
static void one(int w,int h,int pitch,int x,int y,int cw,int ch,Color c) {
  const int padding=64;
  Bytes got(pitch*h+2*padding,0x76), expected(got);
  BufferSpec d(got.data()+padding,std::nullopt,w,h,x,y,cw,ch,DRM_FORMAT_ABGR8888,pitch,4);
  auto ref=d; ref.buffer=expected.data()+padding;
  refFill(ref,c);
  assert(!DoFill(d,c));
  assert(got==expected);
  Bytes orig(got);
  const int r=x+cw,b=y+ch;
  assert(!ClearUncovered(d.buffer,w,h,pitch,x,y,r,b));
  for(int j=0;j<h;++j)
    for(int i=0;i<w;++i) {
      if(x<=i && i<r && y<=j && j<b) continue;
      auto *p=ref.buffer+j*pitch+4*i;
      p[0]=p[1]=p[2]=0; p[3]=255;
    }
  assert(got==expected);
  if(!x && !y && r==w && b==h) assert(got==orig);
}
static void errors() {
  Bytes got(128,0x76),initial(got);
  Color c={0.6f,1.0f,0.2f,0.8f};
  const BufferSpec d(got.data(),std::nullopt,5,4,0,0,5,4,DRM_FORMAT_ABGR8888,32,4);
  auto bad=[&](BufferSpec v){assert(DoFill(v,c)==-1 && got==initial);};
  auto m=d;
  m.buffer=nullptr;bad(m);
  m=d;m.sampleBytes=1;bad(m);
  m=d;m.strideBytes=19;bad(m);
  m=d;m.strideBytes=-1;bad(m);
  m=d;m.height=INT32_MAX;bad(m);
  m=d;m.width=-1;bad(m);
  m=d;m.cropX=-1;bad(m);
  m=d;m.cropY=INT32_MAX;bad(m);
  m=d;m.cropWidth=0;bad(m);
  m=d;m.cropHeight=-1;bad(m);
  m=d;m.cropWidth=INT32_MAX;bad(m);
  m=d;m.cropHeight=INT32_MAX;bad(m);
  assert(ClearUncovered(nullptr,5,4,32,0,0,5,4)<0);
  assert(ClearUncovered(d.buffer,5,4,8,0,0,5,4)<0);
  assert(ClearUncovered(d.buffer,5,4,32,0,0,6,4)<0);
  assert(ClearUncovered(d.buffer,5,4,32,-1,0,5,4)<0);
  assert(ClearUncovered(d.buffer,5,4,32,0,0,0,4)<0);
  assert(ClearUncovered(d.buffer,5,4,32,0,0,5,INT32_MAX)<0);
  assert(got==initial);
}

static Bytes pixels(const char* path) {
  std::ifstream f(path,std::ios::binary);
  std::string v;
  std::getline(f,v); assert(v=="P6");
  std::getline(f,v); assert(v=="1080 2400");
  std::getline(f,v); assert(v=="255");
  Bytes b(1080*2400*3);
  f.read((char*)b.data(),b.size());
  assert(f && f.peek()==std::char_traits<char>::eof());
  return b;
}
static unsigned border(const char* first,const char* trans,const char* settled) {
  const Bytes a=pixels(first),b=pixels(trans),c=pixels(settled);
  constexpr int width=1080,height=2400,pitch=4352,bound=2321;
  Bytes dst(pitch*height,0x76);
  unsigned oldBright=0,retained=0,after=0;
  for(int j=0;j<height;j++)
    for(int i=0;i<width;i++) {
      size_t s=size_t(j*width+i)*3;
      unsigned char *d=dst.data()+j*pitch+i*4;
      std::copy_n(b.data()+s,3,d); d[3]=255;
      if(j>=bound && a[s]>88 && a[s+1]>88 && c[s]<50 && c[s+1]<50) {
        ++oldBright;
        if(std::equal(a.data()+s,a.data()+s+3,b.data()+s)) ++retained;
      }
    }
  const Bytes prev(dst);
  assert(!ClearUncovered(dst.data(),width,height,pitch,0,0,width,bound));
  assert(std::equal(prev.data(),prev.data()+pitch*bound,dst.data()));
  for(int j=bound;j<height;j++) {
    for(int k=0;k<width;k++) {
      const auto *d=dst.data()+j*pitch+k*4;
      after+=d[0]>88 && d[1]>88;
      assert(d[0]==0 && d[1]==0 && d[2]==0 && d[3]==255);
    }
    for(int k=width*4;k<pitch;k++) assert(dst[j*pitch+k]==0x76);
  }
  assert(oldBright>200 && retained==oldBright && after==0);
  return retained;
}


static unsigned opacityCases() {
  constexpr int stride=32;
  Bytes fg(stride,0),dst(stride,0),blended(stride,0);
  BufferSpec f(fg.data(),5,1,stride);
  unsigned count=0;
  for(int mode=0;mode<3;++mode) for(int z=0;z<=255;++z) {
    float a=float(z)/255;
    const bool coverage=mode==1,opaque=mode==2;
    Color orig=coverage ? Color{.8f,.4f,.2f,.5f} : Color{.4f,.2f,.1f,opaque?1.0f:.5f};
    auto c=SolidWithOpacity(orig,a,coverage,opaque);
    assert(!DoFill(f,c));
    if (coverage)
      assert(!libyuv::ARGBAttenuate(fg.data(),stride,fg.data(),stride,5,1));
    std::fill(dst.begin(),dst.end(),120);
    assert(!libyuv::ARGBBlend(fg.data(),stride,dst.data(),stride,blended.data(),stride,5,1));
    for (int i=0;i<5;i++) {
      for (int j=0;j<3;j++) {
        double expected=(102>>j)*a+120*(1.0f-orig.a*a);
        assert(std::abs(blended[4*i+j]-expected)<3.1);
      }
      assert(blended[4*i+3]==255);
    }
    for(int i=20;i<stride;i++) assert(blended[i]==0);
    count++;
  }
  assert(SolidOpacity(-1)==1 && SolidOpacity(2)==1 &&
         SolidOpacity(std::numeric_limits<float>::quiet_NaN())==1);
  assert(!ClearUnderSolid(dst.data(),5,1,stride));
  for(int i=0;i<20;i++) assert(dst[i]==((i%4==3)?255:0));
  for(int i=20;i<stride;i++) assert(dst[i]==120);
  assert(ClearUnderSolid(dst.data(),5,1,19)==-1);
  assert(ClearUnderSolid(nullptr,5,1,32)==-1);
  return count;
}
static unsigned dimmedRed() {
  Bytes fg(4,0),dst{119,45,17,255};
  BufferSpec d(fg.data(),1,1,4);
  Color black={0,0,0,1};
  assert(!DoFill(d,SolidWithOpacity(black,.5f,false,false)));
  assert(!libyuv::ARGBBlend(fg.data(),4,dst.data(),4,dst.data(),4,1,1));
  return dst[0];
}

int main(int argc,char **argv) {
  assert(argc==4);
  constexpr int w=1080,h=2400,p=4352;
  const Color test={233.0f/255,120.0f/255,57.0f/255,1.0f};
  Bytes orig(p*h,0x76),expected(orig),actual(orig);
  BufferSpec before(orig.data(),w,h,p), ref(expected.data(),w,h,p), now(actual.data(),w,h,p);
  refFill(ref,test);
  assert(!OriginalFill(before,test));
  assert(!DoFill(now,test));
  assert(differences(expected,orig)>0 && actual==expected);
  assert(std::count(orig.begin(),orig.begin()+w*4,0x76)==3*w);
  assert(actual[0]==233 && actual[1]==120 && actual[2]==57 && actual[3]==255);
  one(w,h,p,0,0,w,h,test);
  one(w,h,p,21,65,540,2297,{.2f,.4f,.5f,.65f});
  one(7,3,32,1,2,1,1,{1.5f,-.5f,std::numeric_limits<float>::quiet_NaN(),0});
  std::mt19937 rng(2401);
  for(int k=0;k<800;k++) {
    int a=1+rng()%140,b=1+rng()%135;
    int x=rng()%a,y=rng()%b,m=1+rng()%(a-x),n=1+rng()%(b-y);
    auto u=[&](){return (rng()%256)/255.0f;};
    one(a,b,4*(a+rng()%16),x,y,m,n,{u(),u(),u(),u()});
  }
  errors();
  unsigned old=border(argv[1],argv[2],argv[3]);
  std::cout << "{\"opacity_cases\":" << opacityCases() << ",\"dimmed_red\":" << dimmedRed() << ",\"width\":1080,\"height\":2400,\"stride\":4352,"
     "\"expected_row_bytes\":4320,\"original_touched_row_bytes\":1080,"
     "\"corrected_touched_row_bytes\":4320,\"original_wrong_bytes\":" << differences(expected,orig)
     << ",\"corrected_wrong_bytes\":0,\"crop_cases\":803,\"rejected_invalid_cases\":18,"
     "\"transition_y\":2321,\"stale_pixels_from_previous_caption\":" << old
     << ",\"stale_pixels_after_border_test\":0,\"live_guest_transition_verified\":false}\n";
}
