/* SPDX-License-Identifier: BSD-2-Clause */
/*
 * Include only in the CPH2205 full-product physical_main.h after ram_volumes.h.
 * Run once as the original PID 1, after identity/preflight/disk inventory and
 * before the unchanged runtime_rootfs_capacity() and volume_prepare() checks.
 * The rootfs is shmem-backed. No new mount, LOOP change, policy or swap setup.
 */
#ifndef BR_PHYSICAL_ROOTFS_BUDGET_H
#define BR_PHYSICAL_ROOTFS_BUDGET_H

#include <sys/syscall.h>
#include <sys/statfs.h>
#include <sys/stat.h>
#include <inttypes.h>
#include <fcntl.h>
#include <stdio.h>
#include <string.h>
#include <unistd.h>
#include <errno.h>

#ifndef BR_RAM14_ROOTFS_BACKING
#error "Requires pinned RAM rootfs backings"
#endif

#define BR_UI_MIB UINT64_C(1048576)
#define BR_UI_PAGE UINT64_C(4096)
_Static_assert(VOLUME_COUNT == 5, "Requires five pinned volumes");
_Static_assert(VOLUME_BUNDLE_BYTES > 0 && VOLUME_BUNDLE_BYTES % BR_UI_PAGE == 0 &&
               VOLUME_BUNDLE_BYTES <= 3072 * BR_UI_MIB, "Review full-product budget");

struct br_rootfs_reading {
    uint64_t total, avail, flags;
    dev_t dev;
    ino_t ino;
};

/* Match the ACK rootfs superblock, not an arbitrary tmpfs mounted over /. */
static int br_rootfs_mounted(void)
{
    char line[512], source[64], target[128], type[64], mode[8];
    FILE *mounts = fopen("/proc/self/mounts", "re");
    if (!mounts)
        return -1;
    int roots = 0, valid = 1;
    while (fgets(line, sizeof(line), mounts)) {
        if (!strchr(line, '\n') ||
            sscanf(line, "%63s %127s %63s %7[^, ]", source, target, type, mode) != 4) {
            valid = 0;
            break;
        }
        if (strcmp(target, "/"))
            continue;
        ++roots;
        if (strcmp(source, "rootfs") || strcmp(type, "rootfs") || strcmp(mode, "rw"))
            valid = 0;
    }
    int complete = feof(mounts) && !ferror(mounts);
    if (fclose(mounts) || !complete || !valid || roots != 1)
        return volume_failure(EPERM);
    return 0;
}

static int br_rootfs_read(struct br_rootfs_reading *out)
{
    struct statfs fs;
    struct stat root, init;
    if (statfs("/", &fs) || stat("/", &root) || stat("/init", &init))
        return -1;
    if (fs.f_type != TMPFS_MAGIC || (fs.f_flags & MS_RDONLY) ||
        fs.f_bsize != 4096 || fs.f_frsize != 4096 || !fs.f_blocks ||
        fs.f_blocks > UINT64_MAX / BR_UI_PAGE || !fs.f_bavail ||
        fs.f_bavail != fs.f_bfree || fs.f_bavail > fs.f_blocks ||
        !S_ISDIR(root.st_mode) || !S_ISREG(init.st_mode) || root.st_dev != init.st_dev)
        return volume_failure(ENODEV);
    if (br_rootfs_mounted())
        return -1;
    FILE *swaps = fopen("/proc/swaps", "re");
    if (!swaps)
        return -1;
    char row[160];
    int empty = fgets(row, sizeof(row), swaps) && !strncmp(row, "Filename", 8) &&
                strchr(row, '\n') && !fgets(row, sizeof(row), swaps) && feof(swaps) && !ferror(swaps);
    if (fclose(swaps) || !empty)
        return volume_failure(EPERM);
    if (volume_memory_ok())
        return -1;
    *out = (struct br_rootfs_reading){
        .total = fs.f_blocks * BR_UI_PAGE, .avail = fs.f_bavail * BR_UI_PAGE,
        .flags = (uint64_t)fs.f_flags, .dev = root.st_dev, .ino = root.st_ino
    };
    return 0;
}

/* ACK 6.6 UAPI values. fspick passes a zero sb_flags_mask to the VFS.
 * A plain MS_REMOUNT would also require reconstructing the mount flags.
 * No retries with changed flags, no MS_FORCE, no fallback backing. */
static int br_rootfs_set_size(uint64_t bytes)
{
    enum { br_pick_cloexec = 1, br_pick_nofollow = 2, br_pick_noautomount = 4,
           br_set_string = 1, br_cmd_reconfigure = 7 };
    char size[32];
    int n = snprintf(size, sizeof(size), "%" PRIu64, bytes);
    if (n <= 0 || (size_t)n >= sizeof(size))
        return volume_failure(EOVERFLOW);
    int fd = (int)syscall(SYS_fspick, AT_FDCWD, "/",
                          br_pick_cloexec | br_pick_nofollow | br_pick_noautomount);
    if (fd < 0)
        return -1;
    if (syscall(SYS_fsconfig, fd, br_set_string, "size", size, 0) ||
        syscall(SYS_fsconfig, fd, br_cmd_reconfigure, NULL, NULL, 0)) {
        int saved = errno;
        (void)close(fd);
        return volume_failure(saved);
    }
    return close(fd);
}

static int br_rootfs_budget(void)
{
    const uint64_t needed = VOLUME_BUNDLE_BYTES + 32 * BR_UI_MIB;
    struct br_rootfs_reading before, after;
    if (getpid() != 1 || getuid() || geteuid() ||
        strcmp(volume_pins[2].name, "product") || strcmp(volume_pins[2].witness, "etc/build.prop"))
        return volume_failure(EPERM);
    uint64_t sum = 0;
    for (size_t i = 0; i < VOLUME_COUNT; ++i) {
        uint64_t n = volume_pins[i].size;
        if (!n || n % BR_UI_PAGE || n > VOLUME_BUNDLE_BYTES - sum)
            return volume_failure(EINVAL);
        sum += n;
    }
    if (sum != VOLUME_BUNDLE_BYTES)
        return volume_failure(EINVAL);
    if (br_rootfs_read(&before))
        return -1;
    if (before.avail >= needed)
        return 0;
    uint64_t used = before.total - before.avail;
    if (used > 96 * BR_UI_MIB || needed - before.avail > 512 * BR_UI_MIB)
        return volume_failure(ENOSPC);
    /* 4 KiB aligned, bounded by 3072+32+96 MiB, only current use + need. */
    uint64_t target = used + needed;
    char message[192];
    int n = snprintf(message, sizeof(message),
                     "<3>BR_RAM14 initial_total=%" PRIu64 " initial_available=%" PRIu64
                     " rootfs_requested=%" PRIu64 "\n", before.total, before.avail, target);
    if (n <= 0 || (size_t)n >= sizeof(message) || write(STDERR_FILENO, message, (size_t)n) != n)
        return volume_failure(EIO);
    if (br_rootfs_set_size(target) || br_rootfs_read(&after))
        return -1;
    if (after.total != target || after.avail != needed || after.dev != before.dev ||
        after.ino != before.ino || after.flags != before.flags)
        return volume_failure(EIO);
    return 0;
}
#undef BR_UI_MIB
#undef BR_UI_PAGE
#endif
