#include "bloodrose_private_identity.h"
/* SPDX-License-Identifier: BSD-2-Clause */
/* Local BloodRose derivative of h0nda1337's capture_init.c.
 * Original source SHA-256:
 * 28a0830568f1ed3a0340bc549098fa5959a34d2641cb5f12aa9d0be6cc161329.
 * Retains the proven USB protocol for the previously ported ACK 6.6 kernel.
 * Version 4 adds child timing/rusage instrumentation to the version 3 lab.
 * This local variant adds bounded entropy and child-syscall diagnostics.
 * It repeats the identical linker --help only after nonblocking RNG success.
 * This variant also records bounded hwrng registration sysfs attributes.
 * It runs only linker --help, linker /payload/toybox uname -a, and bpf-probe.
 * None of these fixed commands starts Android init or OEM recovery services.
 */
/* Minimal Linux PID 1 for a private hardware readout. This is NOT UEFI.
 * Uses the selected test kernel's drivers; mounts proc/sys/dev/tmp/configfs only.
 * No block device is opened and no persistent partition is mounted or written.
 */
#define _GNU_SOURCE
#include <dirent.h>
#include <errno.h>
#include <fcntl.h>
#include <inttypes.h>
#include <linux/fb.h>
#include <linux/reboot.h>
#include <poll.h>
#include <signal.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <sys/mman.h>
#include <sys/mount.h>
#include <sys/reboot.h>
#include <sys/random.h>
#include <sys/resource.h>
#include <sys/stat.h>
#include <sys/sysmacros.h>
#include <sys/syscall.h>
#include <sys/utsname.h>
#include <sys/wait.h>
#include <termios.h>
#include <time.h>
#include <unistd.h>

#define GADGET "/config/usb_gadget/oppo_diag"
/* pyserial's Windows USB-parent traversal accepts word characters only. */
#define USB_IDENTITY "OPPOUEFIDIAG"
#define FILE_LIMIT (2 * 1024 * 1024)
#define HOST_PREFLIGHT_LIMIT 4096

static int64_t lab_deadline = -1;
static int host_preflight_valid;
static int host_battery_percent = -1;
static off_t report_base_size = -1;
static int battery(void);

static const char *files[] = {"runtime.dtb", "iomem.txt", "framebuffer.json", "battery.txt",
                              "bloodrose.txt"};

static int64_t monotonic_ms(void)
{
    struct timespec now;
    if (clock_gettime(CLOCK_MONOTONIC, &now))
        return -1;
    return (int64_t)now.tv_sec * 1000 + now.tv_nsec / 1000000;
}

static int lab_active(void)
{
    int64_t now = monotonic_ms();
    return now >= 0 && now < lab_deadline;
}

static void lab_pause(unsigned milliseconds)
{
    int64_t now = monotonic_ms(), remaining;
    struct timespec duration;
    if (now < 0 || now >= lab_deadline)
        return;
    remaining = lab_deadline - now;
    if (remaining < (int64_t)milliseconds)
        milliseconds = (unsigned)remaining;
    duration.tv_sec = milliseconds / 1000;
    duration.tv_nsec = (long)(milliseconds % 1000) * 1000000;
    nanosleep(&duration, NULL);
}

static int phase_guard(void)
{
    int runtime;
    if (!host_preflight_valid || !lab_active())
        return 0;
    runtime = battery();
    /* A real low runtime measurement always overrides the host baseline. */
    return runtime < 0 || runtime >= 20;
}

static int utc_format(const char *value)
{
    const char *pattern = "0000-00-00T00:00:00Z";
    size_t i;
    if (strlen(value) != 20)
        return 0;
    for (i = 0; i < 20; i++) {
        if (pattern[i] == '0') {
            if (value[i] < '0' || value[i] > '9')
                return 0;
        } else if (value[i] != pattern[i])
            return 0;
    }
    return 1;
}

static int load_host_preflight(void)
{
    char text[HOST_PREFLIGHT_LIMIT + 1], *line, *context = NULL;
    struct stat info;
    size_t used = 0, i;
    ssize_t count;
    unsigned fields = 0;
    int fd = open("/host-preflight.txt", O_RDONLY | O_CLOEXEC);
    if (fd < 0)
        return 0;
    if (fstat(fd, &info) || !S_ISREG(info.st_mode) || info.st_size <= 0 ||
        info.st_size > HOST_PREFLIGHT_LIMIT) {
        close(fd);
        return 0;
    }
    while (used < (size_t)info.st_size) {
        count = read(fd, text + used, (size_t)info.st_size - used);
        if (count < 0 && errno == EINTR)
            continue;
        if (count <= 0) {
            close(fd);
            return 0;
        }
        used += (size_t)count;
    }
    close(fd);
    for (i = 0; i < used; i++)
        if (text[i] != '\n' && (text[i] < 32 || text[i] > 126))
            return 0;
    if (!used || text[used - 1] != '\n')
        return 0;
    text[used] = 0;
    line = strtok_r(text, "\n", &context);
    if (!line || strcmp(line, "BLOODROSE_HOST_PREFLIGHT_V1"))
        return 0;
    while ((line = strtok_r(NULL, "\n", &context))) {
        unsigned field;
        if (!strcmp(line, "model=CPH2205"))
            field = 1;
        else if (!strcmp(line, "normal_boot_completed=1"))
            field = 2;
        else if (!strcmp(line, "serial=" BLOODROSE_EXPECTED_SERIAL))
            field = 4;
        else if (!strncmp(line, "battery_percent=", 16)) {
            const char *value = line + 16;
            char *end;
            long level;
            if (!*value)
                return 0;
            for (i = 0; value[i]; i++)
                if (value[i] < '0' || value[i] > '9')
                    return 0;
            errno = 0;
            level = strtol(value, &end, 10);
            if (errno || *end || level < 20 || level > 100)
                return 0;
            host_battery_percent = (int)level;
            field = 8;
        } else if (!strncmp(line, "observed_utc=", 13) && utc_format(line + 13))
            field = 16;
        else
            return 0;
        if (fields & field)
            return 0;
        fields |= field;
    }
    /* Freshness <=120 seconds is enforced by the host before flash, not
     * inferred from the laboratory kernel's clock or substituted as runtime.
     */
    return fields == 31;
}

