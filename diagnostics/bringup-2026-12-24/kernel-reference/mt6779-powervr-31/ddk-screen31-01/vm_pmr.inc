/* ARM virt only. Exercise the PMR header + sparse translation allocation. */
int br_pmr_vm(void);
int br_pmr_vm(void)
{
    const IMG_UINT32 sizes[] = {1, 2, 9, 512, 1024};
    unsigned int t, i;
    static_assert(sizeof(PMR_MAPPING_TABLE) == offsetof(PMR_MAPPING_TABLE, aui32Translation));
    static_assert(sizeof(PMR) % __alignof__(PMR_MAPPING_TABLE) == 0);
    for (t = 0; t < ARRAY_SIZE(sizes); ++t) {
        IMG_UINT32 n = sizes[t];
        PMR_MAPPING_TABLE *table;
        PMR *pmr;
        int rc = 0;
        size_t len = size_add(sizeof(*pmr), struct_size(table, aui32Translation, n));
        if (len != sizeof(*pmr) + sizeof(*table) + n * sizeof(IMG_UINT32))
            return 31;
        pmr = OSAllocMemNoStats(len);
        if (!pmr) return 32;
        table = (PMR_MAPPING_TABLE *)(pmr + 1);
        table->ui32NumVirtChunks = n;
        for (i = 0; i < n; ++i)
            table->aui32Translation[i] = n - 1 - i;
        for (i = 0; i < n; ++i)
            if (table->aui32Translation[i] != n - 1 - i)
                rc = 33;
        if (table->ui32NumVirtChunks != n) rc = 34;
        OSFreeMemNoStats(pmr);
        if (rc) return rc;
    }
    return 0;
}
