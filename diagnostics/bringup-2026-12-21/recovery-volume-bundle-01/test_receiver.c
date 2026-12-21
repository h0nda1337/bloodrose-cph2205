/* SPDX-License-Identifier: BSD-2-Clause */
/* Native WSL harness for the same receiver used by the ARM64 PID 1. */
#define _GNU_SOURCE
#include <dirent.h>
#include <errno.h>
#include <fcntl.h>
#include <inttypes.h>
#include <poll.h>
#include <sched.h>
#include <signal.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <sys/mount.h>
#include <sys/stat.h>
#include <sys/sysmacros.h>
#include <sys/types.h>
#include <time.h>
#include <unistd.h>

#include "ram_volumes.h"

#if defined(BLOODROSE_LAYOUT_TEST) || defined(BLOODROSE_BOOTSTRAP_TEST)
#include "handoff/layout.h"
#include "handoff/supervisor.h"

#ifdef BLOODROSE_BOOTSTRAP_TEST
#include "handoff/bootstrap_test.h"
#define verify_root verify_bootstrap_root
#else
static int verify_root(void *argument)
{
    char root[VOLUME_PATH_MAX];
    struct stat media;
    if (handoff_prepare_layout(argument, root, 0)) {
        perror("binding Android recovery layout");
        return 68;
    }
    if (chroot(root) || chdir("/") || lstat("/product/media/bootanimation.zip", &media) ||
        !S_ISREG(media.st_mode) || media.st_size != 101413651 || access("/system/bin/init", R_OK) ||
        !access("/dev/block", F_OK) || !access("/data", F_OK) || !access("/metadata", F_OK)) {
        perror("checking Android recovery root");
        return 69;
    }
    dprintf(STDOUT_FILENO, "child_pid=%d bindings=%zu init_readable=1 static_media=1 persistent_paths_absent=1\n",
            getpid(), sizeof(handoff_bindings) / sizeof(handoff_bindings[0]));
    return 0;
}
#endif

static int test_layout_transaction(int fd, int64_t end, int (*guard)(void))
{
    struct volume_bundle batch = {.control = -1, .end = end, .guard = guard};
    for (size_t i = 0; i < VOLUME_COUNT; ++i) {
        batch.entries[i].loop = -1;
        batch.entries[i].image = -1;
    }
    int result = volume_receive_bundle(fd, &batch);
    if (!result) {
        struct timespec deadline;
        if (clock_gettime(CLOCK_BOOTTIME, &deadline)) {
            result = -1;
        } else {
            deadline.tv_sec += 5;
            struct handoff_report observed = supervise_android(&deadline, verify_root, &batch);
            result = observed.reason != HANDOFF_EXITED || !observed.reaped || observed.status;
        }
        if (result) {
            batch.stage = "layout";
            errno = EIO;
        }
    }
    int problem = result ? errno : 0;
    int cleaned = volume_cleanup(&batch);
    char line[180];
    snprintf(line, sizeof(line), "BRVOL/1 RESULT ok=%d stage=%s errno=%d verified=%u mounted=%u cleanup=%d\n",
             !result && cleaned, cleaned ? batch.stage : "cleanup", cleaned ? problem : EIO,
             batch.verified, batch.mounted, cleaned);
    return volume_line_send(fd, line, &batch) || result || !cleaned;
}
#endif

static int guard(void)
{
    return 1;
}

static int count_staging(const char *root)
{
    DIR *dir = opendir(root);
    if (!dir)
        return -1;
    int seen = 0;
    struct dirent *entry;
    while ((entry = readdir(dir)))
        if (!strncmp(entry->d_name, "bloodrose-volumes.", sizeof("bloodrose-volumes.") - 1))
            ++seen;
    closedir(dir);
    return seen;
}

int main(int argc, char **argv)
{
#if defined(BLOODROSE_LAYOUT_TEST) || defined(BLOODROSE_BOOTSTRAP_TEST)
    int layout = argc == 4 && !strcmp(argv[3], "layout");
#else
    int layout = 0;
#endif
    if (argc != 3 && !layout)
        return 64;
    int fd = atoi(argv[1]);
    int timeout_ms = atoi(argv[2]);
    int flags = fcntl(fd, F_GETFL);
    struct stat old_ns, new_ns;
    if (timeout_ms < 1 || flags < 0 || fcntl(fd, F_SETFL, flags | O_NONBLOCK) ||
        stat("/proc/self/ns/mnt", &old_ns) || unshare(CLONE_NEWNS) ||
        stat("/proc/self/ns/mnt", &new_ns) || new_ns.st_ino == old_ns.st_ino ||
        mount(NULL, "/", NULL, MS_REC | MS_PRIVATE, NULL) ||
        mount("bloodrose-test-tmp", "/tmp", "tmpfs", MS_NOSUID | MS_NODEV | MS_NOEXEC,
              "size=2m,mode=0700,noswap") ||
        mount("bloodrose-test-dev", "/dev", "tmpfs", MS_NOSUID | MS_NOEXEC,
              "size=2m,mode=0700,noswap")) {
        perror("isolating test mounts");
        return 65;
    }
    signal(SIGPIPE, SIG_IGN);
    int64_t end = volume_now() + timeout_ms;
    struct volume_bundle command = {.end = end, .guard = guard};
    const char expected[] = "EROVOLUMES\n";
    for (size_t i = 0; i < sizeof(expected) - 1; ++i) {
        char input;
        if (volume_io(fd, &input, 1, 0, &command) != 1 || input != expected[i])
            return 66;
    }
    int result;
#if defined(BLOODROSE_LAYOUT_TEST) || defined(BLOODROSE_BOOTSTRAP_TEST)
    if (layout)
        result = test_layout_transaction(fd, end, guard);
    else
#endif
        result = volume_trial(fd, end, guard);
    int tmp = count_staging("/tmp"), dev = count_staging("/dev");
    printf("cleanup_tmp_entries=%d cleanup_dev_entries=%d\n", tmp, dev);
    return tmp || dev ? 67 : result ? 1 : 0;
}
