/* SPDX-License-Identifier: MIT
 * Private, single-instance OSMesa test, not a system Vulkan loader.
 * Link the original 22.1.7 ARM64 objects directly to Android's HWVulkan
 * interface, in the same no-window environment as the Vulkan control.
 * There is no fallback ICD and the application cannot load extra layers.
 */
#include <vulkan/vulkan.h>
#include <stdio.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#include <sys/stat.h>
#include <sys/sysmacros.h>
#include <sys/utsname.h>
#include "br_hardware.h"

static struct hwvulkan_device_t *hal;
static VkInstance current;
static PFN_vkGetDeviceProcAddr query_device;
static _Noreturn void stop(unsigned code)
{
    fprintf(stderr,"BR_MESA stop=%u\n",code);
    _exit((int)code);
}

static void finish_hal(void)
{
    if (hal && hal->common.close) {
        if (hal->common.close(&hal->common)) stop(75);
    }
    hal=NULL;
}

__attribute__((constructor)) static void init_client(void)
{
    struct utsname host;
    struct stat st;
    if (getuid()!=2000 || getgid()!=1003 || geteuid()!=2000 || getegid()!=1003 ||
        uname(&host) || strncmp(host.release,"6.6.89-cph2205-lab",sizeof("6.6.89-cph2205-lab")-1)) stop(64);
    void *driver=dlopen("/vendor/lib64/hw/vulkan.mt6779.so",RTLD_NOW|RTLD_LOCAL);
    if (!driver) stop(65);
    struct hw_module_t *m=dlsym(driver,"HMI");
    if (!m || m->tag!=0x48574d54 || !m->id || strcmp(m->id,"vulkan") ||
        !m->methods || !m->methods->open) stop(66);
    if (lstat("/dev/dri/renderD128",&st) || !S_ISCHR(st.st_mode) ||
        st.st_rdev!=makedev(226,128)) stop(67);
    m->dso=driver;
    struct hw_device_t *d=NULL;
    if (m->methods->open(m,"vk0",&d) || !d || d->tag!=0x48574454) stop(68);
    hal=(struct hwvulkan_device_t *)d;
    if (!hal->create || !hal->get || !hal->enumerate || atexit(finish_hal)) stop(69);
    fputs("BR_MESA hal=1\n",stderr);
}

VKAPI_ATTR PFN_vkVoidFunction VKAPI_CALL
vkGetInstanceProcAddr(VkInstance i,const char *name)
{
    if (!hal || !name) return NULL;
    return hal->get(i,name);
}

VKAPI_ATTR PFN_vkVoidFunction VKAPI_CALL
vkGetDeviceProcAddr(VkDevice d,const char *name)
{
    if (!query_device || !d || !name) return NULL;
    return query_device(d,name);
}

VKAPI_ATTR VkResult VKAPI_CALL
vkEnumerateInstanceLayerProperties(uint32_t *count,VkLayerProperties *list)
{
    (void)list;
    if (!count) return VK_ERROR_INITIALIZATION_FAILED;
    *count=0;
    return VK_SUCCESS;
}

VKAPI_ATTR VkResult VKAPI_CALL
vkEnumerateInstanceExtensionProperties(const char *layer,uint32_t *count,VkExtensionProperties *list)
{
    if (layer) return VK_ERROR_LAYER_NOT_PRESENT;
    return hal->enumerate(NULL,count,list);
}

VKAPI_ATTR VkResult VKAPI_CALL
vkCreateInstance(const VkInstanceCreateInfo *info,const VkAllocationCallbacks *allocator,VkInstance *i)
{
    if (!info || !i || current) return VK_ERROR_INITIALIZATION_FAILED;
    if (info->enabledLayerCount) return VK_ERROR_LAYER_NOT_PRESENT;
    VkResult r=hal->create(info,allocator,i);
    if (r==VK_SUCCESS) {
        if (!*i) stop(70);
        current=*i;
        query_device=(PFN_vkGetDeviceProcAddr)hal->get(current,"vkGetDeviceProcAddr");
        if (!query_device) stop(71);
        fputs("BR_MESA instance=1\n",stderr);
    }
    return r;
}

#define INSTANCE(fn) \
    PFN_##fn call=(PFN_##fn)vkGetInstanceProcAddr(current,#fn); \
    if (!current || !call) stop(72)
