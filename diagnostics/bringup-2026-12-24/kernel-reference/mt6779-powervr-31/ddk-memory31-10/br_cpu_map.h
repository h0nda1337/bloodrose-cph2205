/* SPDX-License-Identifier: GPL-2.0-only */
#ifndef BR_CPU_MAP_H
#define BR_CPU_MAP_H
#include <linux/mm.h>
/* A shared writable mapping must already have the kernel's write
 * capability. Never add access. Read-only requests lose MAYWRITE.
 * PMRMMapPMR still checks the memory object's own permissions. */
static inline bool br_cpu_map_allowed(vm_flags_t flags)
{
	return !(flags & VM_WRITE) ||
	       ((flags & (VM_MAYWRITE | VM_SHARED)) == (VM_MAYWRITE | VM_SHARED));
}
static inline vm_flags_t br_cpu_map_clear(vm_flags_t flags)
{
	return flags & VM_WRITE ? 0 : VM_MAYWRITE;
}
#endif
