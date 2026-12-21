/* SPDX-License-Identifier: BSD-2-Clause */
/* This test uses in-memory fakes for ALL calls into procfs, VFS and fspick. */
#define _GNU_SOURCE
#include <assert.h>
#include <errno.h>
#include <fcntl.h>
#include <inttypes.h>
#include <linux/magic.h>
#include <stdarg.h>
#include <stdio.h>
#include <string.h>
#include <sys/mount.h>
#include <sys/stat.h>
#include <sys/statfs.h>
#include <sys/statvfs.h>
#include <sys/syscall.h>
#include <unistd.h>
#include "fixture_types.h"
#define MIB UINT64_C(1048576)
#define TARGET (VOLUME_BUNDLE_BYTES + 32 * MIB)

struct scenario {
    uint64_t total, used, memory_kb, requested;
    int uid, pid, wrong_mount, bad_swaps, missing, low_after;
    int swapped_after, swapped_before, memory_after;
    int calls, closes, bad_step, mode_change, dev_change, failed_close;
    int zero, ro, ramfs, invalid_fs, short_write, no_apply;
    int duplicate_root;
} c;
static int cases;

static void reset(void)
{
    c = (struct scenario){.pid = 1, .total = UINT64_C(3057528832),
                          .used = 4 * MIB, .memory_kb = 5618564};
}

static FILE *mock_open(const char *name, const char *mode)
{
    static char text[1024];
    assert(!strcmp(mode, "re"));
    if (c.missing) {
        errno = ENOENT;
        return NULL;
    }
    if (!strcmp(name, "/proc/self/mounts")) {
        snprintf(text, sizeof(text), "%s\nproc /proc proc rw,nosuid 0 0\n%s",
                 c.wrong_mount ? "foo / tmpfs rw 0 0" : "rootfs / rootfs rw,size=123k 0 0",
                 c.duplicate_root ? "rootfs / rootfs rw 0 0\n" : "");
    } else if (!strcmp(name, "/proc/swaps")) {
        snprintf(text, sizeof(text), "%s%s", c.bad_swaps ? "" : "Filename Type Size Used Priority\n",
                 c.swapped_before || (c.swapped_after && c.closes) ? "active\n" : "");
    } else {
        assert(!strcmp(name, "/proc/meminfo"));
        uint64_t kb = c.memory_after && c.closes ? 1 : c.memory_kb;
        snprintf(text, sizeof(text), "MemTotal: 5971740 kB\nMemAvailable: %" PRIu64 " kB\n", kb);
    }
    return fmemopen(text, strlen(text), "r");
}

static int mock_statfs(const char *name, struct statfs *out)
{
    assert(!strcmp(name, "/"));
    *out = (struct statfs){.f_type = c.ramfs ? RAMFS_MAGIC : TMPFS_MAGIC,
                          .f_bsize = 4096, .f_frsize = 4096,
                          .f_flags = 0x20 | (c.ro ? 1 : 0) | (c.closes && c.mode_change ? 2 : 0)};
    out->f_blocks = c.invalid_fs ? UINT64_MAX : c.total / 4096;
    out->f_bavail = c.zero ? 0 : (c.total - c.used) / 4096;
    if (c.low_after && c.closes)
        --out->f_bavail;
    out->f_bfree = out->f_bavail;
    return 0;
}

static int mock_statvfs(const char *name, struct statvfs *out)
{
    struct statfs fs;
    mock_statfs(name, &fs);
    *out = (struct statvfs){.f_blocks=fs.f_blocks, .f_frsize=4096, .f_bavail=fs.f_bavail};
    return 0;
}

static int mock_stat(const char *name, struct stat *out)
{
    assert(!strcmp(name, "/") || !strcmp(name, "/init"));
    *out = (struct stat){.st_dev = c.dev_change && c.closes ? 21 : 20, .st_ino = 2,
                         .st_mode = !strcmp(name, "/") ? S_IFDIR : S_IFREG};
    return 0;
}

static int mock_close(int fd)
{
    assert(fd == 51 && !c.closes);
    c.closes++;
    if (c.failed_close) {
        errno = EIO;
        return -1;
    }
    errno = EAGAIN;
    return 0;
}

static ssize_t mock_write(int fd, const void *data, size_t n)
{
    assert(fd == STDERR_FILENO && !strncmp(data, "<3>BR_RAM14 ", 12));
    return (ssize_t)n - c.short_write;
}

