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
#include <sys/timerfd.h>
#include <sys/wait.h>
#include <time.h>
#include <unistd.h>

enum handoff_reason { HANDOFF_FAILED, HANDOFF_EXITED, HANDOFF_EXPIRED };

struct handoff_report {
    enum handoff_reason reason;
    int problem;
    int status;
    int reaped;
};

static int handoff_wait(int task, int timer)
{
    struct pollfd events[] = {{task, POLLIN, 0}, {timer, POLLIN, 0}};
    for (;;) {
        int count = poll(events, 2, -1);
        if (count < 0 && errno == EINTR)
            continue;
        if (count < 0)
            return -1;
        if (events[1].revents & POLLIN)
            return 0;
        if (events[0].revents & POLLIN)
            return 1;
        errno = EIO;
        return -1;
    }
}

static struct handoff_report supervise_android(const struct timespec *deadline,
                                                int (*child_main)(void *), void *context)
{
    struct handoff_report report = {.reason = HANDOFF_FAILED};
    const struct itimerspec absolute = {.it_value = *deadline};
    const struct itimerspec cleanup_limit = {.it_value = {.tv_sec = 1}};
    struct timespec now;
    int task = -1;
    if (clock_gettime(CLOCK_BOOTTIME, &now)) {
        report.problem = errno;
        return report;
    }
    if (deadline->tv_sec < now.tv_sec || (deadline->tv_sec == now.tv_sec && deadline->tv_nsec <= now.tv_nsec)) {
        report.problem = ETIMEDOUT;
        return report;
    }
    int timer = timerfd_create(CLOCK_BOOTTIME, TFD_CLOEXEC | TFD_NONBLOCK);
    if (timer < 0) {
        report.problem = errno;
        return report;
    }
    if (timerfd_settime(timer, TFD_TIMER_ABSTIME, &absolute, NULL)) {
        report.problem = errno;
        close(timer);
        return report;
    }
    struct clone_args init = {
        .flags = CLONE_NEWPID | CLONE_NEWNS | CLONE_PIDFD,
        .pidfd = (uint64_t)(uintptr_t)&task,
        .exit_signal = SIGCHLD,
    };
    pid_t child = (pid_t)syscall(SYS_clone3, &init, sizeof(init));
    if (child == 0) {
        close(timer);
        /* The callback receives no parent staging, USB or watchdog descriptors. */
        if (getpid() != 1 || getppid() != 0 || mount(NULL, "/", NULL, MS_REC | MS_PRIVATE, NULL) ||
            syscall(SYS_close_range, 3U, ~0U, 0U))
            _exit(125);
        _exit(child_main(context));
    }
    if (child < 0) {
        report.problem = errno;
        close(timer);
        return report;
    }
    int ready = handoff_wait(task, timer);
    if (ready > 0) {
        report.reason = HANDOFF_EXITED;
    } else {
        report.reason = ready == 0 ? HANDOFF_EXPIRED : HANDOFF_FAILED;
        report.problem = ready == 0 ? ETIMEDOUT : errno;
        /* SELinux or a driver can prevent aborting the child. The caller still
         * retains the outer PID 1 and can request a normal device reboot. */
        if (syscall(SYS_pidfd_send_signal, task, SIGKILL, NULL, 0U) < 0 && errno != ESRCH) {
            report.problem = errno;
        } else if (!timerfd_settime(timer, 0, &cleanup_limit, NULL)) {
            ready = handoff_wait(task, timer);
        }
    }
    if (ready > 0)
        report.reaped = waitpid(child, &report.status, WNOHANG) == child;
    close(task);
    close(timer);
    return report;
}

#endif
