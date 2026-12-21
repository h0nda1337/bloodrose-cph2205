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
static int brcad_send_until(const char *line, uint64_t deadline)
{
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

static int brcad_send(const char *line)
{
    return brcad_send_until(line, brcad_now() + 20000000);
}

/* SPDX-License-Identifier: BSD-2-Clause */
/* SPDX-License-Identifier: BSD-2-Clause OR GPL-2.0-only */
#ifndef BLOODROSE_PHASE_RECORD_H
#define BLOODROSE_PHASE_RECORD_H
#include <linux/types.h>

/* The #18 decimal snapshot is at most 2692 bytes. A second, explicit
 * pread fits in the same 4 KiB attribute. All fields are little endian. */
#if __BYTE_ORDER__ != __ORDER_LITTLE_ENDIAN__
#error The BloodRose diagnostic requires a little-endian target
#endif
#define BR_PHASE_OFFSET 3072
#define BR_PHASE_MAX 128
#define BR_PHASE_MAGIC 0x31504242U
struct br_phase_report {
	__u32 magic;
	__u32 count;
	__u64 last_completion;
	__u32 low[BR_PHASE_MAX];
	__u16 high[BR_PHASE_MAX];
	__u8 clips[BR_PHASE_MAX];
};
#endif


/* Append one record after the original BRCAD/1 END. A legacy collector
 * stops at END. The extension only uses the already-authorized fd. */
/* SPDX-License-Identifier: BSD-2-Clause */
/* SPDX-License-Identifier: BSD-2-Clause OR GPL-2.0-only */
#ifndef BLOODROSE_MOVIE_RECORD_H
#define BLOODROSE_MOVIE_RECORD_H
#include <linux/types.h>

#define BR_MOVIE_OFFSET 2816
#define BR_MOVIE_MAX 128
#define BR_MOVIE_MAGIC 0x314d5242U
struct br_movie_report {
	__u32 magic;
	__u32 count;
	__u64 last_completion;
	/* 0 unknown, 1..102 sorted content table, 103 all sampled RGB black. */
	__u8 tags[BR_MOVIE_MAX];
};
#endif


_Static_assert(BR_MOVIE_OFFSET >= 4 + 21 * BR_MOVIE_MAX &&
               BR_MOVIE_OFFSET + sizeof(struct br_movie_report) <= BR_PHASE_OFFSET,
               "Movie snapshot must not overlap either cadence format");
_Static_assert(BR_MOVIE_MAX == BR_PHASE_MAX && sizeof(struct br_movie_report) == 144 &&
               BR_MOVIE_OFFSET == 2816 && BR_MOVIE_MAGIC == 0x314d5242U, "Movie ABI mismatch");

/* SPDX-License-Identifier: BSD-2-Clause */
#include <stddef.h>
/* SPDX-License-Identifier: BSD-2-Clause OR GPL-2.0-only */
#ifndef BLOODROSE_CPU_RECORD_H
#define BLOODROSE_CPU_RECORD_H
#include <linux/types.h>

/* Little endian. One whole snapshot on the second 4 KiB page. */
#define BR_CPU_MAGIC  0x31504342U
#define BR_CPU_OFFSET 4096
#define BR_CPU_MAX    128
#define BR_CPU_HOTPLUG  1U
#define BR_CPU_TOPOLOGY 2U
#define BR_CPU_EMPTY    4U
#define BR_CPU_CLOCK    8U
#define BR_CPU_OVERLAP 16U

struct br_cpu_row {
	__u64 start_ns;
	__u32 online;
	__u32 runnable;
	__u32 span_ns;
	__u8 core;
	__u8 issues;
	__u16 reserved;
};

struct br_cpu_report {
	__u32 magic;
	__u32 count;
	__u64 last_completion;
	struct br_cpu_row rows[BR_CPU_MAX];
};
#endif


#define BR_CPU_USED 22U
#define BR_CPU_HEAD 16U
#define BR_CPU_DATA (BR_CPU_HEAD + BR_CPU_MAX * BR_CPU_USED)
#define BR_CPU_WIRE 3840U
_Static_assert(BR_CPU_MAGIC == 0x31504342U && BR_CPU_MAX == BRCAD_CAP &&
               BR_CPU_OFFSET == 4096 && BR_PHASE_OFFSET + sizeof(struct br_phase_report) <= BR_CPU_OFFSET,
               "CPU offset, count or version changed");
_Static_assert(sizeof(struct br_cpu_report) == 3088 && sizeof(struct br_cpu_row) == 24 &&
               offsetof(struct br_cpu_report, rows) == BR_CPU_HEAD &&
               offsetof(struct br_cpu_row, reserved) == BR_CPU_USED, "CPU snapshot ABI changed");
_Static_assert(4 * ((BR_CPU_DATA + 2) / 3) + 48 <= BR_CPU_WIRE, "CPU record must fit one line");

/* The #21 path already checked the sysfs fd, its owner and its context.
 * Recheck policy and label on the same descriptors before and after the
 * extra read. Never mount, reopen, or fall back to another data source. */
static int br_cpu_permitted(uint32_t status[5])
{
    static const char label[] = "u:object_r:bloodrose_recovery_cadence:s0";
    char value[sizeof(label) + 1];
    return brcad.authorized && !brcad.stopped && brcad.attr >= 0 && brcad.policy >= 0 &&
           pread(brcad.policy, status, 20, 0) == 20 && status[0] == 1 && !(status[1] & 1) &&
           status[2] == 1 && status[3] && status[4] <= 1 &&
           fgetxattr(brcad.attr, "security.selinux", value, sizeof(value)) == (ssize_t)sizeof(label) &&
           !memcmp(value, label, sizeof(label));
}

#define BR_TCH_OFFSET 2720
#define BR_TCH_WORDS 16
#define BR_TCH_MAGIC 0x42525431U
#define BR_TCH_AFTER_NS UINT64_C(150000000000)
_Static_assert(BR_TCH_WORDS * sizeof(uint32_t) == 64 &&
               4 + BRCAD_CAP * 21 <= BR_TCH_OFFSET &&
               BR_TCH_OFFSET + 64 <= BR_MOVIE_OFFSET, "Touch record overlaps cadence or movie");

/* SPDX-License-Identifier: BSD-2-Clause */
#define BR_INPUT_OFFSET 2784
#define BR_INPUT_WORDS 8
#define BR_INPUT_MAGIC UINT32_C(0x42524931)
_Static_assert(BR_TCH_OFFSET + 64 <= BR_INPUT_OFFSET &&
               BR_INPUT_OFFSET + BR_INPUT_WORDS * 4 <= BR_MOVIE_OFFSET, "Input report sizing");

static void br_input_send(uint64_t deadline)
{
    uint32_t before[5], after[5], words[BR_INPUT_WORDS];
    char line[128] = "BRINPUT/2";
    size_t pos = sizeof("BRINPUT/2") - 1;
    if (brcad.usb < 0 || brcad_now() >= deadline || !br_cpu_permitted(before))
        return;
    ssize_t n = pread(brcad.attr, words, sizeof(words), BR_INPUT_OFFSET);
    if (!br_cpu_permitted(after) || memcmp(before, after, sizeof(before)))
        return;
    if (n != (ssize_t)sizeof(words) || words[0] != BR_INPUT_MAGIC ||
        words[3] > 511 || words[1] & 0x70000000u || words[2] & 0x70000000u ||
        (words[1] && !(words[1] & 0x80000000u)) || (words[2] && !(words[2] & 0x80000000u))) {
        (void)brcad_send_until("BRINPUT/2 unavailable\n", deadline);
        return;
    }
    for (unsigned i = 0; i < BR_INPUT_WORDS; ++i) {
        int nbytes = snprintf(line + pos, sizeof(line) - pos, " %" PRIu32, words[i]);
        if (nbytes <= 0 || pos + (size_t)nbytes + 2 > sizeof(line)) return;
        pos += (size_t)nbytes;
    }
    line[pos++] = '\n';
    line[pos] = 0;
    (void)brcad_send_until(line, deadline);
}

/* SPDX-License-Identifier: BSD-2-Clause */
/* The upper limit applies exclusively to the finite diagnostic, never to Android.
 * Keep the original period for counting touches, wait for B if not yet latched.
 * Permission checks and the kernel input record are identical to br_input_send. */
#define BR_SCREEN_REPORT_NS UINT64_C(360000000000)
static int br_screen_sampled(void)
{
    uint32_t before[5], after[5], words[BR_INPUT_WORDS];
    if (brcad.usb < 0 || !br_cpu_permitted(before))
        return 0;
    ssize_t n = pread(brcad.attr, words, sizeof(words), BR_INPUT_OFFSET);
    return br_cpu_permitted(after) && !memcmp(before, after, sizeof(before)) &&
           n == (ssize_t)sizeof(words) && words[0] == BR_INPUT_MAGIC &&
           (words[2] >> 28) == 8;
}

static int br_screen_finish(int final, uint64_t now)
{
    if (final || now < brcad.barrier) return 1;
    uint64_t elapsed = now - brcad.barrier;
    return elapsed >= BR_SCREEN_REPORT_NS ||
           (elapsed >= BR_TCH_AFTER_NS && br_screen_sampled());
}

static void br_tch_send(uint64_t deadline)
{
    uint32_t before[5], after[5], snapshot[BR_TCH_WORDS];
    char line[192] = "BRTCH/2";
    size_t used = sizeof("BRTCH/2") - 1;
    if (!brcad.authorized || brcad.stopped || brcad.usb < 0 || brcad_now() >= deadline)
        return;
    if (!br_cpu_permitted(before))
        goto unavailable;
    ssize_t n = pread(brcad.attr, snapshot, sizeof(snapshot), BR_TCH_OFFSET);
    if (!br_cpu_permitted(after) || memcmp(before, after, sizeof(before)) ||
        n != (ssize_t)sizeof(snapshot) || snapshot[0] != BR_TCH_MAGIC || snapshot[1] != 2U)
        goto unavailable;
    for (unsigned i = 0; i < BR_TCH_WORDS; ++i) {
        int bytes = snprintf(line + used, sizeof(line) - used, " %" PRIu32, snapshot[i]);
        if (bytes < 0 || (size_t)bytes + 2 > sizeof(line) - used)
            goto unavailable;
        used += (size_t)bytes;
    }
    line[used++] = '\n';
    line[used] = 0;
    if (!brcad_send_until(line, deadline)) br_input_send(deadline);
    return;
unavailable:
    (void)brcad_send_until("BRTCH/2 unavailable\n", deadline);
}

/* Pack the header and the first 22 bytes of each used row. The two
 * reserved bytes in each row and the unused tail must be zero. */
static int br_cpu_pack(const struct br_cpu_report *report, unsigned char data[BR_CPU_DATA])
{
    static const struct br_cpu_row empty = {0};
    memcpy(data, report, BR_CPU_HEAD);
    for (unsigned i = 0; i < BR_CPU_MAX; ++i) {
        const struct br_cpu_row *row = &report->rows[i];
        if (i >= report->count) {
            if (memcmp(row, &empty, sizeof(empty))) return -1;
            continue;
        }
        if (row->reserved || (row->issues & ~31U)) return -1;
        if (!row->issues && (row->core >= 32 || !(row->online & (1U << row->core)) ||
            !row->runnable || !row->start_ns || !row->span_ns ||
            (i && row->start_ns < brcad.last[i - 1]) || row->start_ns > brcad.last[i] ||
            row->span_ns > brcad.last[i] - row->start_ns)) return -1;
        memcpy(data + BR_CPU_HEAD + i * BR_CPU_USED, row, BR_CPU_USED);
    }
    return 0;
}

static uint32_t br_cpu_crc(const unsigned char *data, size_t size)
{
    uint32_t sum = UINT32_MAX;
    for (size_t i = 0; i < size; ++i) {
        sum ^= data[i];
        for (unsigned bit = 0; bit < 8; ++bit)
            sum = (sum >> 1) ^ ((sum & 1U) ? 0xedb88320U : 0U);
    }
    return ~sum;
}

/* Called once after a valid BRMOVIE/1 record. PID 1 is single-threaded.
 * Static scratch storage avoids growing the stack in brcad_tick(). */
static void br_cpu_send(const struct br_movie_report *movie)
{
    static struct br_cpu_report report;
    static unsigned char data[BR_CPU_DATA];
    static char line[BR_CPU_WIRE];
    static const char alphabet[] = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";
    uint32_t before[5], after[5];
    if (!brcad.authorized || brcad.stopped || brcad.usb < 0) return;
    if (!br_cpu_permitted(before) ||
        pread(brcad.attr, &report, sizeof(report), BR_CPU_OFFSET) != (ssize_t)sizeof(report) ||
        !br_cpu_permitted(after) || memcmp(before, after, sizeof(before)) ||
        report.magic != BR_CPU_MAGIC || report.count < 2 || report.count > BR_CPU_MAX ||
        report.count != brcad.emitted || report.count != movie->count ||
        report.last_completion != brcad.last[report.count - 1] ||
        report.last_completion != movie->last_completion || br_cpu_pack(&report, data))
        goto unavailable;
    int n = snprintf(line, sizeof(line), "BRCPU/1 %u %" PRIu64 " ",
                     report.count, (uint64_t)report.last_completion);
    const size_t size = BR_CPU_HEAD + report.count * BR_CPU_USED;
    if (n < 0 || (size_t)n + 4 * ((size + 2) / 3) + 11 > sizeof(line)) goto unavailable;
    size_t pos = (size_t)n;
    for (size_t i = 0; i < size; i += 3) {
        unsigned block = (unsigned)data[i] << 16;
        if (i + 1 < size) block |= (unsigned)data[i+1] << 8;
        if (i + 2 < size) block |= data[i+2];
        line[pos++] = alphabet[block >> 18];
        line[pos++] = alphabet[(block >> 12) & 63];
        line[pos++] = i + 1 < size ? alphabet[(block >> 6) & 63] : '=';
        line[pos++] = i + 2 < size ? alphabet[block & 63] : '=';
    }
    n = snprintf(line + pos, sizeof(line) - pos, " %08" PRIx32 "\n", br_cpu_crc(data, size));
    if (n != 10 || (size_t)n >= sizeof(line) - pos) goto unavailable;
    uint64_t deadline = brcad_now() + 20000000;
    if (!brcad_send_until(line, deadline)) br_tch_send(deadline);
    return;
unavailable:
    (void)brcad_send("BRCPU/1 unavailable\n");
}

/* Only called after a checked phase record was delivered through the same fd.
 * If the driver advanced between the two snapshots the extra sample is lost. */
static void br_movie_send(const struct br_phase_report *phase)
{
    struct br_movie_report movie;
    char line[640];
    if (!brcad.authorized || brcad.stopped || brcad.usb < 0) return;
    if (pread(brcad.attr, &movie, sizeof(movie), BR_MOVIE_OFFSET) != (ssize_t)sizeof(movie) ||
        movie.magic != BR_MOVIE_MAGIC || movie.count < 2 || movie.count > BR_MOVIE_MAX ||
        movie.count != phase->count || movie.last_completion != phase->last_completion)
        goto unavailable;
    int length = snprintf(line, sizeof(line), "BRMOVIE/1 %u %" PRIu64,
                          movie.count, (uint64_t)movie.last_completion);
    if (length < 0 || (size_t)length >= sizeof(line)) goto unavailable;
    for (unsigned i = 0; i < BR_MOVIE_MAX; ++i) {
        unsigned tag = movie.tags[i];
        if (tag > 103 || (i >= movie.count && tag)) goto unavailable;
        if (i >= movie.count) continue;
        int n = snprintf(line + length, sizeof(line) - length, " %u", tag);
        if (n < 0 || (size_t)n + 2 > sizeof(line) - length) goto unavailable;
        length += n;
    }
    line[length++] = '\n';
    line[length] = 0;
    if (!brcad_send(line)) br_cpu_send(&movie);
    return;
unavailable:
    (void)brcad_send("BRMOVIE/1 unavailable\n");
}

static void br_phase_send(void)
{
    struct br_phase_report report;
    char line[3072];
    ssize_t n = pread(brcad.attr, &report, sizeof(report), BR_PHASE_OFFSET);
    if (n != (ssize_t)sizeof(report) || report.magic != BR_PHASE_MAGIC ||
        report.count != brcad.emitted || report.count < 2 || report.count > BR_PHASE_MAX ||
        report.last_completion != brcad.last[report.count - 1]) {
        (void)brcad_send("BRBLIT/1 unavailable\n");
        return;
    }
    size_t pos = (size_t)snprintf(line, sizeof(line), "BRBLIT/1 %u %" PRIu64,
                                  report.count, (uint64_t)report.last_completion);
    for (unsigned i = 0; i < report.count; ++i) {
        uint64_t ns = ((uint64_t)report.high[i] << 32) | report.low[i];
        int written = snprintf(line + pos, sizeof(line) - pos, " %" PRIu64 ",%u",
                               ns, (unsigned)report.clips[i]);
        if (written < 0 || (size_t)written + 2 > sizeof(line) - pos) return;
        pos += (size_t)written;
    }
    line[pos++] = '\n';
    line[pos] = 0;
    if (!brcad_send(line)) br_movie_send(&report);
}

static void brcad_end(const char *reason)
{
    if (brcad.stopped) return;
    char end[100];
    snprintf(end, sizeof(end), "BRCAD/1 END reason=%s count=%u\n", reason, brcad.emitted);
    if (!brcad_send(end) && brcad.authorized && brcad.emitted >= 2 &&
        (!strcmp(reason, "full") || !strcmp(reason, "deadline") || !strcmp(reason, "exited")))
        br_phase_send();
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
    /* Keep polling the same two supervisor fds. Only the normal full
     * trailer is deferred. A final tick, error or teardown never waits. */
    if (count == BRCAD_CAP) {
        uint64_t now = brcad_now();
        if (br_screen_finish(final, now))
            brcad_end("full");
    }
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