static int setup_minimal_dev(void)
{
    static const struct { const char *path; unsigned minor; } nodes[] = {
        {"/dev/null", 3}, {"/dev/zero", 5}, {"/dev/random", 8}, {"/dev/urandom", 9}
    };
    unsigned i;
    mkdir("/dev", 0755);
    if (mount("devtmpfs", "/dev", "devtmpfs", MS_NOSUID, NULL)) {
        if (mount("tmpfs", "/dev", "tmpfs", MS_NOSUID, "size=1m,mode=0755"))
            return -1;
        /* Standard Linux memory character-device ABI; no block nodes. */
        for (i = 0; i < sizeof(nodes) / sizeof(nodes[0]); i++)
            if (mknod(nodes[i].path, S_IFCHR | 0600, makedev(1, nodes[i].minor)))
                return -1;
    }
    return 0;
}

/* Append only bounded virtual kernel files to the RAM-only report. */
static void append_kernel_evidence(int out, const char *source)
{
    char buffer[1024];
    size_t remaining = 8192;
    ssize_t count;
    int in = open(source, O_RDONLY | O_CLOEXEC);
    dprintf(out, "\n--- %s ---\n", source);
    if (in < 0) {
        dprintf(out, "unavailable errno=%d\n", errno);
        return;
    }
    while (remaining) {
        size_t wanted = remaining < sizeof(buffer) ? remaining : sizeof(buffer);
        count = read(in, buffer, wanted);
        if (count <= 0)
            break;
        if (write(out, buffer, (size_t)count) != count)
            break;
        remaining -= (size_t)count;
    }
    if (!remaining)
        dprintf(out, "\n[evidence capped at 8192 bytes]\n");
    close(in);
}

/* One read only. Dynamic child proc files are read exclusively by a worker. */
static void append_small_virtual_file(int report, const char *path, size_t limit)
{
    char buffer[2048];
    ssize_t count;
    int fd, saved_errno;
    if (!limit || limit > sizeof(buffer))
        return;
    dprintf(report, "\n--- %s ---\n", path);
    fd = open(path, O_RDONLY | O_CLOEXEC | O_NONBLOCK);
    if (fd < 0) {
        dprintf(report, "unavailable errno=%d\n", errno);
        return;
    }
    errno = 0;
    count = read(fd, buffer, limit);
    saved_errno = count < 0 ? errno : 0;
    close(fd);
    if (count > 0)
        (void)write(report, buffer, (size_t)count);
    dprintf(report, "\n[one_read rc=%zd errno=%d cap=%zu]\n", count, saved_errno, limit);
}

static int entropy_evidence(int report, const char *phase)
{
    unsigned char value;
    long result;
    int saved_errno;
    dprintf(report, "\n--- entropy %s ---\n", phase);
    append_small_virtual_file(report, "/proc/sys/kernel/random/entropy_avail", 64);
    errno = 0;
    result = syscall(SYS_getrandom, &value, 1, GRND_NONBLOCK);
    saved_errno = result < 0 ? errno : 0;
    dprintf(report, "entropy_%s_getrandom_nonblock_rc=%ld\n"
            "entropy_%s_getrandom_nonblock_errno=%d\n"
            "entropy_%s_monotonic_ms=%" PRId64 "\n",
            phase, result, phase, saved_errno, phase, monotonic_ms());
    return result == 1;
}

static void kernel_log_tail(int report)
{
    char buffer[8192];
    long result;
    int saved_errno;
    /* Linux SYSLOG_ACTION_READ_ALL=3: no clear and no READ cursor update. */
    errno = 0;
    result = syscall(SYS_syslog, 3, buffer, sizeof(buffer));
    saved_errno = result < 0 ? errno : 0;
    dprintf(report, "\n--- kernel_log_read_all_tail ---\n"
            "kernel_log_action=3\nkernel_log_limit_bytes=8192\n"
            "kernel_log_rc=%ld\nkernel_log_errno=%d\n", result, saved_errno);
    if (result > 0 && result <= (long)sizeof(buffer))
        (void)write(report, buffer, (size_t)result);
    dprintf(report, "\n--- end kernel_log_read_all_tail ---\n");
}

