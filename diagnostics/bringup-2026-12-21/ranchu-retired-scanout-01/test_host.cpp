// SPDX-License-Identifier: Apache-2.0
// Compile the actual rendered allocation, release, flush and disconnect methods with
// real file descriptors and mappings. Only DRM, the Android types and the fence are modeled.
#include "RetiredScanout.h"
#include "SimpleDrmCopy.h"
#include <algorithm>
#include <array>
#include <cassert>
#include <cstdint>
#include <cstring>
#include <dirent.h>
#include <fcntl.h>
#include <iostream>
#include <map>
#include <optional>
#include <set>
#include <sys/mman.h>
#include <tuple>
#include <unistd.h>

#define BRHWC_TRACE_CALL() ((void)0)
#define BRHWC_TRACE(...) ((void)0)
#define ALOGE(...) ((void)0)
#define DEBUG_LOG(...) ((void)0)

struct FD {
    int fd;
    explicit FD(int value=-1): fd(value) {}
    FD(FD&& other) noexcept: fd(std::exchange(other.fd,-1)) {}
    FD(const FD&)=delete;
    ~FD(){reset();}
    int get() const{return fd;}
    bool ok() const{return fd>=0;}
    void reset(int v=-1){if(fd>=0)::close(fd);fd=v;}
};
struct Borrow {
    int fd;
    int get() const{return fd;}
};
namespace android::base {using unique_fd=FD;using borrowed_fd=Borrow;}
namespace HWC3 {enum class Error {None,NoResources};}
enum {DRM_FORMAT_XRGB8888=10, DRM_FORMAT_MOD_LINEAR=0, DRM_IOCTL_MODE_CREATE_DUMB=1,
      DRM_IOCTL_MODE_MAP_DUMB, DRM_IOCTL_MODE_DESTROY_DUMB, DRM_IOCTL_GEM_CLOSE};
struct drm_mode_create_dumb {uint32_t width,height,bpp,handle,pitch;uint64_t size;};
struct drm_mode_map_dumb {uint32_t handle; uint64_t offset;};
struct drm_mode_destroy_dumb {uint32_t handle;};
struct drm_gem_close {uint32_t handle;};
struct native_handle_t {int placeholder;};
struct cros_gralloc_handle: native_handle_t {
    uint32_t format=1,width=4,height=3,strides[4]={16},offsets[4]={0},num_planes=1,tiling=0,format_modifier=0;
    int fds[4]={-1};uint64_t total_size=48,sizes[4]={48};
};

