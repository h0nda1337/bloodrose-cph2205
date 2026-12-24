// SPDX-License-Identifier: MIT
/* Offscreen diagnostic. The recovery build uses Android's hardware Vulkan HAL.
 * Device gates run before making a logical device. The deliberately separate
 * Linux reference binary must never count as evidence of target acceleration.
 */
#include <stdint.h>
#include <unistd.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/utsname.h>
#include <vulkan/vulkan.h>
#include "shaders.h"
#ifdef BR_HAL
#include "vk_events.h"
#define PHASE(x) atomic_store(&bind_phase,(x))
#else
#define PHASE(x) ((void)0)
#endif
#if defined(HOST_REFERENCE) && defined(__ANDROID__)
#error The host reference cannot be compiled for Android
#endif

enum { W = 128, H = 96, N = W*H, BYTES = N*4, PASSES = 2 };
static const uint8_t expect[4][4] = {
    {3, 1, 0, 255}, {233, 120, 57, 255},
    {242, 230, 223, 255}, {128, 50, 25, 255},
};
static void die(const char *why, int result)
{
#ifdef BR_HAL
    emit_events();
#endif
    fprintf(stderr, "BR_VK status=failed step=%s result=%d verified=0\n", why, result);
    /* Don't block indefinitely in a driver cleanup on a timed-out submission. */
    _exit(1);
}
#define VK(call) do { VkResult r_=(call); if (r_!=VK_SUCCESS) die(#call,(int)r_); } while (0)
#define NEED(expr,name) do { if (!(expr)) die(name,-1); } while (0)
#ifdef BR_HAL
#include "hal.h"
#else
#define BR_STEP(num) ((void)0)
#endif

#if defined(BR_STOCK)
#if !defined(__ANDROID__) || defined(BR_HAL) || defined(HOST_REFERENCE)
#error Independent ColorOS control only
#endif
#include <sys/system_properties.h>
static int target_drm(void)
{
    char model[PROP_VALUE_MAX],ota[PROP_VALUE_MAX],mode[PROP_VALUE_MAX];
    struct utsname un;
    return !uname(&un) && !strcmp(un.release,"4.19.191+") &&
        __system_property_get("ro.product.model",model)>0 && !strcmp(model,"CPH2205") &&
        __system_property_get("ro.build.version.ota",ota)>0 && !strncmp(ota,"CPH2205_11.F.72_",16) &&
        __system_property_get("ro.bootmode",mode)>0 && !strcmp(mode,"normal");
}
#elif !defined(HOST_REFERENCE)
static int target_drm(void)
{
    struct utsname un;
    if (uname(&un) || strncmp(un.release, "6.6.89-cph2205-lab-", sizeof("6.6.89-cph2205-lab-")-1))
        return 0;
    for (unsigned i=128; i<144; ++i) {
        char path[96], node[512], driver[512];
        snprintf(path, sizeof(path), "/sys/class/drm/renderD%u", i);
        ssize_t len=readlink(path,node,sizeof(node)-1);
        if (len<=0 || len>=(ssize_t)sizeof(node)-1) continue;
        node[len]=0;
        if (!strstr(node,"13000000.mfg_lorne")) continue;
        snprintf(path,sizeof(path),"/sys/class/drm/renderD%u/device/driver",i);
        len=readlink(path,driver,sizeof(driver)-1);
        if (len<=0 || len>=(ssize_t)sizeof(driver)-1) continue;
        driver[len]=0;
        const char *name = strrchr(driver,'/');
        if (name && !strcmp(name,"/pvrsrvkm")) return 1;
    }
    return 0;
}
#endif

static int choose(const VkPhysicalDeviceProperties *p)
{
#ifdef HOST_REFERENCE
    return p->deviceType==VK_PHYSICAL_DEVICE_TYPE_CPU && strstr(p->deviceName,"llvmpipe");
#else
    return p->vendorID==0x1010 && p->deviceID==0x24208504 &&
           p->driverVersion==5776728 && p->deviceType==VK_PHYSICAL_DEVICE_TYPE_INTEGRATED_GPU &&
           !strcmp(p->deviceName,"PowerVR Rogue GM9446");
#endif
}
static void binding(char kind,uint32_t allowed, uint32_t tried, uint32_t choice)
{
#if defined(BR_HAL) || defined(BR_STOCK)
    printf("BR_MEM %c %08x %08x %02u\n", kind, allowed, tried, choice);
    fflush(stdout);
#else
    (void)kind; (void)allowed; (void)tried; (void)choice;
#endif
}

