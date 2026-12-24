/* SPDX-License-Identifier: MIT */
#include "br_ahb.h"
#include <string.h>
#include <stdlib.h>
#define BR_WIDTH 1080u
#define BR_HEIGHT 2400u
static int has_ahb(const struct br_ahb_api *f,VkPhysicalDevice d) {
    uint32_t n=0;
    VkResult r=f->ext(d,NULL,&n,NULL);
    if (r!=VK_SUCCESS || n>1024) return -1;
    if (!n) return 0;
    VkExtensionProperties *props=calloc(n,sizeof(*props));
    if (!props) return -1;
    uint32_t count=n;
    r=f->ext(d,NULL,&count,props);
    int found=0;
    if (r!=VK_SUCCESS || count>n) found=-1;
    else for (uint32_t i=0;i<count;i++) {
        if (!strncmp(props[i].extensionName,
              VK_ANDROID_EXTERNAL_MEMORY_ANDROID_HARDWARE_BUFFER_EXTENSION_NAME,
              VK_MAX_EXTENSION_NAME_SIZE)) {found=1;break;}
    }
    free(props);
    return found;
}
struct br_ahb_result br_ahb_query(const struct br_ahb_api *f,
    uint32_t instance_version,VkPhysicalDevice d) {
    struct br_ahb_result result={0};
#define STOP(code) do {result.state=(code);return result;} while (0)
    if (!f || !f->properties || !f->ext || !f->format || !f->supported || !d)
        STOP(BR_AHB_BAD_INPUT);
    if (instance_version<VK_API_VERSION_1_1) STOP(BR_AHB_VERSION);
    VkPhysicalDeviceProperties p={0};
    f->properties(d,&p);
    if (p.vendorID!=0x1010 || p.deviceID!=0x24208504 || p.driverVersion!=5776728 ||
        p.deviceType!=VK_PHYSICAL_DEVICE_TYPE_INTEGRATED_GPU ||
        !memchr(p.deviceName,0,sizeof(p.deviceName)) ||
        !strstr(p.deviceName,"PowerVR Rogue GM9446")) STOP(BR_AHB_WRONG_DEVICE);
    if (p.apiVersion<VK_API_VERSION_1_1) STOP(BR_AHB_VERSION);
    int available=has_ahb(f,d);
    if (available<0) STOP(BR_AHB_EXTENSION_QUERY);
    if (!available) STOP(BR_AHB_NO_EXTENSION);
    const VkExternalMemoryHandleTypeFlagBits kind=
        VK_EXTERNAL_MEMORY_HANDLE_TYPE_ANDROID_HARDWARE_BUFFER_BIT_ANDROID;
    VkPhysicalDeviceExternalImageFormatInfo external={
        .sType=VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_EXTERNAL_IMAGE_FORMAT_INFO,.handleType=kind};
    VkPhysicalDeviceImageFormatInfo2 req={
        .sType=VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_IMAGE_FORMAT_INFO_2,.pNext=&external,
        .format=VK_FORMAT_R8G8B8A8_UNORM,.type=VK_IMAGE_TYPE_2D,
        .tiling=VK_IMAGE_TILING_OPTIMAL,
        .usage=VK_IMAGE_USAGE_COLOR_ATTACHMENT_BIT|VK_IMAGE_USAGE_SAMPLED_BIT};
    VkAndroidHardwareBufferUsageANDROID usage={
        .sType=VK_STRUCTURE_TYPE_ANDROID_HARDWARE_BUFFER_USAGE_ANDROID};
    VkExternalImageFormatProperties out={
        .sType=VK_STRUCTURE_TYPE_EXTERNAL_IMAGE_FORMAT_PROPERTIES,.pNext=&usage};
    VkImageFormatProperties2 reply={
        .sType=VK_STRUCTURE_TYPE_IMAGE_FORMAT_PROPERTIES_2,.pNext=&out};
    if (f->format(d,&req,&reply)!=VK_SUCCESS) STOP(BR_AHB_FORMAT);
    VkExternalMemoryProperties m=out.externalMemoryProperties;
    if (!(m.externalMemoryFeatures&VK_EXTERNAL_MEMORY_FEATURE_IMPORTABLE_BIT) ||
        !(m.compatibleHandleTypes&kind)) STOP(BR_AHB_NOT_IMPORTABLE);
    result.dedicated_only=!!(m.externalMemoryFeatures&VK_EXTERNAL_MEMORY_FEATURE_DEDICATED_ONLY_BIT);
    VkImageFormatProperties a=reply.imageFormatProperties;
    if (a.maxExtent.width<BR_WIDTH || a.maxExtent.height<BR_HEIGHT || !a.maxExtent.depth ||
        a.maxMipLevels<1 || a.maxArrayLayers<1 || !(a.sampleCounts&VK_SAMPLE_COUNT_1_BIT) ||
        a.maxResourceSize<(VkDeviceSize)BR_WIDTH*BR_HEIGHT*4) STOP(BR_AHB_DIMENSIONS);
    const uint64_t gpu=AHARDWAREBUFFER_USAGE_GPU_SAMPLED_IMAGE|AHARDWAREBUFFER_USAGE_GPU_FRAMEBUFFER;
    const uint64_t flags=usage.androidHardwareBufferUsage;
    if ((flags&gpu)!=gpu || (flags&AHARDWAREBUFFER_USAGE_PROTECTED_CONTENT)) STOP(BR_AHB_MISSING_USAGE);
    AHardwareBuffer_Desc desc={.width=BR_WIDTH,.height=BR_HEIGHT,.layers=1,
        .format=AHARDWAREBUFFER_FORMAT_R8G8B8A8_UNORM,.usage=flags};
    if (f->supported(&desc)!=1) STOP(BR_AHB_ALLOCATOR_UNSUPPORTED);
    desc.usage|=AHARDWAREBUFFER_USAGE_CPU_READ_OFTEN;
    result.cpu_read_descriptor_supported=(f->supported(&desc)==1);
    STOP(BR_AHB_DESCRIPTOR_SUPPORTED);
#undef STOP
}
struct br_ahb_result br_ahb_live(PFN_vkGetInstanceProcAddr lookup,
    uint32_t instance_version,VkInstance instance,VkPhysicalDevice d) {
    if (!lookup || !instance || !d) return (struct br_ahb_result){.state=BR_AHB_BAD_INPUT};
    if (instance_version<VK_API_VERSION_1_1)
        return (struct br_ahb_result){.state=BR_AHB_VERSION};
#define GET(name) (PFN_vk##name)lookup(instance,"vk" #name)
    struct br_ahb_api f={.properties=GET(GetPhysicalDeviceProperties),
        .format=GET(GetPhysicalDeviceImageFormatProperties2),
        .ext=GET(EnumerateDeviceExtensionProperties),.supported=AHardwareBuffer_isSupported};
#undef GET
    return br_ahb_query(&f,instance_version,d);
}
