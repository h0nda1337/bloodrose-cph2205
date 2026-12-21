/* SPDX-License-Identifier: BSD-2-Clause */
#ifndef BR_CADENCE_OBSERVER_H
#define BR_CADENCE_OBSERVER_H
#include <errno.h>
#include <fcntl.h>
#include <inttypes.h>
#include <linux/magic.h>
#include <poll.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <sys/mount.h>
#include <sys/stat.h>
#include <sys/statfs.h>
#include <sys/xattr.h>
#include <time.h>
#include <unistd.h>

#define BRCAD_CAP 128
static struct {
    int usb, attr, policy, stopped, authorized;
    unsigned emitted;
    uint64_t barrier, last[BRCAD_CAP];
} brcad = {.usb = -1, .attr = -1, .policy = -1};

static uint64_t brcad_now(void)
{
    struct timespec t;
    return clock_gettime(CLOCK_MONOTONIC, &t) ? 0 : (uint64_t)t.tv_sec * 1000000000ULL + t.tv_nsec;
}

static int brcad_decimal(const char **cursor, uint64_t *result)
{
    const char *s = *cursor;
    uint64_t n = 0;
    if (*s < '0' || *s > '9' || (*s == '0' && s[1] >= '0' && s[1] <= '9')) return -1;
    do {
        unsigned digit = (unsigned)(*s - '0');
        if (n > (UINT64_MAX - digit) / 10) return -1;
        n = n * 10 + digit;
        ++s;
    } while (*s >= '0' && *s <= '9');
    *cursor = s;
    *result = n;
    return 0;
}

static int brcad_parse(const char *s, uint64_t values[BRCAD_CAP], unsigned *count)
{
    uint64_t n;
    if (brcad_decimal(&s, &n) || n > BRCAD_CAP) return -1;
    for (unsigned i = 0; i < n; ++i) {
        if (*s++ != ' ' || brcad_decimal(&s, &values[i]) || !values[i] || (i && values[i] <= values[i-1]))
            return -1;
    }
    if (strcmp(s, "\n")) return -1;
    *count = (unsigned)n;
    return 0;
}

/* A partial tty write can be resumed. A stalled/disconnected host adds at
 * most 20 ms per call; it never postpones the original supervisor deadline. */
static int brcad_send(const char *line)
{
    const uint64_t deadline = brcad_now() + 20000000;
    size_t len = strlen(line), pos = 0;
    while (pos < len && brcad.usb >= 0) {
        uint64_t now = brcad_now();
        if (!now || now >= deadline) break;
        ssize_t n = write(brcad.usb, line + pos, len - pos);
        if (n > 0) { pos += (size_t)n; continue; }
        if (n < 0 && errno == EINTR) continue;
        if (n < 0 && (errno == EAGAIN || errno == EWOULDBLOCK)) {
            struct pollfd tty = {brcad.usb, POLLOUT, 0};
            int ms = (int)((deadline - now + 999999) / 1000000);
            if (poll(&tty, 1, ms) >= 0 || errno == EINTR) continue;
        }
        break;
    }
    if (pos == len) return 0;
    brcad.usb = -1;
    return -1;
}

static void brcad_end(const char *reason)
{
    if (brcad.stopped) return;
    char end[100];
    snprintf(end, sizeof(end), "BRCAD/1 END reason=%s count=%u\n", reason, brcad.emitted);
    (void)brcad_send(end);
    if (brcad.attr >= 0) close(brcad.attr);
    if (brcad.policy >= 0) close(brcad.policy);
    brcad.stopped = 1;
}