static long mock_syscall(long number, ...)
{
    ++c.calls;
    va_list args;
    va_start(args, number);
    if (c.calls == 1) {
        assert(number == SYS_fspick && va_arg(args, int) == AT_FDCWD);
        assert(!strcmp(va_arg(args, char *), "/") && va_arg(args, int) == 7);
    } else {
        assert(number == SYS_fsconfig && va_arg(args, int) == 51);
        if (c.calls == 2) {
            assert(va_arg(args, int) == 1 && !strcmp(va_arg(args, char *), "size"));
            char tail;
            assert(sscanf(va_arg(args, char *), "%" SCNu64 "%c", &c.requested, &tail) == 1);
            assert(c.requested > c.total && c.requested == c.used + TARGET);
        } else {
            assert(c.calls == 3 && va_arg(args, int) == 7);
            assert(va_arg(args, void *) == NULL && va_arg(args, void *) == NULL);
            if (!c.no_apply && c.bad_step != 3)
                c.total = c.requested;
        }
        assert(va_arg(args, int) == 0);
    }
    va_end(args);
    if (c.bad_step == c.calls) {
        errno = EACCES;
        return -1;
    }
    return c.calls == 1 ? 51 : 0;
}

#define fopen mock_open
#define statfs(a,b) mock_statfs((a),(b))
#define statvfs(a,b) mock_statvfs((a),(b))
#define stat(a,b) mock_stat((a),(b))
#define getpid() c.pid
#define geteuid() c.uid
#define getuid() c.uid
#define syscall mock_syscall
#define close mock_close
#define write mock_write
#include "fixture_checks.h"
#include "rootfs_budget.h"

static void expect(int err, int calls)
{
    ++cases;
    int got = br_rootfs_budget();
    if (got != (err ? -1 : 0) || (err && errno != err) ||
        c.calls != calls || c.closes != (calls > 1)) {
        fprintf(stderr, "case %d result=%d errno=%d expected=%d calls=%d closes=%d\n",
                cases, got, errno, err, c.calls, c.closes);
        assert(0);
    }
    if (!err)
        assert(!runtime_rootfs_capacity());
}

int main(void)
{
    reset();
    assert(runtime_rootfs_capacity() == -1 && errno == ENOSPC);
    expect(0, 3);
    assert(c.total == TARGET + 4 * MIB);
    reset(); c.total = TARGET + c.used; expect(0, 0);
    reset(); c.total = TARGET + c.used + 4096; expect(0, 0);
    reset(); c.total = TARGET + c.used - 4096; expect(0, 3);
    reset(); c.memory_kb = VOLUME_BUNDLE_BYTES / 1024 + 1048576; expect(0, 3);
    reset(); c.memory_kb = VOLUME_BUNDLE_BYTES / 1024 + 1048575; expect(ENOMEM, 0);
    reset(); c.total = TARGET + c.used - 512 * MIB; expect(0, 3);
    reset(); c.total = TARGET + c.used - 512 * MIB - 4096; expect(ENOSPC, 0);
    reset(); c.used = 96 * MIB; expect(0, 3);
    reset(); c.used = 96 * MIB + 4096; expect(ENOSPC, 0);
    reset(); c.ramfs = 1; expect(ENODEV, 0);
    reset(); c.zero = 1; expect(ENODEV, 0);
    reset(); c.invalid_fs = 1; expect(ENODEV, 0);
    reset(); c.ro = 1; expect(ENODEV, 0);
    reset(); c.missing = 1; expect(ENOENT, 0);
    reset(); c.duplicate_root = 1; expect(EPERM, 0);
    reset(); c.wrong_mount = 1; expect(EPERM, 0);
    reset(); c.pid = 2; expect(EPERM, 0);
    reset(); c.uid = 2000; expect(EPERM, 0);
    reset(); c.bad_swaps = 1; expect(EPERM, 0);
    reset(); c.swapped_before = 1; expect(EPERM, 0);
    reset(); c.swapped_after = 1; expect(EPERM, 3);
    reset(); c.memory_after = 1; expect(ENOMEM, 3);
    reset(); c.short_write = 1; expect(EIO, 0);
    reset(); c.failed_close = 1; expect(EIO, 3);
    reset(); c.dev_change = 1; expect(EIO, 3);
    reset(); c.mode_change = 1; expect(EIO, 3);
    reset(); c.low_after = 1; expect(EIO, 3);
    reset(); c.no_apply = 1; expect(EIO, 3);
    for (int i = 1; i <= 3; i++) {
        reset(); c.bad_step = i; expect(EACCES, i);
    }
    printf("%d\n", cases);
    return 0;
}
