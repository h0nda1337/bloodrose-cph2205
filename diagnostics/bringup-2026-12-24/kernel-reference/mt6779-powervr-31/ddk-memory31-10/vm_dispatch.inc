/* SPDX-License-Identifier: GPL-2.0-only
 * ARM virt only. Inspect the driver's already registered methods. */
#include "br_cpu_map.h"
/* Exercise the map policy on flag values only, no pages or devices. */
static int br_flags_vm(void)
{
    unsigned int i;
    for (i = 0; i < 16; ++i) {
        vm_flags_t f = VM_MAYREAD | (i&1 ? VM_READ : 0) | (i&2 ? VM_WRITE : 0) |
                       (i&4 ? VM_MAYWRITE : 0) | (i&8 ? VM_SHARED : 0);
        bool legal = !(i&2) || (i&12)==12;
        vm_flags_t result = f & ~br_cpu_map_clear(f);
        if (br_cpu_map_allowed(f)!=legal || (result & ~f) ||
            ((result ^ f) & ~VM_MAYWRITE))
            return 1;
        if (!legal) continue;
        if (!!(result & VM_MAYWRITE) != !!(f & VM_WRITE))
            return 2;
    }
    pr_info("BR_VM_CPU_MAP cases=16 ok\n");
    return 0;
}
int br_dispatch_vm(void);
static int br_vm_group(unsigned int group, unsigned int start, unsigned int stop)
{
    unsigned int first, last, i;
    if (group >= ARRAY_SIZE(g_BridgeDispatchTableStartOffsets))
        return -1;
    first = g_BridgeDispatchTableStartOffsets[group][PVR_DISPATCH_OFFSET_FIRST_FUNC];
    last = g_BridgeDispatchTableStartOffsets[group][PVR_DISPATCH_OFFSET_LAST_FUNC];
    if (!first || first > last || last >= ARRAY_SIZE(g_BridgeDispatchTable) || stop > last - first)
        return -2;
    for (i = start; i <= stop; ++i) {
        const PVRSRV_BRIDGE_DISPATCH_TABLE_ENTRY *e = &g_BridgeDispatchTable[first+i];
        if (!e->pfFunction || e->pfFunction == DummyBW ||
            !e->ui32InBufferSize || !e->ui32OutBufferSize)
            return -3;
        if (group == PVRSRV_BRIDGE_MM && (i == 37 || i == 42) &&
            (e->ui32InBufferSize != (i == 37 ? 24 : 28) || e->ui32OutBufferSize != 12))
            return -4;
    }
    return 0;
}

int br_dispatch_vm(void)
{
    int mm = br_vm_group(PVRSRV_BRIDGE_MM, 37, 45);
    int render = br_vm_group(PVRSRV_BRIDGE_RGXTA3D, 0, 15);
    pr_info("BR_VM_DISPATCH memory=%d render=%d\n", mm, render);
    return mm || render || br_flags_vm();
}