/* The worker alone may enter a slow proc read. PID1 polls without blocking,
 * kills it after 200 ms within the donor deadline, and never waits for it.
 * A kernel-uninterruptible worker can outlive SIGKILL; report that explicitly
 * and do not consume its partial output. No bounded worker lifetime is claimed.
 */
struct child_sample {
    pid_t pid;
    int attempted, completed, status, kill_attempted;
    int64_t deadline;
};

static void sample_worker_poll(struct child_sample *sample, int report, int stop)
{
    pid_t waited;
    int saved_errno;
    if (sample->pid <= 0)
        return;
    waited = waitpid(sample->pid, &sample->status, WNOHANG);
    if (waited == sample->pid) {
        sample->completed = 1;
        sample->pid = 0;
        return;
    }
    if (waited < 0 && errno != EINTR) {
        dprintf(report, "child_sample_wait_errno=%d\n", errno);
        sample->pid = 0;
        return;
    }
    if (!sample->kill_attempted && (stop || !lab_active() || monotonic_ms() >= sample->deadline)) {
        int result;
        sample->kill_attempted = 1;
        errno = 0;
        result = kill(sample->pid, SIGKILL);
        saved_errno = result < 0 ? errno : 0;
        dprintf(report, "child_sample_parent_kill_result=%d\nchild_sample_parent_kill_errno=%d\n",
                result, saved_errno);
    }
}

static void sample_worker_start(struct child_sample *sample, pid_t donor, int report,
                                int64_t command_deadline)
{
    sample->attempted = 1;
    sample->deadline = monotonic_ms() + 200;
    if (sample->deadline > command_deadline)
        sample->deadline = command_deadline;
    sample->pid = fork();
    if (sample->pid < 0) {
        dprintf(report, "child_sample_fork_errno=%d\n", errno);
        return;
    }
    if (!sample->pid) {
        struct rlimit cpu_limit = {1, 1}, output_limit = {4096, 4096};
        char path[80];
        int out;
        close(report);
        if (setrlimit(RLIMIT_CPU, &cpu_limit) || setrlimit(RLIMIT_FSIZE, &output_limit))
            _exit(125);
        out = open("/tmp/linker-help-child-sample.txt", O_CREAT | O_TRUNC | O_WRONLY | O_CLOEXEC, 0600);
        if (out < 0)
            _exit(125);
        dprintf(out, "child_sample_donor_pid=%jd\nchild_sample_monotonic_ms=%" PRId64 "\n",
                (intmax_t)donor, monotonic_ms());
        snprintf(path, sizeof(path), "/proc/%jd/syscall", (intmax_t)donor);
        append_small_virtual_file(out, path, 512);
        snprintf(path, sizeof(path), "/proc/%jd/stack", (intmax_t)donor);
        append_small_virtual_file(out, path, 2048);
        close(out);
        _exit(0);
    }
    dprintf(report, "child_sample_worker_pid=%jd\n", (intmax_t)sample->pid);
}

