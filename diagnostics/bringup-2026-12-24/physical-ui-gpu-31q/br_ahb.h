/* SPDX-License-Identifier: MIT
 * AHardwareBuffer format preflight for a Vulkan 1.1 instance. Nothing
 * here allocates/imports buffers, changes a driver or creates images.
 * The caller owns the instance and physical device for the whole call.
 */
#ifndef BR_AHB_H
#define BR_AHB_H
#define VK_USE_PLATFORM_ANDROID_KHR 1
#define VK_NO_PROTOTYPES 1
#include <vulkan/vulkan.h>
#include <android/hardware_buffer.h>
#include <stdint.h>
enum br_ahb_state {
    BR_AHB_NOT_RUN, BR_AHB_BAD_INPUT, BR_AHB_WRONG_DEVICE, BR_AHB_VERSION,
    BR_AHB_EXTENSION_QUERY, BR_AHB_NO_EXTENSION, BR_AHB_FORMAT,
    BR_AHB_NOT_IMPORTABLE, BR_AHB_DIMENSIONS, BR_AHB_MISSING_USAGE,
    BR_AHB_ALLOCATOR_UNSUPPORTED, BR_AHB_DESCRIPTOR_SUPPORTED
};
struct br_ahb_api {
    PFN_vkGetPhysicalDeviceProperties properties;
    PFN_vkEnumerateDeviceExtensionProperties ext;
    PFN_vkGetPhysicalDeviceImageFormatProperties2 format;
    int (*supported)(const AHardwareBuffer_Desc *);
};
struct br_ahb_result {
    enum br_ahb_state state;
    uint32_t dedicated_only;
    uint32_t cpu_read_descriptor_supported;
};
/* Only pass dispatch functions from a live instance created at the
 * indicated version. A positive result is not an import or draw. */
struct br_ahb_result br_ahb_query(const struct br_ahb_api *api,
    uint32_t instance_version, VkPhysicalDevice physical);
struct br_ahb_result br_ahb_live(PFN_vkGetInstanceProcAddr lookup,
    uint32_t instance_version,VkInstance instance,VkPhysicalDevice physical);
#endif