enum class Fault {none,sourceMap,create,layout,map,destMap,add,copy,fence,props,commit,rmfb,destroy};
static Fault failure=Fault::none;
static bool fail(Fault stage){if(failure!=stage)return false;failure=Fault::none;return true;}
static uint32_t front=0,sequence=0;
static unsigned successfulCreates=0,peak=0,copies=0,commits=0;
static std::set<uint32_t> handles,framebuffers;
static std::set<void*> mappings;
static constexpr int page=4096;
static int drmIoctl(int,int request,void* data){
    if(request==DRM_IOCTL_MODE_CREATE_DUMB){
        if(fail(Fault::create))return -1;
        auto& b=*static_cast<drm_mode_create_dumb*>(data);
        b.handle=++sequence;b.pitch=b.width*4;b.size=fail(Fault::layout)?1:page;
        handles.insert(b.handle);++successfulCreates;peak=std::max(peak,unsigned(handles.size()));return 0;
    }
    if(request==DRM_IOCTL_MODE_MAP_DUMB){
        if(fail(Fault::map))return -1;
        auto& m=*static_cast<drm_mode_map_dumb*>(data);
        m.offset=m.handle*page;return 0;
    }
    const unsigned handle=*static_cast<uint32_t*>(data);
    assert(handle!=front);
    if(fail(Fault::destroy))return -1;
    assert(handles.erase(handle)==1);return 0;
}
static int drmModeAddFB2(int,int,int,int,uint32_t* handlesIn,uint32_t*,uint32_t*,uint32_t* result,int){
    if(fail(Fault::add))return -1;
    *result=handlesIn[0];assert(framebuffers.insert(*result).second);return 0;
}
static int drmModeRmFB(int,uint32_t fb){
    assert(fb!=front);
    if(fail(Fault::rmfb))return -1;
    assert(framebuffers.erase(fb)==1);return 0;
}
static int sync_wait(int,int){return fail(Fault::fence)?-1:0;}
static void* observed_mmap(void* a,size_t n,int prot,int flags,int fd,off_t off){
    if(fail((prot&PROT_WRITE)?Fault::destMap:Fault::sourceMap))return MAP_FAILED;
    auto p=::mmap(a,n,prot,flags,fd,off);
    if(p!=MAP_FAILED)assert(mappings.insert(p).second);
    return p;
}
static int observed_munmap(void* p,size_t n){assert(mappings.erase(p)==1);return ::munmap(p,n);}
struct DrmClient;
struct DrmBuffer {
    DrmClient& mDrmClient;
    bool mSimpleDrmCopy=false;
    FD mCopySourceFd;
    void* mCopySourceMap=nullptr;void* mCopyDestinationMap=nullptr;
    uint64_t mCopySourceBytes=0,mCopyDestinationBytes=0;
    uint32_t mCopySourcePitch=0,mCopySourceOffset=0,mWidth=0,mHeight=0,mDrmFormat=0;
    uint32_t mPlaneHandles[4]={},mPlanePitches[4]={},mPlaneOffsets[4]={};
    std::optional<uint32_t> mDrmFramebuffer;
    explicit DrmBuffer(DrmClient& c):mDrmClient(c){}
    ~DrmBuffer();
    bool copySimpleDrmClientTarget(DrmBuffer& dst){
        assert(dst.mDrmFramebuffer && *dst.mDrmFramebuffer!=front);
        assert(!dst.mCopySourceFd.ok() && mCopySourceFd.ok() && !mCopyDestinationMap);
        if(fail(Fault::copy))return false;
        ++copies;
        return ranchu::simpledrm::AbgrToXrgb(static_cast<uint8_t*>(mCopySourceMap),mCopySourceBytes,
            mCopySourcePitch,mCopySourceOffset,static_cast<uint8_t*>(dst.mCopyDestinationMap),
            dst.mCopyDestinationBytes,dst.mPlanePitches[0],mWidth,mHeight);
    }
};
struct DrmClient {
    FD mFd{memfd_create("model-card",MFD_CLOEXEC)};
    DrmClient(){assert(mFd.ok()&& !ftruncate(mFd.get(),page*512));}
    std::tuple<HWC3::Error,std::shared_ptr<DrmBuffer>> createSimpleDrmCopy(const native_handle_t*);
    std::shared_ptr<DrmBuffer> createSimpleDrmScanout(uint32_t,uint32_t);
    HWC3::Error destroyDrmFramebuffer(DrmBuffer*);
};
DrmBuffer::~DrmBuffer(){mDrmClient.destroyDrmFramebuffer(this);}
struct Mode {
    int width=4,height=3;
    unsigned getWidth()const{return width;} unsigned getHeight()const{return height;}
    int getId(){return 1;}
    int getFbProperty(){return 2;}
    int getBlobId(){return 0;} Mode* getDefaultMode(){return this;}
    int getCrtcProperty(){return 1;} int getModeProperty(){return 1;} int getActiveProperty(){return 1;}
    int getCrtcXProperty(){return 1;} int getCrtcYProperty(){return 1;}
    int getCrtcWProperty(){return 1;} int getCrtcHProperty(){return 1;}
    int getSrcXProperty(){return 1;} int getSrcYProperty(){return 1;}
    int getSrcWProperty(){return 1;} int getSrcHProperty(){return 1;}
    int getOutFenceProperty(){return 1;} int getInFenceProperty(){return 1;}
};
struct DrmAtomicRequest {
    uint32_t pending=0;
    static auto create(){return std::make_unique<DrmAtomicRequest>();}
    bool Set(int,int key,uint64_t value){if(fail(Fault::props))return false;if(key==2)pending=value;return true;}
    bool Commit(Borrow){if(fail(Fault::commit))return false;assert(!pending||framebuffers.count(pending));front=pending;++commits;return true;}
};
static uint64_t addressAsUint(void* p){return reinterpret_cast<uintptr_t>(p);}
struct DrmDisplay {
    bool mSimpleDrm=true;
    Mode objects;
    Mode *mConnector=&objects,*mCrtc=&objects,*mPlane=&objects;
    ranchu::simpledrm::RetiredScanout<DrmBuffer> mScanout;
    std::tuple<HWC3::Error,FD> flush(Borrow,Borrow,const std::shared_ptr<DrmBuffer>&);
    bool onDisconnect(Borrow);
};

#define mmap observed_mmap
#define munmap observed_munmap
#include "production.generated.inc"
#undef mmap
#undef munmap