static void run_fixed_command(int report, const char *label, char *const arguments[])
{
    pid_t child, waited;
    struct rusage usage = {0};
    int status = 0, attempt, completed = 0;
    int64_t deadline = monotonic_ms();
    int64_t started = deadline, finished;
    int parent_kill_sent = 0;
    struct child_sample sample = {0};
    int sample_enabled = !strcmp(label, "linker_help");
    if (deadline < 0 || !phase_guard()) {
        dprintf(report, "%s_skipped=phase guard or monotonic clock unavailable\n", label);
        return;
    }
    deadline += 5000;
    if (deadline > lab_deadline)
        deadline = lab_deadline;
    child = fork();
    if (child < 0) {
        dprintf(report, "%s_fork_errno=%d\n", label, errno);
        return;
    }
    if (!child) {
        struct rlimit output_limit = {65536, 65536};
        struct rlimit cpu_limit = {2, 2};
        char *const environment[] = {"PATH=/nonexistent", "TMPDIR=/tmp",
            "LD_LIBRARY_PATH=/payload/lib64/bootstrap:/payload/lib64", NULL};
        int input, safe_report;
        if (setrlimit(RLIMIT_FSIZE, &output_limit) || setrlimit(RLIMIT_CPU, &cpu_limit))
            _exit(125);
        /* PID 1 may initially have none of fd 0/1/2 open. Always duplicate
         * from fd >= 3 so dup2 clears CLOEXEC and closing the source cannot
         * accidentally close one of the newly installed standard streams.
         */
        safe_report = fcntl(report, F_DUPFD_CLOEXEC, 3);
        if (safe_report < 0 || dup2(safe_report, STDOUT_FILENO) < 0 ||
            dup2(safe_report, STDERR_FILENO) < 0)
            _exit(125);
        close(safe_report);
        if (report > STDERR_FILENO)
            close(report);
        /* No CLOEXEC: open may itself return STDIN_FILENO, in which case
         * dup2(0, 0) would retain that descriptor's flags across exec.
         */
        input = open("/dev/null", O_RDONLY);
        if (input < 0 || dup2(input, STDIN_FILENO) < 0) {
            dprintf(STDERR_FILENO, "stdin_errno=%d\n", errno);
            _exit(125);
        }
        if (input != STDIN_FILENO)
            close(input);
        execve(arguments[0], arguments, environment);
        dprintf(STDERR_FILENO, "execve_errno=%d\n", errno);
        _exit(127);
    }
    dprintf(report, "%s_child_pid=%jd\n%s_start_monotonic_ms=%" PRId64 "\n",
            label, (intmax_t)child, label, started);
    /* Fixed iteration bound also limits behavior if the monotonic clock fails. */
    for (attempt = 0; attempt < 500; attempt++) {
        int64_t now;
        waited = wait4(child, &status, WNOHANG, &usage);
        if (waited == child) {
            completed = 1;
            break;
        }
        if (waited < 0 && errno != EINTR)
            break;
        now = monotonic_ms();
        if (now < 0 || now >= deadline)
            break;
        if (sample_enabled) {
            sample_worker_poll(&sample, report, 0);
            if (!sample.attempted && now - started >= 1000 && deadline - now >= 200)
                sample_worker_start(&sample, child, report, deadline);
        }
        lab_pause(10);
    }
    if (sample_enabled)
        sample_worker_poll(&sample, report, 1);
    if (!completed) {
        int kill_result, kill_errno;
        dprintf(report, "\n%s_timeout_or_wait_failure=yes\n", label);
        parent_kill_sent = 1;
        errno = 0;
        kill_result = kill(child, SIGKILL);
        kill_errno = kill_result < 0 ? errno : 0;
        dprintf(report, "%s_parent_kill_signal=%d\n"
                "%s_parent_kill_result=%d\n%s_parent_kill_errno=%d\n",
                label, SIGKILL, label, kill_result, label, kill_errno);
        /* Do not let an uninterruptible child block PID 1 indefinitely. */
        for (attempt = 0; attempt < 100; attempt++) {
            waited = wait4(child, &status, WNOHANG, &usage);
            if (waited == child) {
                completed = 1;
                break;
            }
            if (waited < 0 && errno != EINTR)
                break;
            if (!lab_active())
                break;
            lab_pause(10);
        }
    }
    finished = monotonic_ms();
    dprintf(report, "%s_end_monotonic_ms=%" PRId64 "\n%s_duration_ms=%" PRId64 "\n"
            "%s_parent_kill_attempted=%s\n%s_rusage_available=%s\n",
            label, finished, label,
            finished >= started && started >= 0 ? finished - started : (int64_t)-1,
            label, parent_kill_sent ? "yes" : "no", label, completed ? "yes" : "no");
    if (completed)
        dprintf(report, "%s_cpu_user_usec=%" PRId64 "\n%s_cpu_system_usec=%" PRId64 "\n",
                label, (int64_t)usage.ru_utime.tv_sec * 1000000 + usage.ru_utime.tv_usec,
                label, (int64_t)usage.ru_stime.tv_sec * 1000000 + usage.ru_stime.tv_usec);
    if (completed && WIFEXITED(status))
        dprintf(report, "\n%s_exit_status=%d\n", label, WEXITSTATUS(status));
    else if (completed && WIFSIGNALED(status))
        dprintf(report, "\n%s_signal=%d\n", label, WTERMSIG(status));
    else
        dprintf(report, "\n%s_status_unavailable=yes\n", label);
    if (sample_enabled) {
        sample_worker_poll(&sample, report, 1);
        sample_worker_poll(&sample, report, 1);
        dprintf(report, "child_sample_attempted=%s\nchild_sample_reaped=%s\n"
                "child_sample_parent_kill_attempted=%s\n",
                sample.attempted ? "yes" : "no", sample.completed ? "yes" : "no",
                sample.kill_attempted ? "yes" : "no");
        if (sample.completed && WIFEXITED(sample.status) && !WEXITSTATUS(sample.status))
            append_kernel_evidence(report, "/tmp/linker-help-child-sample.txt");
        else if (sample.attempted)
            dprintf(report, "child_sample_output_omitted=incomplete or failed worker; PID1 did not wait\n");
    }
}

static int valid_payload(const char *path)
{
    struct stat info;
    return !lstat(path, &info) && S_ISREG(info.st_mode) && info.st_size > 0 &&
           info.st_size <= 8 * 1024 * 1024;
}

static void clock_rate_evidence(int report)
{
    static const char *const names[] = {
        "infra_i2c0", "infra_apdma", "i2c_sel", "clk26m",
        "mainpll_d2_d8", "mainpll_d2", "mainpll_ck", "mainpll",
        "univpll_d5_d2", "univpll_d5", "univpll", "univ2pll"
    };
    char path[192];
    int rc, saved_errno;

    if (!phase_guard())
        return;
    errno = 0;
    rc = mount("debugfs", "/sys/kernel/debug", "debugfs",
               MS_RDONLY | MS_NOSUID | MS_NODEV | MS_NOEXEC, NULL);
    saved_errno = errno;
    dprintf(report, "\nclock_debugfs_mount_rc=%d\nclock_debugfs_mount_errno=%d\n"
            "clock_debugfs_requested_read_only=yes\nclock_snapshot_monotonic_ms=%lld\n",
            rc, saved_errno, (long long)monotonic_ms());
    if (rc && saved_errno != EBUSY)
        return;
    for (size_t i = 0; i < sizeof(names) / sizeof(*names); ++i) {
        if (!phase_guard())
            return;
        snprintf(path, sizeof(path), "/sys/kernel/debug/clk/%s/clk_rate", names[i]);
        append_small_virtual_file(report, path, 64);
    }
}

