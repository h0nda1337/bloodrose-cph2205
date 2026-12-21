/* SPDX-License-Identifier: BSD-2-Clause */
/* Include after ram_volumes.h and enter only from the isolated child. */
#ifndef BLOODROSE_HANDOFF_LAYOUT_H
#define BLOODROSE_HANDOFF_LAYOUT_H

struct handoff_binding {
    size_t index;
    const char *subpath;
    const char *destination;
    int file;
    int code;
};

static const struct handoff_binding handoff_bindings[] = {
    {0, "system", "system", 0, 1},
    {1, NULL, "system_ext", 0, 1},
#ifdef BR_RAM14_FULL_PRODUCT
    {2, NULL, "product", 0, 1},
#else
    {2, NULL, "product/media", 0, 0},
#endif
    {3, "usr", "vendor/usr", 0, 0},
    {3, "lib64", "vendor/lib64", 0, 1},
    {3, "bin", "vendor/bin", 0, 1},
    {3, "etc/init", "vendor/etc/init", 0, 0},
    {3, "etc/vintf", "vendor/etc/vintf", 0, 0},
#ifdef BR_RAM14_FRAMEWORK_PROBE
    {3, "overlay", "vendor/overlay", 0, 0},
#endif
#if defined(BR_RAM14_PRODUCT_SERVICES) && !defined(BR_RAM14_FULL_PRODUCT)
    {3, "product-overlay", "product/overlay", 0, 0},
#endif
    {4, "surfaceflinger", "system/bin/surfaceflinger", 1, 1},
    {4, "hw", "system/lib64/hw", 0, 1},
    {4, "client64.so", "system/lib64/libgui.so", 1, 1},
    {4, "client32.so", "system/lib/libgui.so", 1, 1},
};

static int handoff_bind(const char *root, const char *source_root, const struct handoff_binding *binding,
                        int allow_code)
{
    char source[VOLUME_PATH_MAX], destination[VOLUME_PATH_MAX];
    struct stat input, stored;
    struct statfs fs;
    struct statvfs options;
    unsigned long flags = MS_RDONLY | MS_NODEV;
    unsigned long expected = ST_RDONLY | ST_NODEV;
    const unsigned long checked = ST_RDONLY | ST_NOSUID | ST_NODEV | ST_NOEXEC;
    if (!allow_code || !binding->code) {
        flags |= MS_NOSUID | MS_NOEXEC;
        expected |= ST_NOSUID | ST_NOEXEC;
    }
    if (binding->subpath) {
        if (volume_join(source, source_root, binding->subpath))
            return -1;
    } else if (strlen(source_root) < sizeof(source)) {
        strcpy(source, source_root);
    } else {
        return volume_failure(ENAMETOOLONG);
    }
    if (volume_join(destination, root, binding->destination) || lstat(source, &input) || lstat(destination, &stored))
        return -1;
    if (binding->file ? !S_ISREG(input.st_mode) || !S_ISREG(stored.st_mode) :
                        !S_ISDIR(input.st_mode) || !S_ISDIR(stored.st_mode))
        return volume_failure(EINVAL);
    if (mount(source, destination, NULL, MS_BIND, NULL) ||
        mount(NULL, destination, NULL, flags | MS_BIND | MS_REMOUNT, NULL))
        return -1;
    if (lstat(destination, &stored) || stored.st_dev != input.st_dev || stored.st_ino != input.st_ino ||
        statfs(destination, &fs) || fs.f_type != EROFS_SUPER_MAGIC_V1 ||
        statvfs(destination, &options) || (options.f_flag & checked) != expected)
        return volume_failure(EIO);
    return 0;
}

static int handoff_prepare_layout(const struct volume_bundle *bundle, char root[VOLUME_PATH_MAX], int allow_code)
{
#ifdef BR_RAM14_FULL_PRODUCT
    const char *const product_role = "product";
#else
    const char *const product_role = "bootmedia";
#endif
    const char *const ordered[] = {"system", "system-ext", product_role, "graphics", "private-graphics"};
    const char *const paths[] = {"system", "system_ext", "product",
#ifndef BR_RAM14_FULL_PRODUCT
                                "product/media",
#endif
                                "vendor", "vendor/usr", "vendor/bin",
                                "vendor/lib64", "vendor/etc", "vendor/etc/init", "vendor/etc/vintf",
#ifdef BR_RAM14_FRAMEWORK_PROBE
                                "vendor/overlay",
#endif
#if defined(BR_RAM14_PRODUCT_SERVICES) && !defined(BR_RAM14_FULL_PRODUCT)
                                "product/overlay",
#endif
    };
    unsigned long flags = MS_NOSUID | MS_NODEV | MS_NOEXEC;
    if (getpid() != 1 || getppid() != 0 || bundle->verified != VOLUME_COUNT || bundle->mounted != VOLUME_COUNT ||
        VOLUME_COUNT != sizeof(ordered) / sizeof(ordered[0]))
        return volume_failure(EPERM);
    for (size_t i = 0; i < VOLUME_COUNT; ++i) {
        if (!bundle->entries[i].configured || !bundle->entries[i].mounted || strcmp(volume_pins[i].name, ordered[i]))
            return volume_failure(EINVAL);
    }
    if (volume_join(root, bundle->root, "handoff") || mkdir(root, 0700) ||
        mount("bloodrose-handoff-test-root", root, "tmpfs", flags, "size=4m,mode=0755,noswap"))
        return -1;
    for (size_t i = 0; i < sizeof(paths) / sizeof(paths[0]); ++i) {
        char path[VOLUME_PATH_MAX];
        if (volume_join(path, root, paths[i]) || mkdir(path, 0755))
            return -1;
    }
    for (size_t i = 0; i < sizeof(handoff_bindings) / sizeof(handoff_bindings[0]); ++i) {
        const struct handoff_binding *binding = &handoff_bindings[i];
        if (handoff_bind(root, bundle->entries[binding->index].mountpoint, binding, allow_code))
            return -1;
    }
    return 0;
}

#endif
