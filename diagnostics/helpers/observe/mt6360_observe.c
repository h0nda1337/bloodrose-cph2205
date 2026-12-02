#include "bloodrose_private_identity.h"
// SPDX-License-Identifier: BSD-2-Clause
// Copyright (c) 2026 h0nda1337
/* Native MT6360 observation: fixed readonly sysfs only.
 * Same private lab/preflight guards; no userspace I2C, MMIO or rail operation.
 */
#define _GNU_SOURCE
#include <dirent.h>
#include <errno.h>
#include <fcntl.h>
#include <linux/magic.h>
#include <limits.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <sys/statfs.h>
#include <sys/types.h>
#include <sys/utsname.h>
#include <time.h>
#include <unistd.h>

#define DT_BUS "/sys/firmware/devicetree/base/soc/i2c5@11016000"
#define ADAPTER_CLASS "/sys/class/i2c-dev"

static int read_once(const char *path, void *buffer, size_t capacity)
{
    int fd = open(path, O_RDONLY | O_CLOEXEC);
    ssize_t result;
    if (fd < 0)
        return -1;
    result = read(fd, buffer, capacity);
    close(fd);
    return result < 0 ? -1 : (int)result;
}

static uint32_t be32(const unsigned char *value)
{
    return (uint32_t)value[0] << 24 | (uint32_t)value[1] << 16 |
           (uint32_t)value[2] << 8 | value[3];
}

static int adapter_number(const char *name)
{
    unsigned int value = 0;
    const char *cursor;
    if (strncmp(name, "i2c-", 4))
        return -1;
    cursor = name + 4;
    if (!*cursor)
        return -1;
    for (; *cursor; ++cursor) {
        if (*cursor < '0' || *cursor > '9')
            return -1;
        value = value * 10 + (unsigned int)(*cursor - '0');
        if (value > 255)
            return -1;
    }
    return (int)value;
}

static int utc_syntax(const char *value)
{
    static const char shape[] = "0000-00-00T00:00:00Z";
    for (size_t index = 0; index < sizeof(shape) - 1; ++index) {
        if (shape[index] == '0') {
            if (value[index] < '0' || value[index] > '9')
                return 0;
        } else if (value[index] != shape[index]) {
            return 0;
        }
    }
    return 1;
}

static int canonical_preflight(const char *text, size_t count)
{
    static const char prefix[] = "BLOODROSE_HOST_PREFLIGHT_V1\n"
        "model=CPH2205\nserial=" BLOODROSE_EXPECTED_SERIAL "\nnormal_boot_completed=1\n"
        "battery_percent=";
    static const char suffix[] = "observed_utc=";
    const char *cursor, *end = text + count;
    unsigned int battery = 0, digits = 0;
    if (count <= sizeof(prefix) - 1 || memcmp(text, prefix, sizeof(prefix) - 1))
        return 0;
    cursor = text + sizeof(prefix) - 1;
    if (*cursor == '0')
        return 0;
    while (cursor < end && *cursor >= '0' && *cursor <= '9') {
        if (++digits > 3)
            return 0;
        battery = battery * 10 + (unsigned int)(*cursor++ - '0');
    }
    if (!digits || battery < 20 || battery > 100 || cursor == end || *cursor++ != '\n')
        return 0;
    if ((size_t)(end - cursor) != sizeof(suffix) - 1 + 20 + 1 ||
        memcmp(cursor, suffix, sizeof(suffix) - 1))
        return 0;
    cursor += sizeof(suffix) - 1;
    /* Syntax only: freshness belongs to the validated host/PID1 contract. */
    return utc_syntax(cursor) && cursor[20] == '\n';
}