static int fdCount(){
    DIR* directory=opendir("/proc/self/fd");assert(directory);int n=0;
    while(readdir(directory))++n;
    closedir(directory);return n;
}
static std::shared_ptr<DrmBuffer> acquire(DrmClient& client,unsigned width,int value,bool ok=true){
    FD source(memfd_create("source",MFD_CLOEXEC));assert(source.ok());
    std::array<uint8_t,256> data{};data.fill(value);
    assert(write(source.get(),data.data(),data.size())==ssize_t(data.size()));
    cros_gralloc_handle handle;handle.fds[0]=source.get();handle.width=width;
    handle.strides[0]=width*4;handle.total_size=handle.sizes[0]=data.size();
    auto [rc,buf]=client.createSimpleDrmCopy(&handle);
    assert(bool(buf)==ok && (rc==HWC3::Error::None)==ok);
    if(buf){assert(buf->mCopySourceFd.get()!=source.get());assert(fcntl(buf->mCopySourceFd.get(),F_GETFD)&FD_CLOEXEC);}
    return buf;
}
int main(){
    const int initial=fdCount();
    {
        DrmClient client;DrmDisplay display;Borrow drm{client.mFd.get()};
        auto submit=[&](const auto& src,bool success,int expected=0){
            const uint32_t before=front;
            auto [rc,fence]=display.flush(drm,{client.mFd.get()},src);
            assert((rc==HWC3::Error::None)==success && !fence.ok());
            if(!success){assert(front==before);return;}
            if(src->mSimpleDrmCopy){
                unsigned char px[4]{};
                assert(pread(drm.get(),px,4,front*page)==4);
                assert(px[0]==expected && px[1]==expected && px[2]==expected && px[3]==255);
            }
        };
        failure=Fault::sourceMap;acquire(client,4,3,false);
        auto a=acquire(client,4,31),b=acquire(client,4,47),c=acquire(client,4,59);
        assert(!successfulCreates && mappings.size()==3);
        auto count=fdCount();
        for(auto err:{Fault::fence,Fault::create,Fault::layout,Fault::map,Fault::destMap,Fault::add}){
            failure=err;submit(a,false);assert(failure==Fault::none);
            assert(handles.empty() && framebuffers.empty() && mappings.size()==3 && fdCount()==count);
        }
        submit(a,true,31);const auto first=front;
        for(auto err:{Fault::copy,Fault::props,Fault::commit}){
            failure=err;submit(b,false);assert(failure==Fault::none && front==first && handles.size()==2);
        }
        submit(c,true,59);assert(front!=first);
        submit(c,true,59);assert(front==first);
        const auto allocated=successfulCreates;
        for(int i=0;i<60;i++)submit(i%2?a:b,true,i%2?31:47);
        assert(successfulCreates==allocated && handles.size()==2);
        auto wide=acquire(client,6,71);
        submit(wide,false);
        display.objects.width=6;
        submit(wide,true,71);submit(wide,true,71);assert(peak==2);
        const auto previousCopies=copies;
        auto imported=std::make_shared<DrmBuffer>(client);
        imported->mWidth=6;imported->mHeight=3;imported->mDrmFramebuffer=300;framebuffers.insert(300);
        submit(imported,true);submit(imported,true);assert(front==300 && copies==previousCopies);
        submit(wide,true,71);imported.reset();
        for(auto err:{Fault::props,Fault::commit}){
            const auto oldFront=front;failure=err;assert(!display.onDisconnect(drm));assert(front==oldFront);
            assert(display.mScanout.active() && *display.mScanout.active()->mDrmFramebuffer==front);
        }
        assert(display.onDisconnect(drm) && !front && !display.mScanout.active());
        assert(handles.empty() && framebuffers.empty());
        a.reset();b.reset();c.reset();wide.reset();
        assert(mappings.empty() && fdCount()==initial+1);
        // The old error policy keeps a failed kernel reference until card/file close.
        // Both the userspace mappings and duplicated source descriptors close on errors.
        for(auto err:{Fault::rmfb,Fault::destroy}){
            auto s=acquire(client,6,5);submit(s,true,5);failure=err;assert(display.onDisconnect(drm));
            s.reset();assert(mappings.empty() && fdCount()==initial+1 && failure==Fault::none);
            if(err==Fault::rmfb){assert(handles.empty() && framebuffers.size()==1);framebuffers.clear();}
            else{assert(handles.size()==1 && framebuffers.empty());handles.clear();}
        }
    }
    assert(fdCount()==initial && !front && !mappings.size() && !handles.size());
    std::cout<<"release scenarios passed; peak private destination handles="<<peak<<"\n";
}
