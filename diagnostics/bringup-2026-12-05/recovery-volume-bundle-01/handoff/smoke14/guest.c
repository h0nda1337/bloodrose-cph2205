/* SPDX-License-Identifier: BSD-2-Clause */
#define _GNU_SOURCE
#include <dirent.h>
#include <errno.h>
#include <fcntl.h>
#include <inttypes.h>
#include <linux/android/binder.h>
#include <poll.h>
#include <signal.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <sys/mount.h>
#include <sys/reboot.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <sys/sysmacros.h>
#include <sys/utsname.h>
#include <sys/wait.h>
#include <time.h>
#include <unistd.h>

#include "../../ram_volumes.h"
#include "../bootstrap.h"
#include "../supervisor.h"

static void mark(const char *stage, int error)
{
    dprintf(STDOUT_FILENO, "BR_SMOKE14 stage=%s errno=%d\n", stage, error);
}

static _Noreturn void stop(const char *stage, int error)
{
    mark(stage, error);
    reboot(RB_POWER_OFF);
    _exit(120);
}

static int guard(void)
{
    return 1;
}

static int virtual_board(void)
{
    static const char expected[] = "linux,dummy-virt";
    char identity[80], cmdline[4096], *iterator;
    int fd = open("/sys/firmware/devicetree/base/compatible", O_RDONLY | O_CLOEXEC | O_NOFOLLOW);
    if (fd < 0)
        return -1;
    ssize_t bytes = read(fd, identity, sizeof(identity));
    close(fd);
    if (bytes != sizeof(expected) || memcmp(identity, expected, sizeof(expected)) ||
        bootstrap_read_small("/proc/cmdline", cmdline, sizeof(cmdline), 0))
        return volume_failure(EPERM);
    int matched = 0;
    for (char *token = strtok_r(cmdline, " \n", &iterator); token; token = strtok_r(NULL, " \n", &iterator)) {
        if (!strncmp(token, "bloodrose.vm=", sizeof("bloodrose.vm=") - 1)) {
            if (strcmp(token, "bloodrose.vm=bootstrap14-smoke"))
                return volume_failure(EPERM);
            ++matched;
        }
    }
    return matched == 1 ? 0 : volume_failure(EPERM);
}

static int expect_line(int fd, const char *line, struct volume_bundle *batch)
{
    for (; *line; ++line) {
        char byte;
        if (volume_io(fd, &byte, 1, 0, batch) != 1 || byte != *line)
            return volume_failure(EBADMSG);
    }
    return 0;
}

static int send_fixture(int fd, size_t index, struct volume_bundle *batch)
{
    const struct volume_pin *pin = &volume_pins[index];
    char path[VOLUME_PATH_MAX], line[160];
    snprintf(path, sizeof(path), "/fixtures/%s.erofs", pin->name);
    snprintf(line, sizeof(line), "BRVOL/1 WANT %zu %s %" PRIu64 " %s\n",
             index, pin->name, pin->size, pin->sha);
    int input = open(path, O_RDONLY | O_CLOEXEC | O_NOFOLLOW);
    struct stat disk;
    if (input < 0)
        return -1;
    int status = fstat(input, &disk) || !S_ISREG(disk.st_mode) || (uint64_t)disk.st_size != pin->size ||
                 expect_line(fd, line, batch);
    uint64_t remain = pin->size;
    char bytes[4096];
    while (!status && remain) {
        size_t length = remain < sizeof(bytes) ? (size_t)remain : sizeof(bytes);
        ssize_t count = read(input, bytes, length);
        if (count <= 0) {
            status = -1;
            break;
        }
        size_t sent = 0;
        while (!status && sent < (size_t)count) {
            ssize_t chunk = volume_io(fd, bytes + sent, (size_t)count - sent, 1, batch);
            if (chunk < 0)
                status = -1;
            else
                sent += (size_t)chunk;
        }
        remain -= (size_t)count;
    }
    return close(input) || status ? -1 : 0;
}

static int fixture_sender(int fd, int64_t end)
{
    struct volume_bundle deadline = {.end = end, .guard = guard};
    char request[160];
    snprintf(request, sizeof(request), "BRVOL/1 READY %s %zu %" PRIu64 "\n",
             VOLUME_BUNDLE_DIGEST, VOLUME_COUNT, VOLUME_BUNDLE_BYTES);
    if (expect_line(fd, request, &deadline))
        return -1;
    for (size_t i = 0; i < VOLUME_COUNT; ++i) {
        if (send_fixture(fd, i, &deadline))
            return -1;
    }
    snprintf(request, sizeof(request), "BRVOL/1 COMMIT %s\n", VOLUME_BUNDLE_DIGEST);
    if (volume_line_send(fd, request, &deadline))
        return -1;
    /* Keep the peer open while the receiver checks that COMMIT had no suffix. */
    return expect_line(fd, "DONE\n", &deadline);
}