static int lab_context_valid(void)
{
    struct utsname kernel;
    struct statfs filesystem;
    struct stat info;
    struct timespec now;
    char text[4096];
    int fd, count;
    if (geteuid() != 0 || getppid() != 1 || uname(&kernel) ||
        strcmp(kernel.release, "6.6.89-cph2205-lab-gebbf6177d5ae-dirty") ||
        clock_gettime(CLOCK_MONOTONIC, &now) || now.tv_sec < 0 || now.tv_sec >= 45)
        return 0;
    /* TMPFS_MAGIC is shared by tmpfs/devtmpfs, not mount provenance. */
    if (statfs("/dev", &filesystem) || filesystem.f_type != TMPFS_MAGIC ||
        statfs("/sys", &filesystem) || filesystem.f_type != SYSFS_MAGIC)
        return 0;
    fd = open("/host-preflight.txt", O_RDONLY | O_CLOEXEC | O_NOFOLLOW);
    if (fd < 0)
        return 0;
    if (fstat(fd, &info) || !S_ISREG(info.st_mode) || info.st_size <= 0 || info.st_size > 4096) {
        close(fd);
        return 0;
    }
    count = (int)read(fd, text, sizeof(text));
    close(fd);
    if (count != info.st_size)
        return 0;
    return canonical_preflight(text, (size_t)count);
}

#define DT_PARENT DT_BUS "/subpmic@34"
#define DT_REGULATORS DT_PARENT "/regulators"
#define DT_MMC "/sys/firmware/devicetree/base/soc/msdc@11240000"
#define REGULATOR_CLASS "/sys/class/regulator"
#define PROFILE "BLOODROSE_MT6360_OBSERVE_V1"
#define CHILD_NAME "bloodrose-mt6360-observe"

static const char expected_policy[] =
    "profile=" PROFILE "\nphase=observe-only\nirq_policy=none\n"
    "register_value_writes=blocked\nread_allowlist=300:1,204:4,209:1,20b:1,20f:1\n"
    "read_transactions=5\ndenied_writes=0\n";
static const char snapshot_format[] =
    "profile=" PROFILE "\nphase=observe-only\nsample=probe-cached\n"
    "provider_count=2\nldo_ids=3,5\nvalid_ops_mask=0\ndenied_changes=0\n"
    "auto_init=none\ninput_supplies=unmanaged\nirq_policy=none\n"
    "pmu_id=%02x\nldo_04_07=%02x%02x%02x%02x\nldo_09=%02x\nldo_0b=%02x\nldo_0f=%02x\n";
static const char snapshot_scan[] =
    "profile=" PROFILE "\nphase=observe-only\nsample=probe-cached\n"
    "provider_count=2\nldo_ids=3,5\nvalid_ops_mask=0\ndenied_changes=0\n"
    "auto_init=none\ninput_supplies=unmanaged\nirq_policy=none\n"
    "pmu_id=%2x\nldo_04_07=%2x%2x%2x%2x\nldo_09=%2x\nldo_0b=%2x\nldo_0f=%2x\n%n";

struct cached_sample { unsigned int bytes[8]; };

static int exact_bytes(const char *path, const void *expected, size_t length)
{
    unsigned char data[128];
    int count;
    if (length > sizeof(data))
        return 0;
    count = read_once(path, data, sizeof(data));
    return count >= 0 && (size_t)count == length && !memcmp(data, expected, length);
}

static int exact_cell(const char *path, uint32_t expected)
{
    unsigned char data[8];
    return read_once(path, data, sizeof(data)) == 4 && be32(data) == expected;
}

