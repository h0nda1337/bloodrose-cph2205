/* SPDX-License-Identifier: MIT
 * AArch64 Android Vulkan HAL client for a display-less diagnostic.
 * Public ABI: AOSP android-13.0.0_r1 hardware.h and hwvulkan.h.
 * No framework or property service runs in this tiny initramfs.
 */
#include <stddef.h>
#include <dlfcn.h>
#if !defined(__ANDROID__) || !defined(__aarch64__) || defined(HOST_REFERENCE)
#error This HAL path requires an ARM64 Android target
#endif
struct hw_module_t;
struct hw_device_t;
struct hw_module_methods_t {
    int (*open)(const struct hw_module_t *, const char *, struct hw_device_t **);
};
struct hw_module_t {
    uint32_t tag;
    uint16_t module_api_version, hal_api_version;
    const char *id, *name, *author;
    struct hw_module_methods_t *methods;
    void *dso;
    uint64_t reserved[25];
};
struct hw_device_t {
    uint32_t tag, version;
    struct hw_module_t *module;
    uint64_t reserved[12];
    int (*close)(struct hw_device_t *);
};
struct hwvulkan_device_t {
    struct hw_device_t common;
    PFN_vkEnumerateInstanceExtensionProperties enumerate;
    PFN_vkCreateInstance create;
    PFN_vkGetInstanceProcAddr get;
};
_Static_assert(offsetof(struct hw_module_t,methods)==32, "HAL module ABI");
_Static_assert(offsetof(struct hwvulkan_device_t,create)==128, "HAL device ABI");

#define INSTANCE_API(X) \
    X(vkEnumeratePhysicalDevices) \
    X(vkGetPhysicalDeviceProperties) \
    X(vkGetPhysicalDeviceQueueFamilyProperties) \
    X(vkGetPhysicalDeviceImageFormatProperties) \
    X(vkCreateDevice) \
    X(vkGetPhysicalDeviceMemoryProperties) \
    X(vkDestroyInstance)
#define DEVICE_API(X) \
    X(vkAllocateMemory) \
    X(vkCreateShaderModule) \
    X(vkGetDeviceQueue) \
    X(vkCreateImage) \
    X(vkGetImageMemoryRequirements) \
    X(vkBindImageMemory) \
    X(vkCreateImageView) \
    X(vkCreateBuffer) \
    X(vkGetBufferMemoryRequirements) \
    X(vkBindBufferMemory) \
    X(vkMapMemory) \
    X(vkCreateRenderPass) \
    X(vkCreateFramebuffer) \
    X(vkCreatePipelineLayout) \
    X(vkCreateGraphicsPipelines) \
    X(vkCreateCommandPool) \
    X(vkAllocateCommandBuffers) \
    X(vkCreateFence) \
    X(vkResetFences) \
    X(vkResetCommandBuffer) \
    X(vkBeginCommandBuffer) \
    X(vkCmdBeginRenderPass) \
    X(vkCmdBindPipeline) \
    X(vkCmdPushConstants) \
    X(vkCmdDraw) \
    X(vkCmdEndRenderPass) \
    X(vkCmdPipelineBarrier) \
    X(vkCmdCopyImageToBuffer) \
    X(vkEndCommandBuffer) \
    X(vkQueueSubmit) \
    X(vkWaitForFences) \
    X(vkInvalidateMappedMemoryRanges) \
    X(vkDestroyFence) \
    X(vkDestroyCommandPool) \
    X(vkDestroyPipeline) \
    X(vkDestroyPipelineLayout) \
    X(vkDestroyShaderModule) \
    X(vkDestroyFramebuffer) \
    X(vkDestroyRenderPass) \
    X(vkUnmapMemory) \
    X(vkDestroyBuffer) \
    X(vkFreeMemory) \
    X(vkDestroyImageView) \
    X(vkDestroyImage) \
    X(vkDestroyDevice)
#define BR_DECLARE(name) static PFN_##name name;
INSTANCE_API(BR_DECLARE)
DEVICE_API(BR_DECLARE)
#undef BR_DECLARE
static PFN_vkCreateInstance vkCreateInstance;
static PFN_vkGetInstanceProcAddr instance_proc;
static PFN_vkGetDeviceProcAddr device_proc;
static struct hw_device_t *hal;

static void step(unsigned id)
{
    printf("BR_STAGE %u\n", id);
    fflush(stdout);
}

static void hal_open(void)
{
    step(1);
    void *driver=dlopen("/vendor/lib64/hw/vulkan.mt6779.so", RTLD_NOW | RTLD_LOCAL);
    if (!driver) {
        fprintf(stderr,"BR_LINK %s\n",dlerror());
        die("dlopen",-1);
    }
    step(2);
    struct hw_module_t *module=dlsym(driver,"HMI");
    NEED(module && module->tag==0x48574d54 && module->id && !strcmp(module->id,"vulkan") &&
         module->methods && module->methods->open,"hal-module");
    module->dso=driver;
    int err=module->methods->open(module,"vk0",&hal);
    if (err) die("hal-open",err);
    NEED(hal && hal->tag==0x48574454, "hal-device");
    struct hwvulkan_device_t *vk=(struct hwvulkan_device_t *)hal;
    NEED(vk->enumerate && vk->create && vk->get,"hal-api");
    vkCreateInstance=vk->create;
    instance_proc=vk->get;
    step(3);
}

static inline void instance_api(VkInstance instance)
{
    device_proc=(PFN_vkGetDeviceProcAddr)instance_proc(instance,"vkGetDeviceProcAddr");
    NEED(device_proc,"vkGetDeviceProcAddr");
#define BR_BIND(name) name=(PFN_##name)instance_proc(instance,#name); NEED(name,#name);
    INSTANCE_API(BR_BIND)
#undef BR_BIND
    step(4);
}
static inline void device_api(VkDevice device)
{
#define BR_BIND(name) name=(PFN_##name)device_proc(device,#name); NEED(name,#name);
    DEVICE_API(BR_BIND)
#undef BR_BIND
    step(6);
}
static void hal_end(void)
{
    if (hal->close) NEED(!hal->close(hal),"hal-close");
    step(10);
}
#define BR_STEP(num) step(num)
