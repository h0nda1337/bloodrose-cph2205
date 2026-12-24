/* SPDX-License-Identifier: MIT
 * Read-only Vulkan physical-device format survey. No VkDevice, allocations,
 * swapchains, images, native windows, private APIs or user data. */
#define VK_USE_PLATFORM_ANDROID_KHR 1
#include <vulkan/vulkan.h>
#include <android/hardware_buffer.h>
#include <stdio.h>
#include <string.h>
#define AHB VK_EXTERNAL_MEMORY_HANDLE_TYPE_ANDROID_HARDWARE_BUFFER_BIT_ANDROID
#define SAMPLE VK_IMAGE_USAGE_SAMPLED_BIT
#define TARGET VK_IMAGE_USAGE_COLOR_ATTACHMENT_BIT
static int survey(VkPhysicalDevice d) {
    VkPhysicalDeviceProperties p={0};
    vkGetPhysicalDeviceProperties(d,&p);
    if (p.vendorID!=0x1010 || p.deviceID!=0x24208504 || p.driverVersion!=5776728 ||
        p.deviceType!=VK_PHYSICAL_DEVICE_TYPE_INTEGRATED_GPU || p.apiVersion<VK_API_VERSION_1_1 ||
        !memchr(p.deviceName,0,sizeof(p.deviceName)) || !strstr(p.deviceName,"PowerVR Rogue GM9446"))
        return 2;
    VkExtensionProperties extensions[512];
    uint32_t count=512,extver=0;
    if (vkEnumerateDeviceExtensionProperties(d,NULL,&count,extensions)!=VK_SUCCESS || count>512) return 3;
    for (uint32_t i=0;i<count;++i)
        if (!strncmp(extensions[i].extensionName,VK_ANDROID_EXTERNAL_MEMORY_ANDROID_HARDWARE_BUFFER_EXTENSION_NAME,
                     VK_MAX_EXTENSION_NAME_SIZE)) extver=extensions[i].specVersion;
    printf("BRCAPS 1 %u %u\n",p.apiVersion,extver);
    if (!extver) return 0;
    static const VkFormat formats[]={
        VK_FORMAT_R8G8B8A8_UNORM,VK_FORMAT_R8G8B8A8_SRGB,VK_FORMAT_R5G6B5_UNORM_PACK16};
    static const VkImageUsageFlags usages[]={SAMPLE,TARGET,SAMPLE|TARGET,
        SAMPLE|TARGET|VK_IMAGE_USAGE_TRANSFER_SRC_BIT|VK_IMAGE_USAGE_TRANSFER_DST_BIT};
    for (unsigned i=0;i<3;i++) for (unsigned j=0;j<4;j++) for (unsigned k=0;k<4;k++) {
        VkPhysicalDeviceExternalImageFormatInfo external={
            .sType=VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_EXTERNAL_IMAGE_FORMAT_INFO,.handleType=AHB};
        VkPhysicalDeviceImageFormatInfo2 in={
            .sType=VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_IMAGE_FORMAT_INFO_2,
            .pNext=k?&external:NULL,.format=formats[i],.type=VK_IMAGE_TYPE_2D,
            .tiling=VK_IMAGE_TILING_OPTIMAL,.usage=usages[j]};
        VkAndroidHardwareBufferUsageANDROID usage={.sType=VK_STRUCTURE_TYPE_ANDROID_HARDWARE_BUFFER_USAGE_ANDROID};
        VkExternalImageFormatProperties ext={.sType=VK_STRUCTURE_TYPE_EXTERNAL_IMAGE_FORMAT_PROPERTIES};
        VkImageFormatProperties2 reply={.sType=VK_STRUCTURE_TYPE_IMAGE_FORMAT_PROPERTIES_2};
        if (k==1 || k==2) reply.pNext=&ext;
        if (k==2) ext.pNext=&usage;
        if (k==3) {reply.pNext=&usage;usage.pNext=&ext;}
        VkResult rc=vkGetPhysicalDeviceImageFormatProperties2(d,&in,&reply);
        VkExternalMemoryProperties caps={0};
        unsigned dims=0,flags=0;
        if (rc==VK_SUCCESS) {
            VkImageFormatProperties lim=reply.imageFormatProperties;
            dims=lim.maxExtent.width>=1080 && lim.maxExtent.height>=2400 &&
                lim.maxExtent.depth && lim.maxMipLevels && lim.maxArrayLayers &&
                (lim.sampleCounts&VK_SAMPLE_COUNT_1_BIT);
            caps=ext.externalMemoryProperties;
            uint64_t u=usage.androidHardwareBufferUsage;
            if (u&AHARDWAREBUFFER_USAGE_GPU_SAMPLED_IMAGE) flags|=1;
            if (u&AHARDWAREBUFFER_USAGE_GPU_FRAMEBUFFER) flags|=2;
            if (u&AHARDWAREBUFFER_USAGE_PROTECTED_CONTENT) flags|=4;
        }
        printf("BRFMT %u %u %u %d %u %u %u %u\n",i,j,k,rc,dims,caps.externalMemoryFeatures,
               !!(caps.compatibleHandleTypes&AHB),flags);
    }
    return 0;
}
int main(void) {
    VkApplicationInfo app={.sType=VK_STRUCTURE_TYPE_APPLICATION_INFO,
        .pApplicationName="BloodRoseFormatQuery",.apiVersion=VK_API_VERSION_1_1};
    VkInstanceCreateInfo ci={.sType=VK_STRUCTURE_TYPE_INSTANCE_CREATE_INFO,.pApplicationInfo=&app};
    VkInstance i=VK_NULL_HANDLE;
    if (vkCreateInstance(&ci,NULL,&i)!=VK_SUCCESS) return 4;
    VkPhysicalDevice list[8];
    uint32_t n=8;
    int rc=5;
    if (vkEnumeratePhysicalDevices(i,&n,list)==VK_SUCCESS && n>0 && n<=8)
        for (uint32_t x=0;x<n;x++) {
            rc=survey(list[x]);
            if (rc!=2) break;
        }
    vkDestroyInstance(i,NULL);
    return rc;
}