static int bus_scope_valid(void)
{
    static const char expected[] = "mediatek,mt6779-i2c";
    static const char *disabled[] = {"usb_type_c@4e", "subpmic_pmic@1a", "subpmic_ldo@64"};
    static const uint32_t expected_reg[] = {0, 0x11016000, 0, 0x1000, 0, 0x11000500, 0, 0x80};
    unsigned char buffer[128];
    char path[512];
    int count = read_once(DT_BUS "/compatible", buffer, sizeof(buffer));
    if (count != (int)sizeof(expected) || memcmp(buffer, expected, sizeof(expected)))
        return 0;
    count = read_once(DT_BUS "/reg", buffer, sizeof(buffer));
    if (count != (int)sizeof(expected_reg))
        return 0;
    for (size_t index = 0; index < sizeof(expected_reg) / sizeof(*expected_reg); ++index)
        if (be32(buffer + index * 4) != expected_reg[index])
            return 0;
    count = read_once(DT_BUS "/clock-frequency", buffer, sizeof(buffer));
    if (count != 4 || be32(buffer) != 100000)
        return 0;
    for (size_t index = 0; index < sizeof(disabled) / sizeof(*disabled); ++index) {
        snprintf(path, sizeof(path), DT_BUS "/%s/status", disabled[index]);
        if (!exact_bytes(path, "disabled", 9))
            return 0;
    }
    if (!exact_bytes("/sys/firmware/devicetree/base/compatible", "mediatek,MT6779", sizeof("mediatek,MT6779")) ||
        !exact_bytes(DT_PARENT "/compatible", "bloodrose,cph2205-mt6360-observe", sizeof("bloodrose,cph2205-mt6360-observe")) ||
        !exact_bytes(DT_PARENT "/status", "okay", 5) ||
        !exact_bytes(DT_PARENT "/bloodrose,observe-only", "", 0) ||
        !exact_cell(DT_PARENT "/reg", 0x34) ||
        !exact_bytes(DT_MMC "/status", "disabled", 9) ||
        !exact_cell(DT_MMC "/vmmc-supply", 97) || !exact_cell(DT_MMC "/vqmmc-supply", 98))
        return 0;
    for (unsigned int index = 0; index < 2; ++index) {
        const char *node = index ? "ldo5" : "ldo3";
        snprintf(path, sizeof(path), DT_REGULATORS "/%s/status", node);
        if (!exact_bytes(path, "okay", 5))
            return 0;
        snprintf(path, sizeof(path), DT_REGULATORS "/%s/phandle", node);
        if (!exact_cell(path, index ? 97 : 98))
            return 0;
        snprintf(path, sizeof(path), DT_REGULATORS "/%s/regulator-min-microvolt", node);
        if (!exact_cell(path, index ? 2700000 : 1200000))
            return 0;
        snprintf(path, sizeof(path), DT_REGULATORS "/%s/regulator-max-microvolt", node);
        if (!exact_cell(path, 3600000))
            return 0;
    }
    return 1;
}

static int selected_adapter(void)
{
    struct dirent *entry;
    DIR *directory = opendir(ADAPTER_CLASS);
    unsigned int entries = 0;
    int selected = -1;
    char path[512], resolved[PATH_MAX], text[64], extra;
    if (!directory)
        return -1;
    while ((entry = readdir(directory))) {
        int number, count;
        unsigned int device_major, device_minor;
        if (entry->d_name[0] == '.')
            continue;
        if (++entries > 32) {
            selected = -1;
            break;
        }
        number = adapter_number(entry->d_name);
        if (number < 0)
            continue;
        snprintf(path, sizeof(path), ADAPTER_CLASS "/%s/device/of_node", entry->d_name);
        if (!realpath(path, resolved) || strcmp(resolved, DT_BUS))
            continue;
        snprintf(path, sizeof(path), ADAPTER_CLASS "/%s/dev", entry->d_name);
        count = read_once(path, text, sizeof(text) - 1);
        if (count < 1 || count >= (int)sizeof(text) - 1) {
            selected = -1;
            break;
        }
        text[count] = '\0';
        if (sscanf(text, "%u:%u %c", &device_major, &device_minor, &extra) != 2 ||
            device_major != 89 || device_minor != (unsigned int)number || selected >= 0) {
            selected = -1;
            break;
        }
        selected = number;
    }
    closedir(directory);
    return selected;
}

static int read_text(const char *path, char *text, size_t capacity)
{
    int count;
    if (capacity < 2)
        return 0;
    count = read_once(path, text, capacity - 1);
    if (count <= 0 || (size_t)count >= capacity - 1)
        return 0;
    text[count] = '\0';
    return strlen(text) == (size_t)count;
}

static int parse_snapshot(const char *text, struct cached_sample *sample)
{
    char canonical[1024];
    unsigned int *v = sample->bytes;
    int consumed = -1;
    if (sscanf(text, snapshot_scan, &v[0], &v[1], &v[2], &v[3], &v[4], &v[5], &v[6], &v[7], &consumed) != 8 ||
        consumed < 0 || text[consumed] || v[0] != 0x53)
        return 0;
    for (unsigned int index = 0; index < 8; ++index)
        if (v[index] > 255)
            return 0;
    snprintf(canonical, sizeof(canonical), snapshot_format, v[0], v[1], v[2], v[3], v[4], v[5], v[6], v[7]);
    return !strcmp(canonical, text);
}

