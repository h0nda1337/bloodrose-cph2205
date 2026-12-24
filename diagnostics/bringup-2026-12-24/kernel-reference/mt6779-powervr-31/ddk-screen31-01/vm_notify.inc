/* Appended to pvr_notifier.c in the temporary ARM virt build only. */
#include <linux/of.h>
#include <linux/printk.h>

static void br_notify_hit(PVRSRV_DBGREQ_HANDLE data, IMG_UINT32 level,
                          DUMPDEBUG_PRINTF_FUNC *printer, void *file)
{
    IMG_UINT32 *hits = data;
    (*hits)++;
}

static int br_notify_cycle(PVRSRV_DEVICE_NODE *node, const IMG_UINT32 *ids, IMG_UINT32 n)
{
    IMG_UINT32 i, count = 0, hits[9] = {};
    IMG_HANDLE tokens[9] = {};
    DEBUG_REQUEST_TABLE *table;
    int rc = 0;
    static_assert(offsetof(DEBUG_REQUEST_TABLE, asEntry) == sizeof(DEBUG_REQUEST_TABLE));
    if (!n || n > ARRAY_SIZE(tokens) || node->hDebugTable)
        return 1;
    if (PVRSRVRegisterDbgTable(node, ids, n) != PVRSRV_OK)
        return 2;
    table = (DEBUG_REQUEST_TABLE *)node->hDebugTable;
    if (!table)
        return 3;
    if (table->ui32RequestCount != n || !table->hLock ||
        PVRSRVRegisterDbgTable(node, ids, n) != PVRSRV_ERROR_DBGTABLE_ALREADY_REGISTERED ||
        table != (DEBUG_REQUEST_TABLE *)node->hDebugTable) {
        rc = 4;
        goto out;
    }
    for (i = 0; i < n; i++) {
        if (table->asEntry[i].ui32RequesterID != ids[i] ||
            !dllist_is_empty(&table->asEntry[i].sListHead)) {
            rc = 5;
            goto out;
        }
        if (PVRSRVRegisterDbgRequestNotify(&tokens[i], node, br_notify_hit, ids[i], &hits[i])
            != PVRSRV_OK) {
            rc = 6;
            goto out;
        }
        count++;
    }
    for (i = 0; i < n; i++) {
        DEBUG_REQUEST_NOTIFY *notify = tokens[i];
        PDLLIST_NODE head = &table->asEntry[i].sListHead;
        if (!notify || dllist_get_next_node(head) != &notify->sListNode ||
            notify->ui32RequesterID != ids[i] || notify->psDevNode != node ||
            notify->hDbgRequestHandle != &hits[i] || notify->pfnDbgRequestNotify != br_notify_hit) {
            rc = 7;
            goto out;
        }
        notify->pfnDbgRequestNotify(notify->hDbgRequestHandle, 0, NULL, NULL);
        if (hits[i] != 1) {
            rc = 8;
            goto out;
        }
    }
out:
    while (count)
        if (PVRSRVUnregisterDbgRequestNotify(tokens[--count]) != PVRSRV_OK)
            rc = 9;
    for (i = 0; i < n; i++)
        if (!dllist_is_empty(&table->asEntry[i].sListHead))
            rc = 10;
    PVRSRVUnregisterDbgTable(node);
    return node->hDebugTable ? 11 : rc;
}

int br_notify_vm(const IMG_UINT32 *ids, IMG_UINT32 n);
int br_notify_vm(const IMG_UINT32 *ids, IMG_UINT32 n)
{
    PVRSRV_DEVICE_NODE *node;
    IMG_UINT32 cycle;
    int rc = 0;
    if (!of_machine_is_compatible("linux,dummy-virt") || !ids || n != 9)
        return 12;
    node = OSAllocZMemNoStats(sizeof(*node));
    if (!node)
        return 13;
    if (PVRSRVRegisterDbgTable(node, NULL, n) != PVRSRV_ERROR_INVALID_PARAMS ||
        PVRSRVRegisterDbgTable(node, ids, 0) != PVRSRV_ERROR_INVALID_PARAMS ||
        PVRSRVRegisterDbgTable(node, ids, U32_MAX) != PVRSRV_ERROR_INVALID_PARAMS ||
        node->hDebugTable)
        rc = 14;
    for (cycle = 0; !rc && cycle < 64; cycle++) {
        rc = br_notify_cycle(node, ids, 1);
        if (!rc) rc = br_notify_cycle(node, ids, 2);
        if (!rc) rc = br_notify_cycle(node, ids, n);
    }
    OSFreeMemNoStats(node);
    return rc;
}