static int brcad_fds(void)
{
    struct stat st;
    struct statfs fs;
    brcad.attr = open("/sys/kernel/bloodrose_recovery_cadence", O_RDONLY | O_CLOEXEC | O_NOFOLLOW);
    if (brcad.attr < 0 || fstatfs(brcad.attr, &fs) || fs.f_type != SYSFS_MAGIC || fstat(brcad.attr, &st) ||
        !S_ISREG(st.st_mode) || (st.st_mode & 07777) != 0400 || st.st_uid || st.st_gid) return -1;
    /* Only the nested namespace mounts selinuxfs during Android bootstrap.
     * Obtain an independent read-only status fd and detach our temporary
     * mount, using the same per-mount flags as Android before it starts. */
    const char *folder = "/tmp/brcad-selinux";
    if (mkdir(folder, 0700)) return -1;
    if (mount("selinuxfs", folder, "selinuxfs", MS_NOSUID | MS_NODEV | MS_NOEXEC, NULL)) {
        (void)rmdir(folder);
        return -1;
    }
    brcad.policy = open("/tmp/brcad-selinux/status", O_RDONLY | O_CLOEXEC | O_NOFOLLOW);
    int detached = umount2(folder, MNT_DETACH);
    int removed = rmdir(folder);
    return brcad.policy < 0 || detached || removed || fstatfs(brcad.policy, &fs) || fs.f_type != SELINUX_MAGIC ? -1 : 0;
}

static void brcad_start(int usb)
{
    brcad.usb = usb;
    if (brcad_send("BRCAD/1 BEGIN cap=128 clock=monotonic event=simpledrm_blit_complete\n") ||
        brcad_fds()) brcad_end("setup");
}

static void brcad_tick(int final)
{
    if (brcad.stopped) return;
    uint32_t status[5];
    if (pread(brcad.policy, status, sizeof(status), 0) != sizeof(status) || status[0] != 1 ||
        status[4] > 1) { brcad_end("policy-status"); return; }
    if (status[1] & 1) return;
    if (status[2] != 1) { brcad_end("enforcing"); return; }
    if (!status[3]) return;
    if (!brcad.authorized) {
        static const char label[] = "u:object_r:bloodrose_recovery_cadence:s0";
        char context[sizeof(label) + 1];
        ssize_t len = fgetxattr(brcad.attr, "security.selinux", context, sizeof(context));
        if (len != sizeof(label) || memcmp(context, label, sizeof(label))) { brcad_end("label"); return; }
        brcad.barrier = brcad_now();
        if (!brcad.barrier) { brcad_end("clock"); return; }
        char ready[90];
        snprintf(ready, sizeof(ready), "BRCAD/1 ENFORCING from_ns=%" PRIu64 "\n", brcad.barrier);
        if (brcad_send(ready)) { brcad_end("usb"); return; }
        brcad.authorized = 1;
    }
    char buf[3072];
    ssize_t n = pread(brcad.attr, buf, sizeof(buf)-1, 0);
    if (n < 2 || n >= (ssize_t)sizeof(buf)-1 || memchr(buf, 0, (size_t)n)) { brcad_end("read"); return; }
    buf[n] = 0;
    uint64_t samples[BRCAD_CAP];
    unsigned count;
    if (brcad_parse(buf, samples, &count)) { brcad_end("format"); return; }
    if (count < brcad.emitted || memcmp(samples, brcad.last, brcad.emitted*sizeof(samples[0]))) {
        brcad_end("sequence"); return;
    }
    if (count > brcad.emitted && (final || count == BRCAD_CAP || count >= brcad.emitted + 8)) {
        /* Each sample is transmitted once, with the first index so missing
         * batches are detectable. One tty write per batch on the usual path. */
        size_t pos = (size_t)snprintf(buf, sizeof(buf), "BRCAD/1 S %u", brcad.emitted);
        for (unsigned i = brcad.emitted; i < count; ++i)
            pos += (size_t)snprintf(buf + pos, sizeof(buf)-pos, " %" PRIu64, samples[i]);
        buf[pos++] = '\n'; buf[pos] = 0;
        if (brcad_send(buf)) { brcad_end("usb"); return; }
        memcpy(brcad.last, samples, count*sizeof(samples[0]));
        brcad.emitted = count;
    }
    if (count == BRCAD_CAP) brcad_end("full");
}

static int brcad_wait(struct pollfd events[2])
{
    for (;;) {
        int rc = poll(events, 2, brcad.stopped ? -1 : 500);
        if (rc) return rc;
        brcad_tick(0);
    }
}
#endif
