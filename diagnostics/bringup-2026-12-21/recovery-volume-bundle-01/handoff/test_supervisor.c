/* SPDX-License-Identifier: BSD-2-Clause */
#define _GNU_SOURCE
#include <fcntl.h>
#include <linux/filter.h>
#include <linux/seccomp.h>
#include <stddef.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/prctl.h>
#include <sys/reboot.h>
#include <sys/stat.h>

#include "supervisor.h"

enum scenario { NORMAL, HANG, NESTED_REBOOT, INVALID_DEADLINE, DENIED_KILL };

struct test_context {
    enum scenario mode;
    char *scratch;
    ino_t namespace_inode;
    int parent_descriptor;
};

static int check_isolated_child(void *argument)
{
    struct test_context *test = argument;
    struct stat current;
    int fd;
    if (getpid() != 1 || getppid() != 0 || stat("/proc/self/ns/pid", &current) ||
        test->namespace_inode == current.st_ino || fcntl(test->parent_descriptor, F_GETFD) != -1 || errno != EBADF ||
        mount("bloodrose-supervisor-test", test->scratch, "tmpfs", MS_NOSUID | MS_NODEV | MS_NOEXEC,
              "mode=0700,size=1m,noswap") || chdir(test->scratch) ||
        (fd = open("child-only", O_WRONLY | O_CREAT | O_EXCL | O_NOFOLLOW, 0600)) < 0)
        return 71;
    close(fd);
    if (dprintf(STDOUT_FILENO, "child_pid=%d private_mount=1 parent_descriptors_closed=1\n", getpid()) < 0)
        return 72;
    if (test->mode == NORMAL)
        return 23;
    if (test->mode == NESTED_REBOOT) {
        /* The exact inode and PID checks above prevent a host reboot. */
        reboot(RB_AUTOBOOT);
        return 73;
    }
    if (test->mode == DENIED_KILL) {
        const struct timespec interval = {.tv_nsec = 400 * 1000 * 1000};
        nanosleep(&interval, NULL);
        return 24;
    }
    pid_t descendant = fork();
    if (descendant < 0)
        return 74;
    if (descendant == 0 && dprintf(STDOUT_FILENO, "descendant_pid=%d\n", getpid()) < 0)
        return 75;
    for (;;)
        pause();
}

static struct timespec after_ms(struct timespec value, int ms)
{
    value.tv_sec += ms / 1000;
    value.tv_nsec += (long)(ms % 1000) * 1000 * 1000;
    if (value.tv_nsec >= 1000 * 1000 * 1000) {
        ++value.tv_sec;
        value.tv_nsec -= 1000 * 1000 * 1000;
    }
    return value;
}

static int run(enum scenario mode, char *scratch)
{
    struct stat ns;
    struct timespec start;
    struct timespec stop;
    if (stat("/proc/self/ns/pid", &ns) || clock_gettime(CLOCK_BOOTTIME, &start))
        return 80;
    int descriptor = open(scratch, O_RDONLY | O_DIRECTORY | O_NOFOLLOW | O_CLOEXEC);
    if (descriptor < 3)
        return 81;
    struct test_context context = {mode, scratch, ns.st_ino, descriptor};
    const int milliseconds[] = {3000, 600, 3000, 0, 100};
    struct timespec deadline = after_ms(start, milliseconds[mode]);
    struct handoff_report report = supervise_android(&deadline, check_isolated_child, &context);
    int isolated = faccessat(descriptor, "child-only", F_OK, 0) < 0 && errno == ENOENT;
    close(descriptor);
    if (clock_gettime(CLOCK_BOOTTIME, &stop))
        return 82;
    long elapsed = (stop.tv_sec - start.tv_sec) * 1000 + (stop.tv_nsec - start.tv_nsec) / 1000000;
    printf("scenario=%d reason=%d errno=%d status=%d reaped=%d outer_mount_unchanged=%d elapsed_ms=%ld\n",
           mode, report.reason, report.problem, report.status, report.reaped, isolated, elapsed);
    if (!isolated)
        return 83;
    if (mode == INVALID_DEADLINE)
        return report.reason != HANDOFF_FAILED || report.problem != ETIMEDOUT || report.reaped;
    if (mode == DENIED_KILL) {
        int code;
        return waitpid(-1, &code, 0) < 0 || !WIFEXITED(code) || WEXITSTATUS(code) != 24 ||
               report.reason != HANDOFF_EXPIRED || report.problem != EPERM || report.reaped || elapsed > 250;
    }
    if (!report.reaped)
        return 84;
    if (mode == NORMAL)
        return report.reason != HANDOFF_EXITED || !WIFEXITED(report.status) || WEXITSTATUS(report.status) != 23;
    if (mode == NESTED_REBOOT)
        return report.reason != HANDOFF_EXITED || !WIFSIGNALED(report.status) || WTERMSIG(report.status) != SIGHUP;
    return report.reason != HANDOFF_EXPIRED || report.problem != ETIMEDOUT || !WIFSIGNALED(report.status) ||
           WTERMSIG(report.status) != SIGKILL || elapsed < 550 || elapsed > 2000;
}

static int test_denied_abort(char *scratch)
{
    /* Inject policy denial only in this disposable test process. */
    pid_t worker = fork();
    if (worker < 0)
        return 87;
    if (worker == 0) {
        struct sock_filter filters[] = {
            BPF_STMT(BPF_LD | BPF_W | BPF_ABS, offsetof(struct seccomp_data, nr)),
            BPF_JUMP(BPF_JMP | BPF_JEQ | BPF_K, SYS_pidfd_send_signal, 0, 1),
            BPF_STMT(BPF_RET | BPF_K, SECCOMP_RET_ERRNO | EPERM),
            BPF_STMT(BPF_RET | BPF_K, SECCOMP_RET_ALLOW),
        };
        struct sock_fprog program = {.len = sizeof(filters) / sizeof(filters[0]), .filter = filters};
        if (prctl(PR_SET_NO_NEW_PRIVS, 1, 0, 0, 0) || prctl(PR_SET_SECCOMP, SECCOMP_MODE_FILTER, &program))
            _exit(88);
        int result = run(DENIED_KILL, scratch);
        fflush(stdout);
        _exit(result);
    }
    int code;
    return waitpid(worker, &code, 0) < 0 || !WIFEXITED(code) || WEXITSTATUS(code);
}

int main(void)
{
    char scratch[] = "/tmp/bloodrose-supervisor.XXXXXX";
    if (getuid() || getpid() == 1 || !mkdtemp(scratch))
        return 85;
    int result = run(NORMAL, scratch) || run(HANG, scratch) || run(NESTED_REBOOT, scratch) ||
                 run(INVALID_DEADLINE, scratch);
    fflush(stdout);
    if (!result)
        result = test_denied_abort(scratch);
    return rmdir(scratch) || result;
}