static void bloodrose_probe(void)
{
    struct utsname system;
    struct stat info;
    char *const help_arguments[] = {"/payload/linker64", "--help", NULL};
    char *const uname_arguments[] = {"/payload/linker64", "/payload/toybox", "uname", "-a", NULL};
    char *const bpf_arguments[] = {"/payload/bpf-probe", NULL};
    char *const i2c_arguments[] = {"/bin/mt6360-observe-sysfs", NULL};
    int report = open("/tmp/bloodrose.txt", O_CREAT | O_TRUNC | O_WRONLY | O_CLOEXEC, 0600);
    if (report < 0)
        return;
    dprintf(report, "BloodRose RAM probe 4\n"
            "diagnostic_variant=i2c5_clock_rates_and_fixed_pmu_identity\n"
            "instrumentation=wait4_rusage_monotonic_parent_kill\n"
            "mode=explicit_ack66_short_lab\n"
            "session_deadline_seconds_from_pid1_start=60\n"
            "scope=ACK inventory, donor helpers, fixed BPF probe and one I2C5 PMU identity read\n"
            "internal_partitions_opened_by_probe=no\n"
            "android_init_or_oem_services_started=no\n"
            "bootloader_restart2_implemented=yes\n"
            "bootloader_restart2_physical_validation=pending_on_ack66\n"
            "host_preflight_validation=accepted\n"
            "host_preflight_freshness=host_enforced_max120_seconds\n"
            "host_preflight_is_runtime_measurement=no\n"
            "host_coloros_battery_percent=%d\n", host_battery_percent);
    {
        int runtime = battery();
        if (runtime >= 0)
            dprintf(report, "battery_source=runtime_sysfs\nruntime_battery_percent=%d\n", runtime);
        else
            dprintf(report, "battery_source=host_coloros_preflight\nruntime_battery_percent=unavailable\n");
    }
    append_kernel_evidence(report, "/host-preflight.txt");
    if (!uname(&system))
        dprintf(report, "uname=%s %s %s %s\n", system.sysname, system.release,
                system.version, system.machine);
    if (!stat("/dev/urandom", &info))
        dprintf(report, "urandom_character_device=%s\n", S_ISCHR(info.st_mode) ? "yes" : "no");
    else
        dprintf(report, "urandom_stat_errno=%d\n", errno);
    append_kernel_evidence(report, "/proc/version");
    append_kernel_evidence(report, "/proc/filesystems");
    append_kernel_evidence(report, "/proc/cmdline");
    append_small_virtual_file(report, "/sys/class/misc/hw_random/rng_available", 512);
    append_small_virtual_file(report, "/sys/class/misc/hw_random/rng_current", 128);
    append_small_virtual_file(report, "/sys/class/misc/hw_random/rng_quality", 64);
    clock_rate_evidence(report);
    dprintf(report, "\n--- donor /payload/linker64 --help ---\n");
    entropy_evidence(report, "before_linker_help");
    if (valid_payload("/payload/linker64"))
        run_fixed_command(report, "linker_help", help_arguments);
    else
        dprintf(report, "linker_help_skipped=missing or invalid bounded regular payload\n");
    if (entropy_evidence(report, "after_linker_help") && valid_payload("/payload/linker64"))
        run_fixed_command(report, "warm_linker_help", help_arguments);
    else
        dprintf(report, "warm_linker_help_skipped=RNG not ready or invalid payload\n");
    dprintf(report, "\n--- donor /payload/linker64 /payload/toybox uname -a ---\n");
    if (valid_payload("/payload/linker64") && valid_payload("/payload/toybox"))
        run_fixed_command(report, "toybox_uname", uname_arguments);
    else
        dprintf(report, "toybox_uname_skipped=missing or invalid bounded regular payload\n");
    dprintf(report, "\n--- fixed /payload/bpf-probe ---\n");
    if (valid_payload("/payload/bpf-probe"))
        run_fixed_command(report, "bpf_probe", bpf_arguments);
    else
        dprintf(report, "bpf_probe_skipped=missing or invalid bounded regular payload\n");
    dprintf(report, "\n--- fixed I2C5 PMU identity helper ---\n");
    if (valid_payload("/bin/mt6360-observe-sysfs"))
        run_fixed_command(report, "mt6360_observe", i2c_arguments);
    else
        dprintf(report, "mt6360_observe_skipped=missing or invalid bounded regular payload\n");
    kernel_log_tail(report);
    dprintf(report, "probe_complete=yes\n");
    if (!fstat(report, &info))
        report_base_size = info.st_size;
    close(report);
}