static int child_name_valid(const char *name)
{
    const char *cursor;
    unsigned int value = 0, digits = 0;
    if (strncmp(name, CHILD_NAME ".", sizeof(CHILD_NAME)))
        return 0;
    cursor = name + sizeof(CHILD_NAME);
    while (*cursor >= '0' && *cursor <= '9') {
        if (++digits > 4)
            return 0;
        value = value * 10 + (unsigned int)(*cursor++ - '0');
    }
    return digits && value <= 4095 && !strcmp(cursor, ".auto");
}

static int find_native_child(int number, char *child, size_t capacity)
{
    char link[512], path[PATH_MAX], parent[PATH_MAX], resolved[PATH_MAX];
    DIR *directory;
    struct dirent *entry;
    unsigned int entries = 0, matches = 0;
    snprintf(link, sizeof(link), "/sys/bus/i2c/devices/%d-0034/driver", number);
    if (!realpath(link, resolved) || strcmp(resolved, "/sys/bus/i2c/drivers/mt6360"))
        return 0;
    snprintf(link, sizeof(link), "/sys/bus/i2c/devices/%d-0034/of_node", number);
    if (!realpath(link, resolved) || strcmp(resolved, DT_PARENT))
        return 0;
    snprintf(link, sizeof(link), "/sys/bus/i2c/devices/%d-0064/name", number);
    if (!exact_bytes(link, "dummy\n", 6))
        return 0;
    snprintf(link, sizeof(link), "/sys/bus/i2c/devices/%d-0064/driver", number);
    if (!realpath(link, resolved) || strcmp(resolved, "/sys/bus/i2c/drivers/dummy"))
        return 0;
    snprintf(link, sizeof(link), "/sys/bus/i2c/devices/%d-0034", number);
    if (!realpath(link, parent) || strncmp(parent, "/sys/devices/", 13))
        return 0;
    directory = opendir(parent);
    if (!directory)
        return 0;
    while ((entry = readdir(directory))) {
        int n;
        if (entry->d_name[0] == '.')
            continue;
        if (++entries > 128) { matches = 0; break; }
        if (!child_name_valid(entry->d_name))
            continue;
        if (++matches != 1) { matches = 0; break; }
        n = snprintf(path, sizeof(path), "%s/%s", parent, entry->d_name);
        if (n < 0 || n >= (int)sizeof(path) || !realpath(path, resolved) || strcmp(path, resolved) ||
            strlen(resolved) >= capacity) { matches = 0; break; }
        strcpy(child, resolved);
    }
    closedir(directory);
    if (matches != 1)
        return 0;
    if (snprintf(path, sizeof(path), "%s/driver", child) >= (int)sizeof(path) ||
        !realpath(path, resolved) || strcmp(resolved, "/sys/bus/platform/drivers/" CHILD_NAME))
        return 0;
    return 1;
}

/* Immutable voltage facts from OEM235dfa/F72 ranges; no voltages are programmed. */
static const unsigned int ldo3_ranges[][4] = {
    {1200000, 0x00, 0x09, 10000},
    {1300000, 0x0a, 0x10, 0},
    {1310000, 0x11, 0x19, 10000},
    {1400000, 0x1a, 0x1f, 0},
    {1500000, 0x20, 0x29, 10000},
    {1600000, 0x2a, 0x2f, 0},
    {1700000, 0x30, 0x39, 10000},
    {1800000, 0x3a, 0x40, 0},
    {1810000, 0x41, 0x49, 10000},
    {1900000, 0x4a, 0x4f, 0},
    {2000000, 0x50, 0x59, 10000},
    {2100000, 0x5a, 0x60, 0},
    {2110000, 0x61, 0x69, 10000},
    {2200000, 0x6a, 0x70, 0},
    {2210000, 0x71, 0x79, 10000},
    {2300000, 0x7a, 0x7f, 0},
    {2700000, 0x80, 0x89, 10000},
    {2800000, 0x8a, 0x90, 0},
    {2810000, 0x91, 0x99, 10000},
    {2900000, 0x9a, 0xa0, 0},
    {2910000, 0xa1, 0xa9, 10000},
    {3000000, 0xaa, 0xb0, 0},
    {3010000, 0xb1, 0xb9, 10000},
    {3100000, 0xba, 0xc0, 0},
    {3110000, 0xc1, 0xc9, 10000},
    {3200000, 0xca, 0xcf, 0},
    {3300000, 0xd0, 0xd9, 10000},
    {3400000, 0xda, 0xe0, 0},
    {3410000, 0xe1, 0xe9, 10000},
    {3500000, 0xea, 0xf0, 0},
    {3510000, 0xf1, 0xf9, 10000},
    {3600000, 0xfa, 0xff, 0},
};
static const unsigned int ldo5_ranges[][4] = {
    {2700000, 0x00, 0x09, 10000},
    {2800000, 0x0a, 0x10, 0},
    {2810000, 0x11, 0x19, 10000},
    {2900000, 0x1a, 0x20, 0},
    {2910000, 0x21, 0x29, 10000},
    {3000000, 0x2a, 0x30, 0},
    {3010000, 0x31, 0x39, 10000},
    {3100000, 0x3a, 0x40, 0},
    {3110000, 0x41, 0x49, 10000},
    {3200000, 0x4a, 0x4f, 0},
    {3300000, 0x50, 0x59, 10000},
    {3400000, 0x5a, 0x60, 0},
    {3410000, 0x61, 0x69, 10000},
    {3500000, 0x6a, 0x70, 0},
    {3510000, 0x71, 0x79, 10000},
    {3600000, 0x7a, 0x7f, 0},
};

