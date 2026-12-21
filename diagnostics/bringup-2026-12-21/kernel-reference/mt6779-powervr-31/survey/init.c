/* SPDX-License-Identifier: BSD-2-Clause */
/* Single-use RAM survey. Uses #31g's exact preflight, disk and USB checks. */
#define _GNU_SOURCE
#include <dirent.h>
#include <errno.h>
#include <fcntl.h>
#include <inttypes.h>
#include <linux/magic.h>
#include <poll.h>
#include <signal.h>
#include <stdarg.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <sys/mount.h>
#include <sys/reboot.h>
#include <sys/stat.h>
#include <sys/statfs.h>
#include <sys/syscall.h>
#include <sys/sysmacros.h>
#include <sys/utsname.h>
#include <termios.h>
#include <time.h>
#include <unistd.h>
#include "checks.h"

static char record[4096];
static size_t filled;

__attribute__((format(printf,1,2)))
static int report(const char *fmt, ...)
{
    va_list ap;
    va_start(ap, fmt);
    int n = vsnprintf(record + filled, sizeof(record) - filled, fmt, ap);
    va_end(ap);
    if (n < 0 || (size_t)n >= sizeof(record) - filled)
        return -1;
    filled += (size_t)n;
    return 0;
}

static int verify_file(int fd, off_t size, const char *expected)
{
    char hash[65];
    struct hash256 digest;
    struct stat info;
    unsigned char chunk[4096];
    if (fd < 0 || fstat(fd, &info) || !S_ISREG(info.st_mode) ||
        info.st_uid || info.st_gid || (info.st_mode & 07777) != 0400 ||
        info.st_size != size)
        return -1;
    hash_init(&digest);
    for (off_t off = 0; off < size;) {
        ssize_t n = pread(fd, chunk, sizeof(chunk), off);
        if (n <= 0 || n > size - off)
            return -1;
        hash_update(&digest, chunk, (size_t)n);
        off += n;
    }
    hash_final(&digest, hash);
    return strcmp(expected, hash);
}

static int read_survey(void)
{
    char data[1536];
    int fd = open("/fixtures/br_gpu_survey.ko", O_RDONLY | O_NOFOLLOW | O_CLOEXEC);
    if (verify_file(fd, MODULE_BYTES, MODULE_SHA)) {
        if (fd >= 0)
            close(fd);
        return -1;
    }
    int err = syscall(SYS_finit_module, fd, "", 0) ? errno : 0;
    close(fd);
    if (report("module_errno=%d\n", err))
        return -1;
    if (err)
        return 0;
    if (bootstrap_read_small("/sys/kernel/bloodrose_gpu_survey", data, sizeof(data), 0))
        return report("snapshot_errno=%d\n", errno);
    if (!data[0] || data[strlen(data)-1] != '\n' ||
        strspn(data, "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_-=\n") != strlen(data))
        return -1;
    return report("%s", data);
}

/* Also report sysfs values if a supply is not mapped to the gpufreq consumer. */
static int rail_sysfs(void)
{
    DIR *d = opendir("/sys/class/regulator");
    struct dirent *entry;
    int status = 0;
    if (!d)
        return report("regulator_errno=%d\n", errno);
    while ((entry = readdir(d)) != NULL) {
        char path[160], value[80], rail[48];
        static const char *const fields[] = {"state","microvolts","opmode"};
        const char *name = entry->d_name;
        if (strncmp(name, "regulator.", 10) || strlen(name) > 16 || !name[10] ||
            strspn(name+10, "0123456789") != strlen(name+10))
            continue;
        int n = snprintf(path, sizeof(path), "/sys/class/regulator/%.16s/name", name);
        if (n < 1 || (size_t)n >= sizeof(path) ||
            bootstrap_read_small(path, rail, sizeof(rail), 0))
            continue;
        rail[strcspn(rail,"\n")] = 0;
        if (strcmp(rail,"vgpu11") && strcmp(rail,"vsram_others"))
            continue;
        for (unsigned i = 0; i < sizeof(fields)/sizeof(fields[0]); ++i) {
            n = snprintf(path, sizeof(path), "/sys/class/regulator/%.16s/%s", name, fields[i]);
            if (n < 1 || (size_t)n >= sizeof(path) ||
                bootstrap_read_small(path, value, sizeof(value), 0))
                continue;
            value[strcspn(value,"\n")] = 0;
            if (!value[0] || strspn(value, "0123456789abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ_-") != strlen(value))
                continue;
            if (report("sys_%s_%s=%s\n", rail, fields[i], value))
                status = -1;
        }
    }
    closedir(d);
    return status;
}

static int send_bytes(int fd, const char *p, size_t size)
{
    while (size && phase_guard()) {
        struct pollfd item = {fd, POLLOUT, 0};
        int avail = poll(&item, 1, 200);
        if (!avail || (avail < 0 && errno == EINTR))
            continue;
        if (avail < 0 || !(item.revents & POLLOUT))
            return -1;
        ssize_t n = write(fd, p, size);
        if (n < 0 && (errno == EINTR || errno == EAGAIN))
            continue;
        if (n <= 0)
            return -1;
        size -= (size_t)n;
        p += n;
    }
    return size ? -1 : 0;
}

static int survey(void)
{
    const unsigned long flags = MS_NOSUID | MS_NODEV | MS_NOEXEC;
    if (mount("proc", "/proc", "proc", flags, NULL) ||
        mount("sysfs", "/sys", "sysfs", flags, NULL) ||
        runtime_platform_identity() || physical_boot_init_alias())
        return -1;
    lab_deadline = monotonic_ms();
    if (lab_deadline < 0)
        return -1;
    lab_deadline += 120000; /* Only the recovery transport guard. No Android session. */
    signal(SIGPIPE, SIG_IGN);
    host_preflight_valid = load_host_preflight();
    if (!phase_guard() || bootstrap_verify_disk_inventory() || setup_minimal_dev())
        return -1;
    int fd = physical_open_transport();
    if (fd < 0)
        return -1;
    int rc = -1;
    if (physical_read_transfer_command(fd) || !phase_guard() || bootstrap_verify_disk_inventory())
        goto done;
    if (report("profile=survey31\nmodule_sha256=%s\n", MODULE_SHA) ||
        read_survey() || rail_sysfs() || bootstrap_verify_disk_inventory() || !phase_guard())
        goto done;
    char line[128], hash[65];
    struct hash256 digest;
    hash_init(&digest);
    hash_update(&digest, (const unsigned char *)record, filled);
    hash_final(&digest, hash);
    int n = snprintf(line, sizeof(line), "BRGPU/1 %zu %s\n", filled, hash);
    if (n < 1 || (size_t)n >= sizeof(line) ||
        send_bytes(fd, line, (size_t)n) || send_bytes(fd, record, filled))
        goto done;
    rc = physical_read_finish(fd);
done:
    close(fd);
    return rc;
}

int main(int argc, char **argv)
{
    (void)argv;
    if (argc != 1 || getpid() != 1 || getuid() || geteuid())
        return 125;
    (void)survey();
    reboot(RB_AUTOBOOT);
    for (;;)
        pause();
}