static void refresh_read_evidence(void)
{
    int runtime = battery();
    int report = open("/tmp/battery.txt", O_CREAT | O_TRUNC | O_WRONLY | O_CLOEXEC, 0600);
    if (report >= 0) {
        if (runtime >= 0)
            dprintf(report, "%d\n", runtime);
        else
            dprintf(report, "unavailable\n");
        close(report);
    }
    if (report_base_size < 0 || report_base_size > 100 * 1024)
        return;
    report = open("/tmp/bloodrose.txt", O_WRONLY | O_CLOEXEC);
    if (report < 0)
        return;
    /* Replace the last READ's evidence rather than growing on every command. */
    if (!ftruncate(report, report_base_size) && lseek(report, 0, SEEK_END) >= 0) {
        dprintf(report, "\n--- current READ evidence ---\n");
        if (runtime >= 0)
            dprintf(report, "read_runtime_battery_percent=%d\n", runtime);
        else
            dprintf(report, "read_runtime_battery_percent=unavailable\n");
        append_kernel_evidence(report, "/proc/uptime");
    }
    close(report);
}

static int put(const char *path, const char *value)
{
    int fd = open(path, O_WRONLY | O_CLOEXEC);
    size_t length = strlen(value);
    ssize_t result;
    if (fd < 0)
        return -1;
    result = write(fd, value, length);
    close(fd);
    return result == (ssize_t)length ? 0 : -1;
}

static int battery(void)
{
    char text[32], *end;
    long value;
    int fd = open("/sys/class/power_supply/battery/capacity", O_RDONLY | O_CLOEXEC);
    ssize_t count;
    if (fd < 0)
        return -1;
    count = read(fd, text, sizeof(text) - 1);
    close(fd);
    if (count <= 0)
        return -1;
    text[count] = 0;
    errno = 0;
    value = strtol(text, &end, 10);
    while (*end == '\n' || *end == '\r' || *end == ' ')
        end++;
    return errno || end == text || *end || value < 0 || value > 100 ? -1 : (int)value;
}

static int copy_file(const char *source, const char *dest)
{
    char buffer[4096];
    size_t total = 0;
    ssize_t count;
    int in = open(source, O_RDONLY | O_CLOEXEC), out;
    if (in < 0)
        return -1;
    out = open(dest, O_CREAT | O_TRUNC | O_WRONLY | O_CLOEXEC, 0600);
    if (out < 0) {
        close(in);
        return -1;
    }
    while ((count = read(in, buffer, sizeof(buffer))) > 0) {
        total += (size_t)count;
        if (total > FILE_LIMIT || write(out, buffer, count) != count) {
            close(in);
            close(out);
            return -1;
        }
    }
    close(in);
    close(out);
    return count < 0 ? -1 : 0;
}

static int device_node(const char *sysfs, const char *path)
{
    unsigned major_id, minor_id;
    FILE *stream = fopen(sysfs, "r");
    if (!stream)
        return -1;
    if (fscanf(stream, "%u:%u", &major_id, &minor_id) != 2) {
        fclose(stream);
        return -1;
    }
    fclose(stream);
    if (mknod(path, S_IFCHR | 0600, makedev(major_id, minor_id)) && errno != EEXIST)
        return -1;
    return 0;
}

static int framebuffer(void)
{
    struct fb_fix_screeninfo fix = {0};
    struct fb_var_screeninfo var = {0};
    FILE *report;
    int fd;
    uint8_t *mapping;
    uint64_t last;
    unsigned x, y;
    device_node("/sys/class/graphics/fb0/dev", "/dev/fb0");
    fd = open("/dev/fb0", O_RDWR | O_CLOEXEC);
    if (fd < 0 || ioctl(fd, FBIOGET_FSCREENINFO, &fix) ||
        ioctl(fd, FBIOGET_VSCREENINFO, &var)) {
        if (fd >= 0)
            close(fd);
        return -1;
    }
    report = fopen("/tmp/framebuffer.json", "w");
    if (!report) {
        close(fd);
        return -1;
    }
    fprintf(report, "{\"schema_version\":1,\"source\":\"linux-fb-ioctl\","
            "\"physical_base\":\"0x%" PRIx64 "\",\"memory_size\":%u,"
            "\"stride_bytes\":%u,\"width\":%u,\"height\":%u,"
            "\"virtual_width\":%u,\"virtual_height\":%u,"
            "\"xoffset\":%u,\"yoffset\":%u,\"bits_per_pixel\":%u,"
            "\"red\":[%u,%u],\"green\":[%u,%u],\"blue\":[%u,%u],"
            "\"alpha\":[%u,%u]}\n",
            (uint64_t)fix.smem_start, fix.smem_len, fix.line_length,
            var.xres, var.yres, var.xres_virtual, var.yres_virtual,
            var.xoffset, var.yoffset, var.bits_per_pixel,
            var.red.offset, var.red.length, var.green.offset, var.green.length,
            var.blue.offset, var.blue.length, var.transp.offset, var.transp.length);
    fclose(report);
    /* Small green/white status bar through the stock Linux framebuffer driver.
     * This is a Linux diagnostic marker, never evidence of bare-metal UEFI.
     */
    last = ((uint64_t)var.yoffset + 128) * fix.line_length +
           ((uint64_t)var.xoffset + var.xres) * 4;
    if (var.bits_per_pixel == 32 && var.xres >= 64 && var.xres <= 4096 &&
        var.yres >= 128 && var.yoffset <= 16384 && var.xoffset <= 4096 &&
        fix.line_length <= 65536 && fix.line_length % 4 == 0 &&
        fix.line_length >= ((uint64_t)var.xoffset + var.xres) * 4 &&
        var.green.length == 8 && var.green.offset <= 24 &&
        fix.smem_len <= 256 * 1024 * 1024 && last <= fix.smem_len) {
        mapping = mmap(NULL, fix.smem_len, PROT_READ | PROT_WRITE, MAP_SHARED, fd, 0);
        if (mapping != MAP_FAILED) {
            for (y = 80; y < 128; y++) {
                uint32_t *line = (uint32_t *)(mapping + ((uint64_t)var.yoffset + y) *
                                            fix.line_length + (uint64_t)var.xoffset * 4);
                for (x = 0; x < var.xres; x++)
                    line[x] = x < var.xres / 2 ? (0xffU << var.green.offset) : 0xffffffffU;
            }
            msync(mapping, fix.smem_len, MS_SYNC);
            munmap(mapping, fix.smem_len);
        }
    }
    close(fd);
    return 0;
}