/* Only retry compatible types advertised for this exact resource. Destroy a
 * failed object and its allocation before creating a fresh one. Never retry
 * an unrelated error or a device loss. Use 1-based choices, zero on failure. */
static VkResult bind_resource(VkDevice d,const VkPhysicalDeviceMemoryProperties *m,
    const VkImageCreateInfo *ic,const VkBufferCreateInfo *bc,VkImage *image,VkBuffer *buffer,
    VkDeviceMemory *mem)
{
    const char kind=ic?'I':'B';
    const VkMemoryPropertyFlags flags=ic?VK_MEMORY_PROPERTY_DEVICE_LOCAL_BIT:VK_MEMORY_PROPERTY_HOST_VISIBLE_BIT;
    uint32_t tried=0, allowed=0;
    VkResult last=VK_ERROR_FEATURE_NOT_PRESENT;
    NEED((ic!=NULL)!=(bc!=NULL) && m->memoryTypeCount<=32,"memory_type");
    for (;;) {
        VkMemoryRequirements req;
        PHASE(ic?2u:5u);
        if (ic) {
            VK(vkCreateImage(d,ic,NULL,image));
            vkGetImageMemoryRequirements(d,*image,&req);
        } else {
            VK(vkCreateBuffer(d,bc,NULL,buffer));
            vkGetBufferMemoryRequirements(d,*buffer,&req);
        }
        allowed=req.memoryTypeBits;
        uint32_t i;
        for (i=0;i<m->memoryTypeCount;i++) {
            VkMemoryPropertyFlags type=m->memoryTypes[i].propertyFlags;
            if ((allowed & ~tried & (1u<<i)) && (type&flags)==flags &&
                !(type&(VK_MEMORY_PROPERTY_LAZILY_ALLOCATED_BIT|VK_MEMORY_PROPERTY_PROTECTED_BIT)))
                break;
        }
        if (i<m->memoryTypeCount) {
            tried|=(1u<<i);
            VkMemoryAllocateInfo ai={.sType=VK_STRUCTURE_TYPE_MEMORY_ALLOCATE_INFO,
                .allocationSize=req.size,.memoryTypeIndex=i};
            PHASE(ic?3u:6u);
            VkResult alloc=vkAllocateMemory(d,&ai,NULL,mem);
            if (alloc!=VK_SUCCESS) {
                binding(kind,allowed,tried,0);
                die("vkAllocateMemory",(int)alloc);
            }
            PHASE(ic?4u:7u);
            last=ic?vkBindImageMemory(d,*image,*mem,0):vkBindBufferMemory(d,*buffer,*mem,0);
            if (last==VK_SUCCESS) {
                binding(kind,allowed,tried,i+1);
                return last;
            }
        }
        if (ic) {vkDestroyImage(d,*image,NULL);*image=VK_NULL_HANDLE;}
        else {vkDestroyBuffer(d,*buffer,NULL);*buffer=VK_NULL_HANDLE;}
        if (i==m->memoryTypeCount) break;
        vkFreeMemory(d,*mem,NULL);
        *mem=VK_NULL_HANDLE;
        if (last!=VK_ERROR_OUT_OF_DEVICE_MEMORY) break;
    }
    binding(kind,allowed,tried,0);
    return last;
}
static VkShaderModule shader(VkDevice d, const uint32_t *code, size_t size)
{
    VkShaderModule s;
    VkShaderModuleCreateInfo info={.sType=VK_STRUCTURE_TYPE_SHADER_MODULE_CREATE_INFO,
        .codeSize=size,.pCode=code};
    VK(vkCreateShaderModule(d,&info,NULL,&s));
    return s;
}
static size_t failures(const uint8_t *data, uint32_t flip)
{
    size_t bad=0;
    for (unsigned y=0; y<H; ++y)
        for (unsigned x=0; x<W; ++x) {
            unsigned quadrant=(x>=W/2)+2u*(y>=H/2);
            bad += memcmp(data+4*(x+y*W),expect[quadrant^flip],4)!=0;
        }
    return bad;
}

