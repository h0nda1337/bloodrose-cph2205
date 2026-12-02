#include "bloodrose_private_identity.h"
// SPDX-License-Identifier: BSD-2-Clause
// Copyright (c) 2026 h0nda1337
/* Fixed MT6360 PMU identity read for the isolated CPH2205 recovery probe.
 * No scan, arbitrary address, register-value write, or regulator operation.
 * Must be launched by the RAM PID1 after its own validated host preflight.
 */
#define _GNU_SOURCE
#include <dirent.h>
#include <errno.h>
#include <fcntl.h>
#include <linux/i2c-dev.h>
#include <linux/i2c.h>
#include <linux/magic.h>
#include <limits.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <sys/stat.h>
#include <sys/statfs.h>
#include <sys/sysmacros.h>
#include <sys/types.h>
#include <sys/utsname.h>
#include <time.h>
#include <unistd.h>

#define DT_BUS "/sys/firmware/devicetree/base/soc/i2c5@11016000"
#define DEV_NODE "/dev/bloodrose-i2c-id"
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

static int bus_scope_valid(void)
{
    static const char expected[] = "mediatek,mt6779-i2c";
    static const char *children[] = {"usb_type_c@4e", "subpmic@34", "subpmic_pmic@1a", "subpmic_ldo@64"};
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
    for (size_t index = 0; index < sizeof(children) / sizeof(*children); ++index) {
        snprintf(path, sizeof(path), DT_BUS "/%s/status", children[index]);
        count = read_once(path, buffer, sizeof(buffer));
        if (count != 9 || memcmp(buffer, "disabled\0", 9))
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
    struct stat info;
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
        snprintf(path, sizeof(path), "/sys/bus/i2c/devices/%d-0034", number);
        errno = 0;
        if (!lstat(path, &info) || errno != ENOENT) {
            selected = -1;
            break;
        }
        selected = number;
    }
    closedir(directory);
    return selected;
}

int main(void)
{
    unsigned long functions = 0;
    unsigned char pointer = 0, identity = 0;
    struct timespec before = {0}, after = {0};
    struct stat info;
    struct i2c_msg messages[2] = {
        {.addr = 0x34, .flags = 0, .len = 1, .buf = &pointer},
        {.addr = 0x34, .flags = I2C_M_RD, .len = 1, .buf = &identity},
    };
    struct i2c_rdwr_ioctl_data transaction = {.msgs = messages, .nmsgs = 2};
    int number, fd, result, saved_errno, after_clock_valid;
    setvbuf(stdout, NULL, _IONBF, 0);
    puts("BLOODROSE_I2C_ID_V1 scope=one PMU identity transaction; no scan or regulator writes");
    if (!lab_context_valid() || !bus_scope_valid()) {
        puts("i2c_identity_context=rejected; no I2C device opened");
        return 77;
    }
    number = selected_adapter();
    if (number < 0) {
        puts("i2c_identity_adapter=absent ambiguous or claimed; no I2C device opened");
        return 78;
    }
    if (mknod(DEV_NODE, S_IFCHR | 0600, makedev(89, number))) {
        printf("i2c_identity_mknod_errno=%d\n", errno);
        return 79;
    }
    if (lstat(DEV_NODE, &info) || !S_ISCHR(info.st_mode) ||
        major(info.st_rdev) != 89 || minor(info.st_rdev) != (unsigned int)number) {
        puts("i2c_identity_device_node=rejected");
        return 80;
    }
    fd = open(DEV_NODE, O_RDWR | O_CLOEXEC | O_NOFOLLOW);
    if (fd < 0) {
        printf("i2c_identity_open_errno=%d\n", errno);
        unlink(DEV_NODE);
        return 81;
    }
    errno = 0;
    if (ioctl(fd, I2C_FUNCS, &functions) || !(functions & I2C_FUNC_I2C)) {
        printf("i2c_identity_functions_rejected errno=%d\n", errno);
        close(fd);
        unlink(DEV_NODE);
        return 82;
    }
    puts("i2c_identity_protocol=address0x34_register0x00_read1");
    if (clock_gettime(CLOCK_MONOTONIC, &before) || before.tv_sec < 0 ||
        before.tv_sec >= 45 || before.tv_nsec < 0 || before.tv_nsec >= 1000000000L) {
        puts("i2c_identity_clock_or_deadline=rejected; no I2C transaction issued");
        close(fd);
        unlink(DEV_NODE);
        return 85;
    }
    errno = 0;
    result = ioctl(fd, I2C_RDWR, &transaction);
    saved_errno = errno;
    after_clock_valid = !clock_gettime(CLOCK_MONOTONIC, &after) &&
        after.tv_nsec >= 0 && after.tv_nsec < 1000000000L &&
        (after.tv_sec > before.tv_sec ||
         (after.tv_sec == before.tv_sec && after.tv_nsec >= before.tv_nsec));
    close(fd);
    unlink(DEV_NODE);
    printf("i2c_identity_adapter_number=%d\ni2c_identity_ioctl_rc=%d\ni2c_identity_ioctl_errno=%d\n",
           number, result, saved_errno);
    if (after_clock_valid)
        printf("i2c_identity_duration_us=%lld\n", (long long)(after.tv_sec - before.tv_sec) * 1000000 +
               (long long)(after.tv_nsec - before.tv_nsec) / 1000);
    else
        puts("i2c_identity_duration_us=unavailable");
    if (result != 2)
        return 83;
    printf("i2c_identity_pmu_device_info=0x%02x\ni2c_identity_family_matches=%s\n", identity,
           (identity & 0xf0) == 0x50 ? "yes" : "no");
    return (identity & 0xf0) == 0x50 ? 0 : 84;
}