static int setup_usb(void)
{
    DIR *dir;
    struct dirent *item;
    char udc[128] = {0};
    mkdir("/config", 0755);
    if (mount("configfs", "/config", "configfs", 0, NULL) && errno != EBUSY)
        return -1;
    mkdir(GADGET, 0755);
    if (put(GADGET "/idVendor", "0x1d6b") || put(GADGET "/idProduct", "0x0104") ||
        put(GADGET "/bDeviceClass", "2"))
        return -1;
    mkdir(GADGET "/strings/0x409", 0755);
    if (put(GADGET "/strings/0x409/serialnumber", USB_IDENTITY) ||
        put(GADGET "/strings/0x409/manufacturer", "OPPO EDK2 research") ||
        put(GADGET "/strings/0x409/product", "Linux hardware readout"))
        return -1;
    mkdir(GADGET "/configs/c.1", 0755);
    mkdir(GADGET "/configs/c.1/strings/0x409", 0755);
    put(GADGET "/configs/c.1/strings/0x409/configuration", "Readout ACM");
    put(GADGET "/configs/c.1/MaxPower", "500");
    if (mkdir(GADGET "/functions/acm.usb0", 0755) && errno != EEXIST)
        return -1;
    if (symlink(GADGET "/functions/acm.usb0", GADGET "/configs/c.1/acm.usb0") && errno != EEXIST)
        return -1;
    dir = opendir("/sys/class/udc");
    if (!dir)
        return -1;
    while ((item = readdir(dir))) {
        if (item->d_name[0] != '.' && strlen(item->d_name) < sizeof(udc)) {
            strcpy(udc, item->d_name);
            break;
        }
    }
    closedir(dir);
    if (!udc[0] || put(GADGET "/UDC", udc))
        return -1;
    put("/sys/class/udc/musb-hdrc/device/cmode", "1");
    return device_node("/sys/class/tty/ttyGS0/dev", "/dev/ttyGS0");
}

static int send_bytes(int fd, const void *data, size_t size, int64_t deadline)
{
    const char *bytes = data;
    while (size) {
        struct pollfd poll_fd = {fd, POLLOUT, 0};
        int64_t now = monotonic_ms(), remaining;
        int ready, timeout;
        ssize_t written;
        size_t chunk = size < 4096 ? size : 4096;
        if (now < 0 || now >= deadline)
            return -1;
        remaining = deadline - now;
        timeout = remaining < 250 ? (int)remaining : 250;
        ready = poll(&poll_fd, 1, timeout);
        if (ready < 0 && errno == EINTR)
            continue;
        if (ready < 0 || (poll_fd.revents & (POLLERR | POLLHUP | POLLNVAL)))
            return -1;
        if (!ready || !(poll_fd.revents & POLLOUT))
            continue;
        written = write(fd, bytes, chunk);
        if (written < 0 && (errno == EINTR || errno == EAGAIN))
            continue;
        if (written <= 0)
            return -1;
        size -= written;
        bytes += written;
    }
    return 0;
}

