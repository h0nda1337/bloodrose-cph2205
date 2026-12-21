/* SPDX-License-Identifier: BSD-2-Clause */
#ifndef BLOODROSE_HANDOFF_SUPERVISOR_H
#define BLOODROSE_HANDOFF_SUPERVISOR_H

#include <errno.h>
#include <linux/sched.h>
#include <poll.h>
#include <signal.h>
#include <stdint.h>
#include <sys/mount.h>
#include <sys/syscall.h>
#include <sys/wait.h>
#include <time.h>
#include <unistd.h>
#include "ram14/observer.h"

enum handoff_reason { HANDOFF_FAILED, HANDOFF_EXITED };

struct handoff_report {
    enum handoff_reason reason;
    int problem;
    int status;
    int reaped;
};

static int handoff_wait(int task)
{
    struct pollfd events[] = {{task, POLLIN, 0}, {-1, 0, 0}};
    for (;;) {
        int count = brcad_wait(events);
        if (count < 0 && errno == EINTR)
            continue;
        if (count < 0)
            return -1;
        if (events[0].revents & POLLIN)
            return 1;
        errno = EIO;
        return -1;
    }
}

static struct handoff_report supervise_android(int (*child_main)(void *), void *context)
{
    struct handoff_report report = {.reason = HANDOFF_FAILED};
    int task = -1;
    struct clone_args init = {
        .flags = CLONE_NEWPID | CLONE_NEWNS | CLONE_PIDFD,
        .pidfd = (uint64_t)(uintptr_t)&task,
        .exit_signal = SIGCHLD,
    };
    pid_t child = (pid_t)syscall(SYS_clone3, &init, sizeof(init));
    if (child == 0) {
        /* The callback receives no parent staging, USB or watchdog descriptors. */
        if (getpid() != 1 || getppid() != 0 || mount(NULL, "/", NULL, MS_REC | MS_PRIVATE, NULL) ||
            syscall(SYS_close_range, 3U, ~0U, 0U))
            _exit(125);
        _exit(child_main(context));
    }
    if (child < 0) {
        report.problem = errno;
        return report;
    }
    /* No observation deadline. USB completion only retires diagnostics.
     * The outer PID 1 still handles guest exit and supervision errors. */
    if (handoff_wait(task) > 0) {
        report.reason = HANDOFF_EXITED;
        report.reaped = waitpid(child, &report.status, WNOHANG) == child;
    } else {
        report.problem = errno;
        if (syscall(SYS_pidfd_send_signal, task, SIGKILL, NULL, 0U) < 0 && errno != ESRCH)
            report.problem = errno;
    }
    close(task);
    return report;
}

#endif