int main(void)
{
#ifndef HOST_REFERENCE
    NEED(target_drm(),"kernel-or-render-node");
#endif
#ifdef BR_HAL
    start_events();
    hal_open();
#endif
    VkApplicationInfo app={.sType=VK_STRUCTURE_TYPE_APPLICATION_INFO,.pApplicationName="BloodRose",
        .apiVersion=VK_API_VERSION_1_0};
    VkInstanceCreateInfo ic={.sType=VK_STRUCTURE_TYPE_INSTANCE_CREATE_INFO,.pApplicationInfo=&app};
    VkInstance inst;
    VK(vkCreateInstance(&ic,NULL,&inst));
#ifdef BR_HAL
    instance_api(inst);
#endif
    VkPhysicalDevice devices[16], gpu=VK_NULL_HANDLE;
    VkPhysicalDeviceProperties props={0};
    uint32_t total=16;
    VK(vkEnumeratePhysicalDevices(inst,&total,devices));
    for (unsigned i=0;i<total;i++) {
        VkPhysicalDeviceProperties p;
        vkGetPhysicalDeviceProperties(devices[i],&p);
        if (choose(&p)) { gpu=devices[i]; props=p; break; }
    }
    NEED(gpu!=VK_NULL_HANDLE,"expected-renderer-not-present");
    BR_STEP(5);
    VkQueueFamilyProperties qp[32];
    uint32_t n=32,family=UINT32_MAX;
    vkGetPhysicalDeviceQueueFamilyProperties(gpu,&n,qp);
    for (uint32_t i=0;i<n;i++)
        if (qp[i].queueCount && (qp[i].queueFlags & VK_QUEUE_GRAPHICS_BIT)) {family=i;break;}
    NEED(family!=UINT32_MAX,"graphics-queue");
    const VkFormat format=VK_FORMAT_R8G8B8A8_UNORM;
    VkImageFormatProperties supported;
    const VkImageUsageFlags usage=VK_IMAGE_USAGE_COLOR_ATTACHMENT_BIT|VK_IMAGE_USAGE_TRANSFER_SRC_BIT;
    VK(vkGetPhysicalDeviceImageFormatProperties(gpu,format,VK_IMAGE_TYPE_2D,VK_IMAGE_TILING_OPTIMAL,
                                              usage,0,&supported));
    NEED(supported.maxExtent.width>=W && supported.maxExtent.height>=H,"extent");
    float priority=1;
    VkDeviceQueueCreateInfo qci={.sType=VK_STRUCTURE_TYPE_DEVICE_QUEUE_CREATE_INFO,
        .queueFamilyIndex=family,.queueCount=1,.pQueuePriorities=&priority};
    VkDeviceCreateInfo dc={.sType=VK_STRUCTURE_TYPE_DEVICE_CREATE_INFO,
        .queueCreateInfoCount=1,.pQueueCreateInfos=&qci};
    VkDevice d;
    VK(vkCreateDevice(gpu,&dc,NULL,&d));
#ifdef BR_HAL
    device_api(d);
#endif
    VkQueue q;
    vkGetDeviceQueue(d,family,0,&q);
    VkPhysicalDeviceMemoryProperties mem;
    vkGetPhysicalDeviceMemoryProperties(gpu,&mem);

    VkImageCreateInfo imc={.sType=VK_STRUCTURE_TYPE_IMAGE_CREATE_INFO,.imageType=VK_IMAGE_TYPE_2D,
        .format=format,.extent={W,H,1},.mipLevels=1,.arrayLayers=1,.samples=VK_SAMPLE_COUNT_1_BIT,
        .tiling=VK_IMAGE_TILING_OPTIMAL,.usage=usage,.sharingMode=VK_SHARING_MODE_EXCLUSIVE,
        .initialLayout=VK_IMAGE_LAYOUT_UNDEFINED};
    VkImage image=VK_NULL_HANDLE;
    VkDeviceMemory pixel=VK_NULL_HANDLE;
    VkResult image_status=bind_resource(d,&mem,&imc,NULL,&image,NULL,&pixel);
    if (image_status!=VK_SUCCESS && image_status!=VK_ERROR_OUT_OF_DEVICE_MEMORY)
        die("vkBindImageMemory",image_status);
    VkBufferCreateInfo bc={.sType=VK_STRUCTURE_TYPE_BUFFER_CREATE_INFO,.size=BYTES,
        .usage=VK_BUFFER_USAGE_TRANSFER_DST_BIT,.sharingMode=VK_SHARING_MODE_EXCLUSIVE};
    VkBuffer readback=VK_NULL_HANDLE;
    VkDeviceMemory host=VK_NULL_HANDLE;
    VkResult buffer_status=bind_resource(d,&mem,NULL,&bc,NULL,&readback,&host);
    if (image_status!=VK_SUCCESS) die("vkBindImageMemory",image_status);
    if (buffer_status!=VK_SUCCESS) die("vkBindBufferMemory",buffer_status);
    PHASE(8);
    VkImageViewCreateInfo iv={.sType=VK_STRUCTURE_TYPE_IMAGE_VIEW_CREATE_INFO,.image=image,
        .viewType=VK_IMAGE_VIEW_TYPE_2D,.format=format,.subresourceRange={VK_IMAGE_ASPECT_COLOR_BIT,0,1,0,1}};
    VkImageView view;
    VK(vkCreateImageView(d,&iv,NULL,&view));
    void *data=NULL;
    VK(vkMapMemory(d,host,0,VK_WHOLE_SIZE,0,&data));

    VkAttachmentDescription attachment={.format=format,.samples=VK_SAMPLE_COUNT_1_BIT,
        .loadOp=VK_ATTACHMENT_LOAD_OP_CLEAR,.storeOp=VK_ATTACHMENT_STORE_OP_STORE,
        .stencilLoadOp=VK_ATTACHMENT_LOAD_OP_DONT_CARE,.stencilStoreOp=VK_ATTACHMENT_STORE_OP_DONT_CARE,
        .initialLayout=VK_IMAGE_LAYOUT_UNDEFINED,.finalLayout=VK_IMAGE_LAYOUT_COLOR_ATTACHMENT_OPTIMAL};
    VkAttachmentReference ref={0,VK_IMAGE_LAYOUT_COLOR_ATTACHMENT_OPTIMAL};
    VkSubpassDescription sub={.pipelineBindPoint=VK_PIPELINE_BIND_POINT_GRAPHICS,
        .colorAttachmentCount=1,.pColorAttachments=&ref};
    VkRenderPassCreateInfo rpc={.sType=VK_STRUCTURE_TYPE_RENDER_PASS_CREATE_INFO,
        .attachmentCount=1,.pAttachments=&attachment,.subpassCount=1,.pSubpasses=&sub};
    VkRenderPass rp;
    VK(vkCreateRenderPass(d,&rpc,NULL,&rp));
    VkFramebufferCreateInfo fc={.sType=VK_STRUCTURE_TYPE_FRAMEBUFFER_CREATE_INFO,.renderPass=rp,
        .attachmentCount=1,.pAttachments=&view,.width=W,.height=H,.layers=1};
    VkFramebuffer fb;
    VK(vkCreateFramebuffer(d,&fc,NULL,&fb));

    VkShaderModule vert=shader(d,br_vert,sizeof(br_vert)), frag=shader(d,br_frag,sizeof(br_frag));
    VkPipelineShaderStageCreateInfo stages[]={
        {.sType=VK_STRUCTURE_TYPE_PIPELINE_SHADER_STAGE_CREATE_INFO,.stage=VK_SHADER_STAGE_VERTEX_BIT,
         .module=vert,.pName="main"},
        {.sType=VK_STRUCTURE_TYPE_PIPELINE_SHADER_STAGE_CREATE_INFO,.stage=VK_SHADER_STAGE_FRAGMENT_BIT,
         .module=frag,.pName="main"}};
    VkPushConstantRange pc={VK_SHADER_STAGE_FRAGMENT_BIT,0,sizeof(uint32_t)};
    VkPipelineLayoutCreateInfo lc={.sType=VK_STRUCTURE_TYPE_PIPELINE_LAYOUT_CREATE_INFO,
        .pushConstantRangeCount=1,.pPushConstantRanges=&pc};
    VkPipelineLayout layout;
    VK(vkCreatePipelineLayout(d,&lc,NULL,&layout));
    VkPipelineVertexInputStateCreateInfo vi={.sType=VK_STRUCTURE_TYPE_PIPELINE_VERTEX_INPUT_STATE_CREATE_INFO};
    VkPipelineInputAssemblyStateCreateInfo ia={.sType=VK_STRUCTURE_TYPE_PIPELINE_INPUT_ASSEMBLY_STATE_CREATE_INFO,
        .topology=VK_PRIMITIVE_TOPOLOGY_TRIANGLE_LIST};
    VkViewport viewport={0,0,W,H,0,1};
    VkRect2D rect={{0,0},{W,H}};
    VkPipelineViewportStateCreateInfo vp={.sType=VK_STRUCTURE_TYPE_PIPELINE_VIEWPORT_STATE_CREATE_INFO,
        .viewportCount=1,.pViewports=&viewport,.scissorCount=1,.pScissors=&rect};
    VkPipelineRasterizationStateCreateInfo rs={.sType=VK_STRUCTURE_TYPE_PIPELINE_RASTERIZATION_STATE_CREATE_INFO,
        .polygonMode=VK_POLYGON_MODE_FILL,.cullMode=VK_CULL_MODE_NONE,
        .frontFace=VK_FRONT_FACE_COUNTER_CLOCKWISE,.lineWidth=1.0f};
    VkPipelineMultisampleStateCreateInfo ms={.sType=VK_STRUCTURE_TYPE_PIPELINE_MULTISAMPLE_STATE_CREATE_INFO,
        .rasterizationSamples=VK_SAMPLE_COUNT_1_BIT};
    VkPipelineColorBlendAttachmentState ba={.colorWriteMask=15};
    VkPipelineColorBlendStateCreateInfo b={.sType=VK_STRUCTURE_TYPE_PIPELINE_COLOR_BLEND_STATE_CREATE_INFO,
        .attachmentCount=1,.pAttachments=&ba};
    VkGraphicsPipelineCreateInfo pinfo={.sType=VK_STRUCTURE_TYPE_GRAPHICS_PIPELINE_CREATE_INFO,
        .stageCount=2,.pStages=stages,.pVertexInputState=&vi,.pInputAssemblyState=&ia,
        .pViewportState=&vp,.pRasterizationState=&rs,.pMultisampleState=&ms,
        .pColorBlendState=&b,.layout=layout,.renderPass=rp,.subpass=0};
    VkPipeline pipeline;
    VK(vkCreateGraphicsPipelines(d,VK_NULL_HANDLE,1,&pinfo,NULL,&pipeline));
    BR_STEP(7);
    VkCommandPoolCreateInfo cp={.sType=VK_STRUCTURE_TYPE_COMMAND_POOL_CREATE_INFO,
        .flags=VK_COMMAND_POOL_CREATE_RESET_COMMAND_BUFFER_BIT,.queueFamilyIndex=family};
    VkCommandPool pool;
    VK(vkCreateCommandPool(d,&cp,NULL,&pool));
    VkCommandBufferAllocateInfo alloc={.sType=VK_STRUCTURE_TYPE_COMMAND_BUFFER_ALLOCATE_INFO,
        .commandPool=pool,.level=VK_COMMAND_BUFFER_LEVEL_PRIMARY,.commandBufferCount=1};
    VkCommandBuffer cmd;
    VK(vkAllocateCommandBuffers(d,&alloc,&cmd));
    VkFenceCreateInfo fci={.sType=VK_STRUCTURE_TYPE_FENCE_CREATE_INFO};
    VkFence fence;
    VK(vkCreateFence(d,&fci,NULL,&fence));
    const VkImageMemoryBarrier im={.sType=VK_STRUCTURE_TYPE_IMAGE_MEMORY_BARRIER,
        .srcAccessMask=VK_ACCESS_COLOR_ATTACHMENT_WRITE_BIT,.dstAccessMask=VK_ACCESS_TRANSFER_READ_BIT,
        .oldLayout=VK_IMAGE_LAYOUT_COLOR_ATTACHMENT_OPTIMAL,.newLayout=VK_IMAGE_LAYOUT_TRANSFER_SRC_OPTIMAL,
        .srcQueueFamilyIndex=VK_QUEUE_FAMILY_IGNORED,.dstQueueFamilyIndex=VK_QUEUE_FAMILY_IGNORED,
        .image=image,.subresourceRange={VK_IMAGE_ASPECT_COLOR_BIT,0,1,0,1}};
    const VkBufferMemoryBarrier buf={.sType=VK_STRUCTURE_TYPE_BUFFER_MEMORY_BARRIER,
        .srcAccessMask=VK_ACCESS_TRANSFER_WRITE_BIT,.dstAccessMask=VK_ACCESS_HOST_READ_BIT,
        .srcQueueFamilyIndex=VK_QUEUE_FAMILY_IGNORED,.dstQueueFamilyIndex=VK_QUEUE_FAMILY_IGNORED,
        .buffer=readback,.offset=0,.size=VK_WHOLE_SIZE};
    const VkBufferImageCopy copy={.imageSubresource={VK_IMAGE_ASPECT_COLOR_BIT,0,0,1},
        .imageExtent={W,H,1}};
    VkClearValue clear={.color={.float32={0,1,0,0}}};
    VkRenderPassBeginInfo begin={.sType=VK_STRUCTURE_TYPE_RENDER_PASS_BEGIN_INFO,
        .renderPass=rp,.framebuffer=fb,.renderArea=rect,.clearValueCount=1,.pClearValues=&clear};
    VkCommandBufferBeginInfo rec={.sType=VK_STRUCTURE_TYPE_COMMAND_BUFFER_BEGIN_INFO,
        .flags=VK_COMMAND_BUFFER_USAGE_ONE_TIME_SUBMIT_BIT};
    VkSubmitInfo submit={.sType=VK_STRUCTURE_TYPE_SUBMIT_INFO,.commandBufferCount=1,.pCommandBuffers=&cmd};
    VkMappedMemoryRange range={.sType=VK_STRUCTURE_TYPE_MAPPED_MEMORY_RANGE,
        .memory=host,.offset=0,.size=VK_WHOLE_SIZE};
    for (uint32_t pass=0; pass<PASSES; ++pass) {
        uint32_t flip=pass?3u:0u;
        if (pass) {
            VK(vkResetFences(d,1,&fence));
            VK(vkResetCommandBuffer(cmd,0));
        }
        VK(vkBeginCommandBuffer(cmd,&rec));
        vkCmdBeginRenderPass(cmd,&begin,VK_SUBPASS_CONTENTS_INLINE);
        vkCmdBindPipeline(cmd,VK_PIPELINE_BIND_POINT_GRAPHICS,pipeline);
        vkCmdPushConstants(cmd,layout,VK_SHADER_STAGE_FRAGMENT_BIT,0,sizeof(flip),&flip);
        vkCmdDraw(cmd,3,1,0,0);
        vkCmdEndRenderPass(cmd);
        vkCmdPipelineBarrier(cmd,VK_PIPELINE_STAGE_COLOR_ATTACHMENT_OUTPUT_BIT,
            VK_PIPELINE_STAGE_TRANSFER_BIT,0,0,NULL,0,NULL,1,&im);
        vkCmdCopyImageToBuffer(cmd,image,VK_IMAGE_LAYOUT_TRANSFER_SRC_OPTIMAL,readback,1,&copy);
        vkCmdPipelineBarrier(cmd,VK_PIPELINE_STAGE_TRANSFER_BIT,VK_PIPELINE_STAGE_HOST_BIT,0,
            0,NULL,1,&buf,0,NULL);
        VK(vkEndCommandBuffer(cmd));
        VK(vkQueueSubmit(q,1,&submit,fence));
        VK(vkWaitForFences(d,1,&fence,VK_TRUE,3000000000ULL));
        VK(vkInvalidateMappedMemoryRanges(d,1,&range));
        size_t bad=failures(data,flip);
        if (bad) die("wrong-rgba",(int)bad);
        NEED(failures(data,3u-flip)==N,"stale-frame-not-detected");
        BR_STEP(8+pass);
    }
    vkDestroyFence(d,fence,NULL);
    vkDestroyCommandPool(d,pool,NULL);
    vkDestroyPipeline(d,pipeline,NULL);
    vkDestroyPipelineLayout(d,layout,NULL);
    vkDestroyShaderModule(d,frag,NULL);
    vkDestroyShaderModule(d,vert,NULL);
    vkDestroyFramebuffer(d,fb,NULL);
    vkDestroyRenderPass(d,rp,NULL);
    vkUnmapMemory(d,host);
    vkDestroyBuffer(d,readback,NULL);
    vkFreeMemory(d,host,NULL);
    vkDestroyImageView(d,view,NULL);
    vkDestroyImage(d,image,NULL);
    vkFreeMemory(d,pixel,NULL);
    vkDestroyDevice(d,NULL);
    vkDestroyInstance(inst,NULL);
#ifdef BR_HAL
    hal_end();
#endif
#ifdef HOST_REFERENCE
    const char *result="host-reference verified=0";
#elif defined(BR_STOCK)
    const char *result="stock-gm9446 verified=0";
#else
    const char *result="offscreen-gm9446 verified=1";
#endif
    printf("BR_VK status=%s vendor=0x%x device=0x%x driver=%u frames=%u pixels=%u bad=0\n",
           result,props.vendorID,props.deviceID,props.driverVersion,(unsigned)PASSES,(unsigned)(N*PASSES));
    return 0;
}
