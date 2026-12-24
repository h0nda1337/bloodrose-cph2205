"""Adapt the private PowerVR bookkeeping tables to the Linux 6.6 C dialect.

Inputs are from the reviewed OPPO and aligned v1.13 memory sources. All three arrays are
internal to the kernel. No firmware structure or userspace ABI is changed.
"""
from hashlib import sha256

ORIGINAL = {
    'common/pvr_notifier.c':'3d1bc1d1d5010ecb3637f56165c13acb9c75358c11748559fa580c03c91fa02d',
    'common/mmu_common.c':'aa9b6b540742c9bcbd8c4a8acf6ff942d86c6ac20e719cea2e6d39b48af862e5',
    'common/pmr.c':'248482094c7c592dce12ee64a9c4e20929a184931f0392f1084c926f530eef13',
    'include/pmr.h':'4040d4d4d80d2781678105e79836215d312ae6df5c12b1ea0a93e524592167d8',
}

def once(txt, old, new):
    if txt.count(old) != 1:
        raise ValueError('Expected one match for '+repr(old))
    return txt.replace(old,new)

def adjust(name, src):
    if name.endswith('.c'):
        src = once(src, '#include "allocmem.h"', '#include <linux/overflow.h>\n#include "allocmem.h"')
    if name=='common/pvr_notifier.c':
        src = once(src, 'asEntry[1];', 'asEntry[];')
        src = once(src, 'DEBUG_REQUEST_TABLE *psDebugTable;\n\tIMG_UINT32 i;\n\tPVRSRV_ERROR eError;',
                   'DEBUG_REQUEST_TABLE *psDebugTable;\n\tsize_t tableBytes;\n\tIMG_UINT32 i;\n\tPVRSRV_ERROR eError;')
        start=src.index('psDebugTable = OSAllocMem(sizeof(DEBUG_REQUEST_TABLE)')
        end=src.index('PVR_RETURN_IF_NOMEM(psDebugTable);',start)
        return src[:start]+'''if (!paui32Table || !ui32Length)
		return PVRSRV_ERROR_INVALID_PARAMS;
	tableBytes = struct_size(psDebugTable, asEntry, ui32Length);
	if (tableBytes > U32_MAX)
		return PVRSRV_ERROR_INVALID_PARAMS;
	psDebugTable = OSAllocMem((IMG_UINT32)tableBytes);
	'''+src[end:]
    if name=='include/pmr.h':
        return once(src,'aui32Translation[1];','aui32Translation[];')
    if name=='common/pmr.c':
        src=once(src,'IMG_UINT32 i, ui32Temp = 0;', 'IMG_UINT32 i, ui32Temp = 0;\n\tsize_t pmrBytes;')
        return once(src,
            'pvPMRLinAddr = OSAllocMem(sizeof(*psPMR) + sizeof(*psMappingTable) + sizeof(IMG_UINT32) * ui32NumVirtChunks);',
            '''pmrBytes = size_add(sizeof(*psPMR),
			struct_size(psMappingTable, aui32Translation, ui32NumVirtChunks));
	if (!ui32NumVirtChunks || pmrBytes > U32_MAX)
		return PVRSRV_ERROR_PMR_BAD_MAPPINGTABLE_SIZE;
	pvPMRLinAddr = OSAllocMem((IMG_UINT32)pmrBytes);''')
    if name!='common/mmu_common.c':
        raise ValueError(name)
    src=once(src,'*apsNextLevel[1];','*apsNextLevel[];')
    src=once(src,'IMG_UINT32 ui32AllocSize;', 'size_t levelBytes;')
    start=src.index('ui32AllocSize = sizeof(MMU_Levelx_INFO);')
    end=src.index('if (psNextLevel == NULL)',start)
    src=src[:start]+'''/* A leaf has no child pointers. */
				levelBytes = struct_size(psNextLevel, apsNextLevel,
					aeMMULevel[uiThisLevel + 1] == MMU_LEVEL_1 ? 0 : uiNextEntries);
				if (!uiNextEntries || levelBytes > U32_MAX)
				{
					eError = PVRSRV_ERROR_INVALID_PARAMS;
					uiAllocState = 0;
					goto e0;
				}
				psNextLevel = OSAllocZMem((IMG_UINT32)levelBytes);
				'''+src[end:]
    src=once(src,'IMG_UINT32 ui32Size;', 'size_t contextBytes;')
    start=src.index('ui32Size = sizeof(MMU_CONTEXT) +')
    end=src.index('PVR_LOG_GOTO_IF_NOMEM(psMMUContext, eError, e0);',start)
    return src[:start]+'''contextBytes = struct_size(psMMUContext, sBaseLevelInfo.apsNextLevel, ui32BaseObjects);
	if (!ui32BaseObjects || contextBytes > U32_MAX)
	{
		PVR_LOG_GOTO_WITH_ERROR("MMU base entries", eError, PVRSRV_ERROR_INVALID_PARAMS, e0);
	}
	psMMUContext = OSAllocZMem((IMG_UINT32)contextBytes);
	'''+src[end:]

def apply(src):
    server=src/'services/server'
    pending={}
    for name, expected in ORIGINAL.items():
        p=server/name
        data=p.read_bytes()
        if sha256(data).hexdigest()!=expected:
            raise ValueError('Unexpected original '+name)
        pending[p]=adjust(name,data.decode())
    for p, txt in pending.items():
        p.write_text(txt)
