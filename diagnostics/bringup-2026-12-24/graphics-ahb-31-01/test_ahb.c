/* SPDX-License-Identifier: MIT
 * ARM64 virtual-only tests. Mocked function table, no physical handles. */
#include "br_ahb.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#define CHECK(cond) do {if (!(cond)) {printf("BRTEST fail line=%d\n",__LINE__); exit(3);}} while(0)
enum scenario { GOOD, WRONG, LEGACY, NO_EXT, ERR_EXT, BIG_LIST, RETRY, EMPTY, WRONG_NAME,
    FORMAT_ERR, NO_IMPORT, WRONG_KIND, WIDTH, HEIGHT, NO_ARRAY, NO_SAMPLES, GARBAGE,
    WRONG_USAGE, PROTECTED, REJECT, GPU_ONLY, DEDICATED, SMALL, VERSION, TYPE, OTHER_VENDOR, NO_MIP };
static int mode,allocator,query;
static unsigned dummy;
#define D ((VkPhysicalDevice)(void*)&dummy)
#define HANDLE_TYPE VK_EXTERNAL_MEMORY_HANDLE_TYPE_ANDROID_HARDWARE_BUFFER_BIT_ANDROID
#define GPU_FLAGS (AHARDWAREBUFFER_USAGE_GPU_SAMPLED_IMAGE|AHARDWAREBUFFER_USAGE_GPU_FRAMEBUFFER)
#define PRIVATE_USAGE (UINT64_C(1)<<48)
static void properties(VkPhysicalDevice d,VkPhysicalDeviceProperties *p) {
    CHECK(d==D);
    p->vendorID=mode==OTHER_VENDOR?0:0x1010;
    p->deviceID=mode==WRONG?0:0x24208504;
    p->driverVersion=mode==VERSION?1:5776728;
    p->deviceType=mode==TYPE?VK_PHYSICAL_DEVICE_TYPE_CPU:VK_PHYSICAL_DEVICE_TYPE_INTEGRATED_GPU;
    p->apiVersion=mode==LEGACY?VK_API_VERSION_1_0:VK_API_VERSION_1_1;
    strcpy(p->deviceName,mode==WRONG_NAME?"unknown":"PowerVR Rogue GM9446");
    if (mode==GARBAGE) memset(p->deviceName,0x41,sizeof(p->deviceName));
}
static VkResult extensions(VkPhysicalDevice d,const char *layer,uint32_t *count,VkExtensionProperties *p) {
    CHECK(d==D && !layer && count);
    if (!p) {
        *count=mode==BIG_LIST?2048u:(mode==EMPTY?0u:2u);
        return mode==ERR_EXT?VK_ERROR_INITIALIZATION_FAILED:VK_SUCCESS;
    }
    CHECK(*count==2);
    strcpy(p[0].extensionName,"VK_placeholder");
    strcpy(p[1].extensionName,mode==NO_EXT?"VK_ANDROID_external_memory_android_hardware_buffer_X":
           VK_ANDROID_EXTERNAL_MEMORY_ANDROID_HARDWARE_BUFFER_EXTENSION_NAME);
    return mode==RETRY?VK_INCOMPLETE:VK_SUCCESS;
}
static VkResult format2(VkPhysicalDevice d,const VkPhysicalDeviceImageFormatInfo2 *r,VkImageFormatProperties2 *p) {
    CHECK(d==D && r->sType==VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_IMAGE_FORMAT_INFO_2);
    CHECK(r->type==VK_IMAGE_TYPE_2D && r->format==VK_FORMAT_R8G8B8A8_UNORM && !r->flags);
    CHECK(r->tiling==VK_IMAGE_TILING_OPTIMAL &&
        r->usage==(VK_IMAGE_USAGE_COLOR_ATTACHMENT_BIT|VK_IMAGE_USAGE_SAMPLED_BIT));
    const VkPhysicalDeviceExternalImageFormatInfo *ext=r->pNext;
    CHECK(ext && ext->sType==VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_EXTERNAL_IMAGE_FORMAT_INFO &&
          ext->handleType==HANDLE_TYPE && !ext->pNext);
    CHECK(p->sType==VK_STRUCTURE_TYPE_IMAGE_FORMAT_PROPERTIES_2);
    VkExternalImageFormatProperties *out=p->pNext;
    CHECK(out && out->sType==VK_STRUCTURE_TYPE_EXTERNAL_IMAGE_FORMAT_PROPERTIES);
    VkAndroidHardwareBufferUsageANDROID *usage=out->pNext;
    CHECK(usage && usage->sType==VK_STRUCTURE_TYPE_ANDROID_HARDWARE_BUFFER_USAGE_ANDROID && !usage->pNext);
    query++;
    if (mode==FORMAT_ERR) return VK_ERROR_FORMAT_NOT_SUPPORTED;
    usage->androidHardwareBufferUsage=mode==WRONG_USAGE?0:(GPU_FLAGS|PRIVATE_USAGE);
    if (mode==PROTECTED) usage->androidHardwareBufferUsage|=AHARDWAREBUFFER_USAGE_PROTECTED_CONTENT;
    out->externalMemoryProperties.externalMemoryFeatures=mode==NO_IMPORT?0:VK_EXTERNAL_MEMORY_FEATURE_IMPORTABLE_BIT;
    if (mode==DEDICATED) out->externalMemoryProperties.externalMemoryFeatures|=VK_EXTERNAL_MEMORY_FEATURE_DEDICATED_ONLY_BIT;
    out->externalMemoryProperties.compatibleHandleTypes=mode==WRONG_KIND?0:HANDLE_TYPE;
    p->imageFormatProperties=(VkImageFormatProperties){
        .maxExtent={mode==WIDTH?1079:1080,mode==HEIGHT?2399:2400,1},
        .maxMipLevels=mode==NO_MIP?0:1,.maxArrayLayers=mode==NO_ARRAY?0:1,
        .sampleCounts=mode==NO_SAMPLES?0:VK_SAMPLE_COUNT_1_BIT,
        .maxResourceSize=mode==SMALL?10367999:10368000};
    return VK_SUCCESS;
}
static int supported(const AHardwareBuffer_Desc *d) {
    CHECK(query==1 && d->width==1080 && d->height==2400 && d->layers==1);
    CHECK(!d->stride && !d->rfu0 && !d->rfu1 && d->format==AHARDWAREBUFFER_FORMAT_R8G8B8A8_UNORM);
    CHECK(d->usage==(GPU_FLAGS|PRIVATE_USAGE|(allocator?AHARDWAREBUFFER_USAGE_CPU_READ_OFTEN:0)));
    ++allocator;
    return mode!=REJECT && !(allocator==2 && mode==GPU_ONLY);
}
int main(void) {
    setvbuf(stdout,NULL,_IONBF,0);
    CHECK(getuid()==1000 && getgid()==1003 && access("/dev/dri/renderD128",F_OK)!=0);
    const struct br_ahb_api f={properties,extensions,format2,supported};
    const uint32_t api=VK_API_VERSION_1_1;
    CHECK(br_ahb_live(NULL,api,VK_NULL_HANDLE,VK_NULL_HANDLE).state==BR_AHB_BAD_INPUT);
    CHECK(br_ahb_query(NULL,api,D).state==BR_AHB_BAD_INPUT);
    CHECK(br_ahb_query(&f,api,VK_NULL_HANDLE).state==BR_AHB_BAD_INPUT);
    CHECK(br_ahb_query(&f,VK_API_VERSION_1_0,D).state==BR_AHB_VERSION);
    struct br_ahb_api partial=f;
    partial.format=NULL;
    CHECK(br_ahb_query(&partial,api,D).state==BR_AHB_BAD_INPUT);
    static const enum br_ahb_state expected[]={
        BR_AHB_DESCRIPTOR_SUPPORTED,BR_AHB_WRONG_DEVICE,BR_AHB_VERSION,
        BR_AHB_NO_EXTENSION,BR_AHB_EXTENSION_QUERY,BR_AHB_EXTENSION_QUERY,
        BR_AHB_EXTENSION_QUERY,BR_AHB_NO_EXTENSION,BR_AHB_WRONG_DEVICE,
        BR_AHB_FORMAT,BR_AHB_NOT_IMPORTABLE,BR_AHB_NOT_IMPORTABLE,
        BR_AHB_DIMENSIONS,BR_AHB_DIMENSIONS,BR_AHB_DIMENSIONS,BR_AHB_DIMENSIONS,
        BR_AHB_WRONG_DEVICE,BR_AHB_MISSING_USAGE,BR_AHB_MISSING_USAGE,BR_AHB_ALLOCATOR_UNSUPPORTED,
        BR_AHB_DESCRIPTOR_SUPPORTED,BR_AHB_DESCRIPTOR_SUPPORTED,BR_AHB_DIMENSIONS,
        BR_AHB_WRONG_DEVICE,BR_AHB_WRONG_DEVICE,BR_AHB_WRONG_DEVICE,BR_AHB_DIMENSIONS
    };
    _Static_assert(sizeof(expected)/sizeof(*expected)==NO_MIP+1,"scenario count");
    for (mode=0;mode<=NO_MIP;++mode) {
        allocator=query=0;
        struct br_ahb_result ans=br_ahb_query(&f,api,D);
        CHECK(ans.state==expected[mode]);
        CHECK(ans.dedicated_only==(mode==DEDICATED));
        CHECK(ans.cpu_read_descriptor_supported==(mode==GOOD || mode==DEDICATED));
        CHECK(allocator==(ans.state==BR_AHB_DESCRIPTOR_SUPPORTED?2:(mode==REJECT?1:0)));
    }
    printf("BRTEST simulated=%d physical=0 allocation=0 import=0\n",NO_MIP+1+5);
    return 0;
}