static int verify_binder_fixture(void)
{
    struct stat node, linked;
    struct binder_version version = {0};
    if (lstat("/binderlab/binder", &node) || !S_ISCHR(node.st_mode) || node.st_uid != 1000 || node.st_gid != 1000 ||
        (node.st_mode & 07777) != 0660 || symlink("/binderlab/binder", "/dev/binder") ||
        stat("/dev/binder", &linked) || linked.st_rdev != node.st_rdev)
        return volume_failure(EINVAL);
    int fd = open("/dev/binder", O_RDWR | O_CLOEXEC);
    if (fd < 0)
        return -1;
    int status = ioctl(fd, BINDER_VERSION, &version);
    int error = errno;
    close(fd);
    if (status < 0)
        return volume_failure(error);
    return version.protocol_version == BINDER_CURRENT_PROTOCOL_VERSION ? 0 : volume_failure(EINVAL);
}

static int smoke_child(void *argument)
{
    if (bootstrap_prepare(argument)) {
        mark("bootstrap-prepare", errno);
        return 91;
    }
    mark("nested-pid1-rc-readonly-and-binderfs-mounted", 0);
    if (!bootstrap_prepare_labeled_devices(volume_now() + 1000) || errno != EPERM || bootstrap_private_dev(0) ||
        verify_binder_fixture()) {
        mark("private-dev-or-binder-interface", errno);
        return 92;
    }
    mark("binder-version-verified", 0);
    if (bootstrap_verify_crng(volume_now() + 3500)) {
        mark("private-urandom", errno);
        return 93;
    }
    mark("private-urandom-ready", 0);
    if (!bootstrap_android_stub() || errno != ENOSYS || !bootstrap_enforcing(1) || errno != EPERM) {
        mark("android-or-policy-stub", errno);
        return 94;
    }
    mark("android-exec-stub-and-empty-policy", 0);
    return 0;
}

int main(void)
{
    struct utsname system;
    const char prefix[] = "6.6.89-cph2205-lab-";
    if (getpid() != 1 || getuid() || geteuid() || uname(&system) || strcmp(system.machine, "aarch64") ||
        strncmp(system.release, prefix, sizeof(prefix) - 1) || strncmp(system.version, "#14 ", 4))
        return 125;
    const unsigned long flags = MS_NOSUID | MS_NODEV | MS_NOEXEC;
    if (mount("proc", "/proc", "proc", flags, NULL) || mount("sysfs", "/sys", "sysfs", flags, NULL) || virtual_board()) {
        mark("virtual-board-rejected", errno);
        /* No power-control operation until the virtual board and profile are verified. */
        for (;;)
            pause();
    }
    signal(SIGPIPE, SIG_IGN);
    if (mount("tmpfs", "/tmp", "tmpfs", flags, "size=16m,noswap,mode=0700") ||
        mount("tmpfs", "/dev", "tmpfs", MS_NOSUID | MS_NOEXEC, "size=4m,noswap,mode=0755") ||
        bootstrap_verify_disk_inventory())
        stop("ram-only-guest-inventory", errno);
    mark("expected-kernel-and-ram-only-inventory", 0);

    struct volume_bundle batch = {.control = -1, .end = volume_now() + 15000, .guard = guard};
    for (size_t i = 0; i < VOLUME_COUNT; ++i) {
        batch.entries[i].loop = -1;
        batch.entries[i].image = -1;
    }
    int pair[2];
    if (socketpair(AF_UNIX, SOCK_STREAM | SOCK_CLOEXEC | SOCK_NONBLOCK, 0, pair))
        stop("guest-socketpair", errno);
    pid_t sender = fork();
    if (sender < 0)
        stop("guest-fixture-fork", errno);
    if (sender == 0) {
        close(pair[0]);
        _exit(fixture_sender(pair[1], batch.end) ? 1 : 0);
    }
    close(pair[1]);
    char done[] = "DONE\n";
    if (volume_receive_bundle(pair[0], &batch) || volume_line_send(pair[0], done, &batch)) {
        int reason = errno;
        mark(batch.stage, reason);
        volume_cleanup(&batch);
        stop("guest-fixture-batch", reason);
    }
    close(pair[0]);
    const struct timespec wait = {.tv_nsec = 10 * 1000 * 1000};
    int status = 0;
    pid_t finished = 0;
    for (unsigned tries = 0; !finished && tries < 100; ++tries) {
        finished = waitpid(sender, &status, WNOHANG);
        if (!finished)
            nanosleep(&wait, NULL);
    }
    if (finished != sender || status || batch.verified != VOLUME_COUNT || batch.mounted != VOLUME_COUNT) {
        volume_cleanup(&batch);
        stop("guest-fixture-sender", EIO);
    }
    mark("five-fixture-erofs-volumes-mounted", 0);
    struct timespec deadline;
    if (clock_gettime(CLOCK_BOOTTIME, &deadline))
        stop("smoke-clock", errno);
    deadline.tv_sec += 12;
    struct handoff_report child = supervise_android(&deadline, smoke_child, &batch);
    if (child.reason != HANDOFF_EXITED || !child.reaped || child.status) {
        dprintf(STDOUT_FILENO, "BR_SMOKE14 child_reason=%d wait_status=%d reaped=%d\n",
                child.reason, child.status, child.reaped);
        volume_cleanup(&batch);
        stop("nested-smoke-failed", child.problem ? child.problem : EIO);
    }
    if (!volume_cleanup(&batch))
        stop("guest-fixture-cleanup", EIO);
    stop("complete-clean-reap", 0);
}