static int send_snapshot(int fd, int64_t session_deadline)
{
    unsigned i;
    char buffer[4096], path[128], header[160];
    int64_t deadline = monotonic_ms();
    if (deadline < 0)
        return -1;
    deadline += 15000;
    if (deadline > session_deadline)
        deadline = session_deadline;
    if (send_bytes(fd, "OPPO-DIAG/1 BEGIN\n", 18, deadline))
        return -1;
    for (i = 0; i < sizeof(files) / sizeof(files[0]); i++) {
        struct stat info;
        ssize_t count;
        int in, length;
        snprintf(path, sizeof(path), "/tmp/%s", files[i]);
        in = open(path, O_RDONLY | O_CLOEXEC);
        if (in < 0) {
            length = snprintf(header, sizeof(header), "FILE %s 0\n\n", files[i]);
            if (send_bytes(fd, header, (size_t)length, deadline))
                return -1;
            continue;
        }
        if (fstat(in, &info) || info.st_size < 0 || info.st_size > FILE_LIMIT) {
            if (in >= 0)
                close(in);
            return -1;
        }
        length = snprintf(header, sizeof(header), "FILE %s %jd\n", files[i], (intmax_t)info.st_size);
        if (send_bytes(fd, header, (size_t)length, deadline)) {
            close(in);
            return -1;
        }
        while ((count = read(in, buffer, sizeof(buffer))) > 0) {
            if (send_bytes(fd, buffer, (size_t)count, deadline)) {
                close(in);
                return -1;
            }
        }
        close(in);
        if (count < 0 || send_bytes(fd, "\n", 1, deadline))
            return -1;
    }
    return send_bytes(fd, "OPPO-DIAG/1 END\n", 16, deadline);
}

int main(void)
{
    struct termios term;
    char command[32] = {0};
    size_t used = 0;
    int64_t deadline;
    int fd = -1, i, return_bootloader = 0;
    /* An accidental host invocation must never mount, reconfigure USB or reboot. */
    if (getpid() != 1) {
        fprintf(stderr, "capture-init requires Linux PID 1; no operation performed\n");
        return 2;
    }
    lab_deadline = monotonic_ms();
    if (lab_deadline < 0)
        goto return_android;
    lab_deadline += 60000;
    signal(SIGCHLD, SIG_DFL);
    if (setup_minimal_dev())
        goto return_android;
    mkdir("/proc", 0755);
    mkdir("/sys", 0755);
    mkdir("/tmp", 0700);
    mount("proc", "/proc", "proc", MS_NOSUID | MS_NODEV, NULL);
    mount("sysfs", "/sys", "sysfs", MS_NOSUID | MS_NODEV, NULL);
    mount("tmpfs", "/tmp", "tmpfs", MS_NOSUID | MS_NODEV, "size=16m,mode=0700");
    host_preflight_valid = load_host_preflight();
    if (!phase_guard())
        goto return_android;
    copy_file("/sys/firmware/fdt", "/tmp/runtime.dtb");
    copy_file("/proc/iomem", "/tmp/iomem.txt");
    framebuffer();
    bloodrose_probe();
    refresh_read_evidence();
    for (i = 0; i < 20; i++) {
        if (!phase_guard())
            goto return_android;
        if (!setup_usb())
            break;
        lab_pause(1000);
    }
    fd = open("/dev/ttyGS0", O_RDWR | O_NOCTTY | O_NONBLOCK | O_CLOEXEC);
    if (fd < 0)
        goto return_android;
    if (!tcgetattr(fd, &term)) {
        cfmakeraw(&term);
        cfsetispeed(&term, B115200);
        cfsetospeed(&term, B115200);
        term.c_cflag |= CLOCAL | CREAD;
        tcsetattr(fd, TCSANOW, &term);
    }
    if (!phase_guard())
        goto return_android;
    deadline = lab_deadline;
    while (phase_guard()) {
        struct pollfd poll_fd = {fd, POLLIN, 0};
        char value;
        int ready = poll(&poll_fd, 1, 250);
        if (ready < 0 && errno == EINTR)
            continue;
        if (ready < 0 || (poll_fd.revents & (POLLERR | POLLNVAL)))
            break;
        /* A CDC gadget may report HUP before Windows opens its COM port.
         * Keep the bounded command window available for that initial attach.
         * The active snapshot sender treats a HUP as an immediate failure.
         */
        if ((poll_fd.revents & POLLHUP) && !(poll_fd.revents & POLLIN)) {
            lab_pause(50);
            continue;
        }
        if (!ready || !(poll_fd.revents & POLLIN) || read(fd, &value, 1) != 1)
            continue;
        if (value == '\n') {
            command[used] = 0;
            if (!strcmp(command, "READ") && phase_guard()) {
                refresh_read_evidence();
                if (send_snapshot(fd, deadline))
                    break;
            }
            else if (!strcmp(command, "REBOOT") && phase_guard())
                break;
            else if (!strcmp(command, "BOOTLOADER") && phase_guard()) {
                return_bootloader = 1;
                break;
            }
            used = 0;
        } else if (used < sizeof(command) - 1 && value != '\r') {
            command[used++] = value;
        }
    }
return_android:
    if (fd >= 0)
        close(fd);
    sync();
    /* Linux restart2 API with one fixed mode string; no partition/BCB writes.
     * The syscall is documented in this OPPO kernel's kernel/reboot.c.
     * Actual return to bootloader from this diagnostic remains unverified.
     * If the syscall returns rather than restarting, retain the normal fallback.
     */
    if (return_bootloader)
        syscall(SYS_reboot, LINUX_REBOOT_MAGIC1, LINUX_REBOOT_MAGIC2,
                LINUX_REBOOT_CMD_RESTART2, "bootloader");
    reboot(RB_AUTOBOOT);
    for (;;)
        pause();
}