#define DEVICE(fn) \
    PFN_##fn call=(PFN_##fn)vkGetDeviceProcAddr(d,#fn); \
    if (!call) stop(73)

VKAPI_ATTR void VKAPI_CALL
vkDestroyInstance(VkInstance i,const VkAllocationCallbacks *a)
{
    if (i!=current) stop(74);
    INSTANCE(vkDestroyInstance);
    call(i,a);
    current=VK_NULL_HANDLE;
    query_device=NULL;
}

VKAPI_ATTR VkResult VKAPI_CALL
vkEnumeratePhysicalDevices(VkInstance i,uint32_t *n,VkPhysicalDevice *p)
{
    if (i!=current) return VK_ERROR_INITIALIZATION_FAILED;
    INSTANCE(vkEnumeratePhysicalDevices);
    return call(i,n,p);
}
VKAPI_ATTR void VKAPI_CALL
vkGetPhysicalDeviceProperties(VkPhysicalDevice p,VkPhysicalDeviceProperties *r)
{
    INSTANCE(vkGetPhysicalDeviceProperties);
    call(p,r);
    if (r->vendorID!=0x1010 || r->deviceID!=0x24208504 || r->driverVersion!=5776728 ||
        r->deviceType!=VK_PHYSICAL_DEVICE_TYPE_INTEGRATED_GPU ||
        !strstr(r->deviceName,"PowerVR Rogue GM9446")) stop(76);
}
VKAPI_ATTR void VKAPI_CALL
vkGetPhysicalDeviceQueueFamilyProperties(VkPhysicalDevice p,uint32_t *n,VkQueueFamilyProperties *r)
{
    INSTANCE(vkGetPhysicalDeviceQueueFamilyProperties);
    call(p,n,r);
}
VKAPI_ATTR void VKAPI_CALL
vkGetPhysicalDeviceMemoryProperties(VkPhysicalDevice p,VkPhysicalDeviceMemoryProperties *r)
{
    INSTANCE(vkGetPhysicalDeviceMemoryProperties);
    call(p,r);
}
VKAPI_ATTR void VKAPI_CALL
vkGetPhysicalDeviceFeatures(VkPhysicalDevice p,VkPhysicalDeviceFeatures *r)
{
    INSTANCE(vkGetPhysicalDeviceFeatures);
    call(p,r);
}
VKAPI_ATTR VkResult VKAPI_CALL
vkEnumerateDeviceExtensionProperties(VkPhysicalDevice p,const char *layer,uint32_t *n,VkExtensionProperties *r)
{
    INSTANCE(vkEnumerateDeviceExtensionProperties);
    if (layer) return VK_ERROR_LAYER_NOT_PRESENT;
    return call(p,NULL,n,r);
}
VKAPI_ATTR VkResult VKAPI_CALL
vkCreateDevice(VkPhysicalDevice p,const VkDeviceCreateInfo *info,const VkAllocationCallbacks *a,VkDevice *d)
{
    INSTANCE(vkCreateDevice);
    VkResult r=call(p,info,a,d);
    if (r==VK_SUCCESS) fputs("BR_MESA device=1\n",stderr);
    return r;
}
VKAPI_ATTR void VKAPI_CALL
vkGetDeviceQueue(VkDevice d,uint32_t family,uint32_t index,VkQueue *queue)
{
    DEVICE(vkGetDeviceQueue);
    call(d,family,index,queue);
}
VKAPI_ATTR VkResult VKAPI_CALL
vkCreateGraphicsPipelines(VkDevice d,VkPipelineCache cache,uint32_t n,
     const VkGraphicsPipelineCreateInfo *info,const VkAllocationCallbacks *a,VkPipeline *pipes)
{
    DEVICE(vkCreateGraphicsPipelines);
    return call(d,cache,n,info,a,pipes);
}
VKAPI_ATTR VkResult VKAPI_CALL
vkCreateComputePipelines(VkDevice d,VkPipelineCache cache,uint32_t n,
     const VkComputePipelineCreateInfo *info,const VkAllocationCallbacks *a,VkPipeline *pipes)
{
    DEVICE(vkCreateComputePipelines);
    return call(d,cache,n,info,a,pipes);
}
