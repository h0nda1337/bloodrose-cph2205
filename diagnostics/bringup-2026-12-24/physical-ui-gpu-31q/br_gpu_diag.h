/* Emit a bounded phase and category locally. Never copy linker strings
 * or device identifiers into the Android observation. */
#ifndef BR_GPU_DIAG_H
#define BR_GPU_DIAG_H
#include <dlfcn.h>
#include <stdint.h>
#include <string.h>
enum br_step {
    BS_NONE=0, BS_DISPLAY=1, BS_DRI=2, BS_DRI_SYMBOL=3,
    BS_CLIENT=4, BS_VK_DSO=5, BS_HMI=6, BS_NODE=7, BS_OPEN=8,
    BS_API=9, BS_HAL=10, BS_EXTENSIONS=11, BS_INSTANCE=12,
    BS_INSTANCE_OK=13, BS_DEVICE_QUERY=14, BS_COUNT=15, BS_LIST=16,
    BS_CHOSEN=17, BS_VERIFY=18, BS_LOGICAL=19, BS_LOGICAL_OK=20,
    BS_EGL_VERSION=21, BS_RENDER_NODE=22, BS_SYNC_NODE=23
};
static inline unsigned br_link_detail(const char *why) {
    if (!why) return 0;
    if (strstr(why,"Permission denied")) return 1;
    if (strstr(why,"not accessible")) return 2;
    if (strstr(why,"cannot locate symbol") || strstr(why,"undefined symbol")) return 3;
    if (strstr(why,"bad ELF") || strstr(why,"wrong ELF")) return 4;
    const char *const known[]={"libEGL.so","libnativewindow.so","libhardware.so","liblog.so",
        "libsync.so","libbase.so","libutils.so","libhidlbase.so","libion.so","libutilscallstack.so",
        "libgralloctypes.so","libgralloc_extra.so","libged.so","libPVRMtkutils.so","libusc.so",
        "libgpud.so","libgpu_aux.so","libufwriter.so","libsrv_um.so","libglapi.so","libvndksupport.so",
        "libdpframework.so","libgralloc_metadata.so","libbinder_ndk.so","libhidlmemory.so",
        "libdmabufheap.so","libc++.so","libcutils.so","libion_mtk.so","libion_ulit.so"};
    for (unsigned i=0;i<sizeof(known)/sizeof(known[0]);i++)
        if (strstr(why,known[i])) return 16+i;
    if (strstr(why,"not found")) return 5;
    if (strstr(why,"No such file")) return 6;
    return 63;
}
static inline unsigned br_info(unsigned phase,unsigned detail) {
    return (phase&31u) | ((detail>63?63:detail)<<5);
}
static inline int br_egl_fallback(unsigned pair,unsigned error) {
    return (int)(4u | ((pair&2047u)<<5) | ((error&15u)<<16));
}
#endif
