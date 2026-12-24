/* ARM virt only. Use the types of the compiled MMU, without touching registers. */
int br_mmu_vm(void);
int br_mmu_vm(void)
{
    const IMG_UINT32 sizes[] = {1, 2, 9, 512, 1024};
    unsigned int t, i;
    static_assert(sizeof(MMU_CONTEXT) == offsetof(MMU_CONTEXT, sBaseLevelInfo.apsNextLevel));
    static_assert(sizeof(MMU_Levelx_INFO) == offsetof(MMU_Levelx_INFO, apsNextLevel));
    for (t = 0; t < ARRAY_SIZE(sizes); ++t) {
        const IMG_UINT32 n = sizes[t];
        MMU_CONTEXT *root;
        MMU_Levelx_INFO *middle, *leaf;
        size_t a = struct_size(root, sBaseLevelInfo.apsNextLevel, n);
        size_t b = struct_size(middle, apsNextLevel, n);
        size_t c = struct_size(leaf, apsNextLevel, 0);
        int rc = 0;
        if (a != sizeof(*root) + n * sizeof(middle) ||
            b != sizeof(*middle) + n * sizeof(leaf) || c != sizeof(*leaf))
            return 21;
        root = OSAllocZMemNoStats(a);
        middle = OSAllocZMemNoStats(b);
        leaf = OSAllocZMemNoStats(c);
        if (!root || !middle || !leaf) {
            rc = 22;
            goto out;
        }
        for (i = 0; i < n; ++i) {
            root->sBaseLevelInfo.apsNextLevel[i] = middle;
            middle->apsNextLevel[i] = leaf;
        }
        for (i = 0; i < n; ++i)
            if (root->sBaseLevelInfo.apsNextLevel[i] != middle ||
                middle->apsNextLevel[i] != leaf)
                rc = 23;
out:
        if (leaf) OSFreeMemNoStats(leaf);
        if (middle) OSFreeMemNoStats(middle);
        if (root) OSFreeMemNoStats(root);
        if (rc) return rc;
    }
    return 0;
}
