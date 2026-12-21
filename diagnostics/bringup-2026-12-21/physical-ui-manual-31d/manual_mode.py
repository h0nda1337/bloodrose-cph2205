"""Derive a manual observation supervisor from the exact #31c launcher sources."""
from hashlib import sha256

MAIN = 'handoff/ram14/physical_main.h'
SUP = 'handoff/supervisor.h'
PINS = {
    MAIN:'74d88dce35e6c054451b46ac83963e13f8d321572a482e425e42a6c5e10e4a7a',
    SUP:'d7ce74afbfc131530a4b1d77c6af68aee9eb50127a382a0e36206c25b44c78ad',
}
OBSERVER = 'handoff/ram14/observer.h'
OBSERVER_SHA = 'bf30cdbd888c476240d82dfff171a377cbf7c8586a3e054c490ee8923d3ecf7e'
MARK = b'physical-manual-observation'


def need(condition, why):
    if not condition:
        raise ValueError(why)


def replace(src, old, new):
    need(src.count(old) == 1, 'Missing or ambiguous source sequence')
    return src.replace(old, new)


def cut(src, first, after, new=b''):
    need(src.count(first) == src.count(after) == 1, 'Missing or ambiguous boundary')
    start, stop = src.index(first), src.index(after)
    need(start < stop, 'Invalid range')
    return src[:start] + new + src[stop:]


def manual_sources(control):
    for name, pin in {**PINS, OBSERVER: OBSERVER_SHA}.items():
        need(sha256(control[name]).hexdigest() == pin, 'Unexpected #31c ' + name)
    main = cut(control[MAIN], b'    struct timespec deadline;', b'    if (physical_signal_staged(')
    main = replace(main, b'    struct handoff_report result = supervise_android(&deadline, runtime_android_pid1, &context);',
                   b'    runtime_log("physical-manual-observation", 0);\n'
                   b'    struct handoff_report result = supervise_android(runtime_android_pid1, &context);')
    main = cut(main, b'    brcad_end(result.reason', b'    close(transport);\n    runtime_poweroff(result.reason',
               b'    brcad_end(result.reason == HANDOFF_EXITED ? "exited" : "failed");\n')
    main = cut(main, b'    runtime_poweroff(result.reason', b'"physical-runtime-returned", result.problem);',
               b'    runtime_poweroff(')
    sup = replace(control[SUP], b'#include <sys/timerfd.h>\n', b'')
    sup = replace(sup, b'HANDOFF_EXITED, HANDOFF_EXPIRED', b'HANDOFF_EXITED')
    sup = replace(sup, b'handoff_wait(int task, int timer)', b'handoff_wait(int task)')
    # brcad_wait uses two pollfd entries. Linux poll ignores the negative fd.
    sup = replace(sup, b'{timer, POLLIN, 0}', b'{-1, 0, 0}')
    sup = replace(sup, b'        if (events[1].revents & POLLIN)\n            return 0;\n', b'')
    sup = cut(sup, b'supervise_android(const struct timespec *deadline,', b'int (*child_main)(void *),',
              b'supervise_android(')
    sup = cut(sup, b'    const struct itimerspec absolute', b'    struct clone_args init =',
              b'    int task = -1;\n')
    sup = replace(sup, b'        close(timer);\n        /* The callback', b'        /* The callback')
    sup = replace(sup, b'        close(timer);\n        return report;', b'        return report;')
    sup = cut(sup, b'    int ready = handoff_wait(task, timer);', b'    close(task);', b'''    /* No observation deadline. USB completion only retires diagnostics.
     * The outer PID 1 still handles guest exit and supervision errors. */
    if (handoff_wait(task) > 0) {
        report.reason = HANDOFF_EXITED;
        report.reaped = waitpid(child, &report.status, WNOHANG) == child;
    } else {
        report.problem = errno;
        if (syscall(SYS_pidfd_send_signal, task, SIGKILL, NULL, 0U) < 0 && errno != ESRCH)
            report.problem = errno;
    }
''')
    sup = replace(sup, b'    close(task);\n    close(timer);', b'    close(task);')
    need(all(tok not in main + sup for tok in (
        b'HANDOFF_EXPIRED', b'physical-observation-deadline', b'struct timespec deadline',
        b'deadline.tv_sec', b'timerfd', b'alarm(', b'nanosleep(', b'CLOCK_BOOTTIME')),
        'Unexpected observation timer')
    need(main.count(MARK)==1 and b'lab_deadline += 240000;' in main and
         main.count(b'phase_guard()')==2 and main.count(b'bootstrap_verify_disk_inventory()')==2
         and b'br_handoff16_report(transport);' in main and b'brcad_start(transport);' in main
         and b'brcad_tick(1);' in main and b'runtime_poweroff("physical-runtime-returned"' in main
         and b'CLONE_NEWPID | CLONE_NEWNS | CLONE_PIDFD' in sup and b'SYS_close_range' in sup
         and b'brcad_wait(events)' in sup and b'{-1, 0, 0}' in sup, 'Missing isolation or staging guard')
    need(main.split(b'    if (physical_signal_staged(')[0] ==
         control[MAIN].split(b'    struct timespec deadline;')[0], 'Staging changed')
    return {**control, MAIN:main, SUP:sup}
