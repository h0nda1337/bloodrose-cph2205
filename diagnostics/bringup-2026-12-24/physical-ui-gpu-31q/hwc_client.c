/* SPDX-License-Identifier: MIT
 * Private HWVulkan client for a single, serialized HWC EGL context.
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
#include "br_gpu_diag.h"
#include "br_ahb.h"
#include <stdatomic.h>
#include <errno.h>
static _Atomic unsigned checkpoint;
static _Atomic unsigned ahb_status;
static uint32_t client_api;
__attribute__((visibility("default"))) unsigned br_zink_ahb_status_v1(void) {
    return atomic_load(&ahb_status);
}
static inline void mark(unsigned step,unsigned detail) {
    atomic_store(&checkpoint,br_info(step,detail));
}
static unsigned category(VkResult r) {
    if (r==VK_SUCCESS) return 0;
    if (r<0 && r>=-31) return (unsigned)(-r);
    if (r>0 && r<31) return (unsigned)r+32;
    return 63;
}
__attribute__((visibility("default"))) unsigned br_zink_status_v1(void) {
    return atomic_load(&checkpoint);
}

static struct hwvulkan_device_t *hal;
static VkInstance current;
static PFN_vkGetDeviceProcAddr query_device;
static int br_gm9446(const VkPhysicalDeviceProperties *r) {
    return r && r->vendorID==0x1010 && r->deviceID==0x24208504 &&
        r->driverVersion==5776728 && r->deviceType==VK_PHYSICAL_DEVICE_TYPE_INTEGRATED_GPU &&
        strstr(r->deviceName,"PowerVR Rogue GM9446");
}
static void finish_hal(void)
{
    if (hal && hal->common.close) {
        (void)hal->common.close(&hal->common);
    }
    hal=NULL;
}

__attribute__((constructor)) static void init_client(void)
{
    struct utsname host;
    struct stat st;
    mark(BS_CLIENT,0);
    if (getuid()!=1000 || getgid()!=1003 || geteuid()!=1000 || getegid()!=1003 ||
        uname(&host) || strncmp(host.release,"6.6.89-cph2205-lab",sizeof("6.6.89-cph2205-lab")-1)) return;
    void *driver=dlopen("/vendor/lib64/hw/vulkan.mt6779.so",RTLD_NOW|RTLD_LOCAL);
    if (!driver) { mark(BS_VK_DSO,br_link_detail(dlerror())); return; }
    mark(BS_HMI,0);
    struct hw_module_t *m=dlsym(driver,"HMI");
    if (!m || m->tag!=0x48574d54 || !m->id || strcmp(m->id,"vulkan") ||
        !m->methods || !m->methods->open) return;
    mark(BS_NODE,0);
    if (lstat("/dev/dri/renderD128",&st) || !S_ISCHR(st.st_mode) ||
        st.st_rdev!=makedev(226,128)) return;
    if (access("/dev/dri/renderD128",R_OK|W_OK)) { mark(BS_RENDER_NODE,(unsigned)errno); return; }
    if (access("/dev/pvr_sync",R_OK|W_OK)) { mark(BS_SYNC_NODE,(unsigned)errno); return; }
    m->dso=driver;
    struct hw_device_t *d=NULL;
    int rc=m->methods->open(m,"vk0",&d);
    if (rc || !d || d->tag!=0x48574454) {
        mark(BS_OPEN,rc<0?0u-(unsigned)rc:(unsigned)rc);
        return;
    }
    hal=(struct hwvulkan_device_t *)d;
    if (!hal->create || !hal->get || !hal->enumerate || atexit(finish_hal)) {
        mark(BS_API,0);
        finish_hal();
    } else mark(BS_HAL,0);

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
    if (!hal || !count) return VK_ERROR_INITIALIZATION_FAILED;
    VkResult rc=hal->enumerate(NULL,count,list);
    mark(BS_EXTENSIONS,category(rc));
    return rc;
}

VKAPI_ATTR VkResult VKAPI_CALL
vkCreateInstance(const VkInstanceCreateInfo *info,const VkAllocationCallbacks *allocator,VkInstance *i)
{
    if (!hal || !info || !i || current) return VK_ERROR_INITIALIZATION_FAILED;
    if (info->enabledLayerCount) return VK_ERROR_LAYER_NOT_PRESENT;
    VkResult r=hal->create(info,allocator,i);
    mark(BS_INSTANCE,category(r));
    if (r==VK_SUCCESS) {
        if (!*i) return VK_ERROR_INITIALIZATION_FAILED;
        current=*i;
        client_api=info->pApplicationInfo?info->pApplicationInfo->apiVersion:VK_API_VERSION_1_0;
        atomic_store(&ahb_status,0);
        mark(BS_INSTANCE_OK,0);
        query_device=(PFN_vkGetDeviceProcAddr)hal->get(current,"vkGetDeviceProcAddr");
        if (!query_device) {
            PFN_vkDestroyInstance close=(PFN_vkDestroyInstance)hal->get(current,"vkDestroyInstance");
            if (close) close(current,allocator);
            current=*i=VK_NULL_HANDLE;
            return VK_ERROR_INITIALIZATION_FAILED;
        }
        mark(BS_DEVICE_QUERY,0);
    }
    return r;
}

#define INSTANCE(fn) \
    PFN_##fn call=(PFN_##fn)vkGetInstanceProcAddr(current,#fn); \
    if (!current || !call) return VK_ERROR_INITIALIZATION_FAILED
#define DEVICE(fn) \
    PFN_##fn call=(PFN_##fn)vkGetDeviceProcAddr(d,#fn); \
    if (!call) return VK_ERROR_INITIALIZATION_FAILED

VKAPI_ATTR void VKAPI_CALL
vkDestroyInstance(VkInstance i,const VkAllocationCallbacks *a)
{
    if (i!=current) return;
    PFN_vkDestroyInstance call=(PFN_vkDestroyInstance)vkGetInstanceProcAddr(current,"vkDestroyInstance");
    if (!current || !call) return;
    call(i,a);
    current=VK_NULL_HANDLE;
    query_device=NULL;
}

VKAPI_ATTR VkResult VKAPI_CALL
vkEnumeratePhysicalDevices(VkInstance i,uint32_t *n,VkPhysicalDevice *p)
{
    if (i!=current) return VK_ERROR_INITIALIZATION_FAILED;
    INSTANCE(vkEnumeratePhysicalDevices);
    VkResult rc=call(i,n,p);
    mark(p?BS_LIST:BS_COUNT,category(rc));
    if (rc==VK_SUCCESS && n && *n && p) mark(BS_CHOSEN,0);
    return rc;
}
VKAPI_ATTR void VKAPI_CALL
vkGetPhysicalDeviceProperties(VkPhysicalDevice p,VkPhysicalDeviceProperties *r)
{
    PFN_vkGetPhysicalDeviceProperties call=(PFN_vkGetPhysicalDeviceProperties)vkGetInstanceProcAddr(current,"vkGetPhysicalDeviceProperties");
    if (!current || !call) return;
    call(p,r);
}
VKAPI_ATTR void VKAPI_CALL
vkGetPhysicalDeviceQueueFamilyProperties(VkPhysicalDevice p,uint32_t *n,VkQueueFamilyProperties *r)
{
    PFN_vkGetPhysicalDeviceQueueFamilyProperties call=(PFN_vkGetPhysicalDeviceQueueFamilyProperties)vkGetInstanceProcAddr(current,"vkGetPhysicalDeviceQueueFamilyProperties");
    if (!current || !call) return;
    call(p,n,r);
}
VKAPI_ATTR void VKAPI_CALL
vkGetPhysicalDeviceMemoryProperties(VkPhysicalDevice p,VkPhysicalDeviceMemoryProperties *r)
{
    PFN_vkGetPhysicalDeviceMemoryProperties call=(PFN_vkGetPhysicalDeviceMemoryProperties)vkGetInstanceProcAddr(current,"vkGetPhysicalDeviceMemoryProperties");
    if (!current || !call) return;
    call(p,r);
}
VKAPI_ATTR void VKAPI_CALL
vkGetPhysicalDeviceFeatures(VkPhysicalDevice p,VkPhysicalDeviceFeatures *r)
{
    PFN_vkGetPhysicalDeviceFeatures call=(PFN_vkGetPhysicalDeviceFeatures)vkGetInstanceProcAddr(current,"vkGetPhysicalDeviceFeatures");
    if (!current || !call) return;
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
    VkPhysicalDeviceProperties props={0};
    vkGetPhysicalDeviceProperties(p,&props);
    mark(BS_VERIFY,0);
    if (!br_gm9446(&props)) return VK_ERROR_INITIALIZATION_FAILED;
    INSTANCE(vkCreateDevice);
    VkResult r=call(p,info,a,d);
    mark(r==VK_SUCCESS?BS_LOGICAL_OK:BS_LOGICAL,category(r));
    /* Preserve the device result. Query only, without requesting extra
     * extensions or allocating/importing buffers for this drawing path. */
    if (r==VK_SUCCESS && !atomic_load(&ahb_status)) {
        struct br_ahb_result q=br_ahb_live(vkGetInstanceProcAddr,client_api,current,p);
        unsigned code=(unsigned)q.state;
        if (q.state==BR_AHB_DESCRIPTOR_SUPPORTED)
            code|=(q.dedicated_only<<4)|(q.cpu_read_descriptor_supported<<5);
        atomic_store(&ahb_status,code);
    }
    return r;
}
VKAPI_ATTR void VKAPI_CALL
vkGetDeviceQueue(VkDevice d,uint32_t family,uint32_t index,VkQueue *queue)
{
    PFN_vkGetDeviceQueue call=(PFN_vkGetDeviceQueue)vkGetDeviceProcAddr(d,"vkGetDeviceQueue");
    if (!call) { *queue=VK_NULL_HANDLE; return; }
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
