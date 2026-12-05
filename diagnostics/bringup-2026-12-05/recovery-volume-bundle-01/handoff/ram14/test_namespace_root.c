/* SPDX-License-Identifier: BSD-2-Clause */
#define _GNU_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <sched.h>
#include <stdio.h>
#include <string.h>
#include <sys/stat.h>

#include "namespace_root.h"

int main(int argc, char **argv)
{
    struct stat before, isolated;
    if (argc != 3 || getpid() == 1 || getuid() ||
        (strcmp(argv[1], "chroot") && strcmp(argv[1], "move")) ||
        stat("/proc/self/ns/mnt", &before) || unshare(CLONE_NEWNS) || stat("/proc/self/ns/mnt", &isolated) ||
        isolated.st_ino == before.st_ino || mount(NULL, "/", NULL, MS_PRIVATE | MS_REC, NULL) ||
        mount("bloodrose-native-root", argv[2], "tmpfs", MS_NODEV | MS_NOSUID | MS_NOEXEC, "size=1m,noswap,mode=0700")) {
        perror("isolating native test root");
        return 93;
    }
    if (chdir(argv[2]) || mkdir("proc", 0555)) {
        perror("preparing native root paths");
        return 94;
    }
    const char marker[] = "/bloodrose-namespace-root-marker";
    int proof = open(marker + 1, O_WRONLY | O_CREAT | O_EXCL | O_CLOEXEC, 0400);
    if (proof < 0 || close(proof)) {
        perror("creating canary");
        return 95;
    }
    int move = !strcmp(argv[1], "move");
    if ((move ? install_namespace_root(argv[2]) : chroot(argv[2]) || chdir("/")) ||
        access(marker, F_OK) || mount("proc", "/proc", "proc", MS_NODEV | MS_NOSUID | MS_NOEXEC, NULL)) {
        perror("entering native test root");
        return 96;
    }
    int bootstrap = open("/proc/self/ns/mnt", O_RDONLY | O_CLOEXEC);
    if (bootstrap < 0 || unshare(CLONE_NEWNS) || access(marker, F_OK) || setns(bootstrap, CLONE_NEWNS)) {
        perror("cycling native mount namespace");
        return 97;
    }
    close(bootstrap);
    int visible = access(marker, F_OK) == 0;
    dprintf(STDOUT_FILENO, "mode=%s visible_before_setns=1 visible_after_setns=%d\n", argv[1], visible);
    if (visible != move || (!visible && errno != ENOENT))
        return 98;
    return 0;
}