static int nominal_voltage(unsigned int index, unsigned int selector)
{
    const unsigned int (*rows)[4] = index ? ldo5_ranges : ldo3_ranges;
    size_t count = index ? sizeof(ldo5_ranges) / sizeof(*ldo5_ranges) : sizeof(ldo3_ranges) / sizeof(*ldo3_ranges);
    if (index)
        selector &= 0x7f;
    for (size_t row = 0; row < count; ++row)
        if (selector >= rows[row][1] && selector <= rows[row][2])
            return (int)(rows[row][0] + (selector - rows[row][1]) * rows[row][3]);
    return -1;
}

static int verify_regulator_class(const char *child, const struct cached_sample *sample)
{
    DIR *directory = opendir(REGULATOR_CLASS);
    struct dirent *entry;
    char path[512], resolved[PATH_MAX], prefix[PATH_MAX], text[64], expected[64];
    unsigned int entries = 0, seen[2] = {0};
    int result = 1;
    if (!directory || snprintf(prefix, sizeof(prefix), "%s/regulator/", child) >= (int)sizeof(prefix)) {
        if (directory) closedir(directory);
        return 0;
    }
    while ((entry = readdir(directory))) {
        int index, scoped;
        if (entry->d_name[0] == '.')
            continue;
        if (++entries > 128) { result = 0; break; }
        if (strncmp(entry->d_name, "regulator.", 10))
            continue;
        snprintf(path, sizeof(path), REGULATOR_CLASS "/%s", entry->d_name);
        if (!realpath(path, resolved)) { result = 0; break; }
        scoped = !strncmp(resolved, prefix, strlen(prefix));
        if (scoped && strcmp(resolved + strlen(prefix), entry->d_name)) { result = 0; break; }
        /* Read only identity links globally; never another rail's attributes. */
        snprintf(path, sizeof(path), REGULATOR_CLASS "/%s/of_node", entry->d_name);
        if (!realpath(path, resolved)) {
            if (scoped) { result = 0; break; }
            continue;
        }
        if (!strcmp(resolved, DT_REGULATORS "/ldo3")) index = 0;
        else if (!strcmp(resolved, DT_REGULATORS "/ldo5")) index = 1;
        else {
            if (scoped) { result = 0; break; }
            continue;
        }
        if (!scoped || ++seen[index] != 1) { result = 0; break; }
        snprintf(path, sizeof(path), REGULATOR_CLASS "/%s/name", entry->d_name);
        if (!exact_bytes(path, index ? "VMCH\n" : "VMC\n", index ? 5 : 4)) { result = 0; break; }
        snprintf(path, sizeof(path), REGULATOR_CLASS "/%s/state", entry->d_name);
        if (!exact_bytes(path, sample->bytes[index ? 6 : 2] & 4 ? "enabled\n" : "disabled\n",
                         sample->bytes[index ? 6 : 2] & 4 ? 8 : 9)) { result = 0; break; }
        snprintf(path, sizeof(path), REGULATOR_CLASS "/%s/microvolts", entry->d_name);
        snprintf(expected, sizeof(expected), "%d\n", nominal_voltage((unsigned int)index, sample->bytes[index ? 7 : 5]));
        if (!read_text(path, text, sizeof(text)) || strcmp(text, expected)) { result = 0; break; }
        printf("mt6360_observe_ldo%d_class=%s\nmt6360_observe_ldo%d_nominal_microvolts=%s",
               index ? 5 : 3, entry->d_name, index ? 5 : 3, text);
        printf("mt6360_observe_ldo%d_state=%s\n", index ? 5 : 3,
               sample->bytes[index ? 6 : 2] & 4 ? "enabled" : "disabled");
    }
    closedir(directory);
    return result && seen[0] == 1 && seen[1] == 1;
}

