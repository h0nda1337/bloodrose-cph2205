/* SPDX-License-Identifier: BSD-2-Clause */
/* Compiled into the inherited recovery collector. All I2C evidence is sysfs metadata. */

static int i2c0_same_of_node(const char *directory, const char *device, const struct stat *reference)
{
    char path[512];
    struct stat inode;
    int length = snprintf(path, sizeof(path), "%s/%s/of_node", directory, device);

    if (length < 0 || (size_t)length >= sizeof(path) || stat(path, &inode))
        return 0;
    return inode.st_dev == reference->st_dev && inode.st_ino == reference->st_ino;
}

static int i2c0_adapter_number(const char *name)
{
    if (strncmp(name, "i2c-", 4) || name[4] < '0' || name[4] > '9')
        return -1;
    int id = 0;
    for (const char *digit = name + 4; *digit; ++digit) {
        if (*digit < '0' || *digit > '9' || id > 999)
            return -1;
        id = id * 10 + *digit - '0';
    }
    return id;
}

static int i2c0_find(const char *directory, const struct stat *reference, int adapter, char name[48])
{
    DIR *list = opendir(directory);
    unsigned entries = 0;
    int matches = 0;
    if (!list)
        return -1;
    for (;;) {
        errno = 0;
        const struct dirent *entry = readdir(list);
        if (!entry) {
            if (errno)
                matches = -1;
            break;
        }
        if (++entries > 1024) {
            matches = -1;
            break;
        }
        const char *candidate = entry->d_name;
        if (adapter ? i2c0_adapter_number(candidate) < 0 : strncmp(candidate, "11007000.", 9))
            continue;
        size_t length = strlen(candidate);
        if (length >= 48 || !i2c0_same_of_node(directory, candidate, reference))
            continue;
        memcpy(name, candidate, length + 1);
        ++matches;
    }
    closedir(list);
    return matches;
}

static int i2c0_sysfs_file_equals(const char *path, const char *expected, size_t size)
{
    char value[64];
    int fd = open(path, O_RDONLY | O_NOFOLLOW | O_CLOEXEC);
    if (fd < 0)
        return 0;
    ssize_t count = read(fd, value, sizeof(value));
    close(fd);
    return count >= 0 && (size_t)count == size && !memcmp(value, expected, size);
}

static int i2c0_transport_phase(int report, const char *root)
{
    char node[256], platform[256], i2c[256], path[512], link[128];
    char controller[48] = {0}, adapter[48] = {0};
    struct stat reference;
    int present, host_count, adapter_count, driver_bound, id, ok;
    const char compatible[] = "mediatek,mt6779-i2c";

    dprintf(report, "\n--- I2C0 transport-only sysfs ---\n");
    if (strlen(root) > 128)
        return -1;
    snprintf(node, sizeof(node), "%s/firmware/devicetree/base/soc/i2c0@11007000", root);
    snprintf(platform, sizeof(platform), "%s/bus/platform/devices", root);
    snprintf(i2c, sizeof(i2c), "%s/bus/i2c/devices", root);
    if (stat(node, &reference) || !S_ISDIR(reference.st_mode)) {
        dprintf(report, "i2c0_of_node_present=no\ni2c0_transport_result=unverified\n");
        return -1;
    }
    snprintf(path, sizeof(path), "%s/compatible", node);
    present = i2c0_sysfs_file_equals(path, compatible, sizeof(compatible));
    dprintf(report, "i2c0_native_compatible=%s\n", present ? "yes" : "no");
    host_count = i2c0_find(platform, &reference, 0, controller);
    adapter_count = i2c0_find(i2c, &reference, 1, adapter);
    dprintf(report, "i2c0_platform_matches=%d\ni2c0_adapter_matches=%d\n", host_count, adapter_count);
    driver_bound = 0;
    if (host_count == 1) {
        snprintf(path, sizeof(path), "%s/%s/driver", platform, controller);
        ssize_t length = readlink(path, link, sizeof(link) - 1);
        if (length > 0 && (size_t)length < sizeof(link) - 1) {
            link[length] = '\0';
            const char *leaf = strrchr(link, '/');
            driver_bound = !strcmp(leaf ? leaf + 1 : link, "i2c-mt65xx");
        }
        dprintf(report, "i2c0_platform_device=%s\n", controller);
    }
    dprintf(report, "i2c0_native_driver_bound=%s\n", driver_bound ? "yes" : "no");
    id = adapter_count == 1 ? i2c0_adapter_number(adapter) : -1;
    if (id >= 0)
        dprintf(report, "i2c0_adapter=%s\n", adapter);
    ok = present && driver_bound && id >= 0;
    static const struct { const char *name; unsigned address; } clients[] = {
        {"Focaltech@38", 0x38}, {"gt1151@14", 0x14},
    };
    for (size_t i = 0; i < sizeof(clients) / sizeof(*clients); ++i) {
        snprintf(path, sizeof(path), "%s/%s/status", node, clients[i].name);
        int disabled = i2c0_sysfs_file_equals(path, "disabled", sizeof("disabled"));
        int absent = 0;
        if (id >= 0) {
            struct stat entry;
            snprintf(path, sizeof(path), "%s/%d-%04x", i2c, id, clients[i].address);
            absent = lstat(path, &entry) < 0 && errno == ENOENT;
        }
        dprintf(report, "i2c0_client_%02x_disabled=%s\ni2c0_client_%02x_absent=%s\n",
                clients[i].address, disabled ? "yes" : "no", clients[i].address,
                id < 0 ? "unknown" : absent ? "yes" : "no");
        ok = ok && disabled && absent;
    }
    dprintf(report, "i2c0_transport_result=%s\n", ok ? "enum_no_clients" : "unverified");
    return ok ? 0 : -1;
}