int main(void)
{
    char path[PATH_MAX], child[PATH_MAX], text[1024];
    struct cached_sample sample, after_sample;
    int number;
    setvbuf(stdout, NULL, _IONBF, 0);
    puts("BLOODROSE_MT6360_SYSFS_V1 scope=readonly native probe-cached observation; no userspace I2C or rail operations");
    if (!lab_context_valid() || !bus_scope_valid()) {
        puts("mt6360_observe_context=rejected"); return 77;
    }
    number = selected_adapter();
    if (number < 0 || !find_native_child(number, child, sizeof(child))) {
        puts("mt6360_observe_native_binding=rejected"); return 78;
    }
    snprintf(path, sizeof(path), "/sys/bus/i2c/devices/%d-0034/bloodrose_observe/policy", number);
    if (!lab_context_valid() || !read_text(path, text, sizeof(text)) || strcmp(text, expected_policy)) {
        puts("mt6360_observe_policy=rejected"); return 79;
    }
    if (snprintf(path, sizeof(path), "%s/bloodrose_observe/snapshot", child) >= (int)sizeof(path) ||
        !read_text(path, text, sizeof(text)) || !parse_snapshot(text, &sample)) {
        puts("mt6360_observe_snapshot=rejected"); return 80;
    }
    if (!verify_regulator_class(child, &sample)) {
        puts("mt6360_observe_regulator_class=rejected"); return 81;
    }
    /* Repeat policy/guards after reads: changed counters or deadline fail closed. */
    snprintf(path, sizeof(path), "/sys/bus/i2c/devices/%d-0034/bloodrose_observe/policy", number);
    if (!read_text(path, text, sizeof(text)) || strcmp(text, expected_policy) ||
        !lab_context_valid() || !bus_scope_valid() || selected_adapter() != number) {
        puts("mt6360_observe_postcheck=rejected"); return 82;
    }
    if (snprintf(path, sizeof(path), "%s/bloodrose_observe/snapshot", child) >= (int)sizeof(path) ||
        !read_text(path, text, sizeof(text)) || !parse_snapshot(text, &after_sample) ||
        memcmp(&sample, &after_sample, sizeof(sample)) || !lab_context_valid()) {
        puts("mt6360_observe_postsnapshot=rejected"); return 82;
    }
    printf("mt6360_observe_adapter=%d\nmt6360_observe_profile=" PROFILE "\n", number);
    printf("mt6360_observe_pmu_id=0x%02x\nmt6360_observe_ldo_04_07=%02x%02x%02x%02x\n"
           "mt6360_observe_ldo_09=%02x\nmt6360_observe_ldo_0b=%02x\nmt6360_observe_ldo_0f=%02x\n",
           sample.bytes[0], sample.bytes[1], sample.bytes[2], sample.bytes[3], sample.bytes[4], sample.bytes[5], sample.bytes[6], sample.bytes[7]);
    puts("mt6360_observe_sample=probe-cached\nmt6360_observe_providers=2\nmt6360_observe_irq=none\n"
         "mt6360_observe_read_transactions=5\nmt6360_observe_valid_ops_mask=0\n"
         "mt6360_observe_auto_init=none\nmt6360_observe_input_supplies=unmanaged\n"
         "mt6360_observe_denied_writes=0\nmt6360_observe_denied_changes=0\nmt6360_observe_complete=yes");
    return 0;
}
