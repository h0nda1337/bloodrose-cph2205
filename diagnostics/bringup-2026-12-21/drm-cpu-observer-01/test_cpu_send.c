/* SPDX-License-Identifier: BSD-2-Clause
 * Host test fixture. All input descriptors, status reads and labels are synthetic. */
#define _GNU_SOURCE
#include <assert.h>
#include <errno.h>
#include <string.h>
#include <unistd.h>
#include <sys/xattr.h>
static const char *mode;
#define IS(name) (!strcmp(mode, name))
static unsigned count, status_reads, labels, cpu_reads, movie_reads, after_movie;

static ssize_t fixture_read(int, void *, size_t, off_t);
static ssize_t fixture_label(int fd, const char *name, void *out, size_t size)
{
    static const char expected[] = "u:object_r:bloodrose_recovery_cadence:s0";
    assert(fd == 101 && !strcmp(name, "security.selinux") && size >= sizeof(expected));
    memcpy(out, expected, sizeof(expected));
    ++labels;
    if (IS("label") || (IS("lost-label") && labels == 2) || (IS("late-label") && labels == 3))
        ((char *)out)[0] = '?';
    return sizeof(expected);
}
static int fixture_close(int fd)
{
    assert(fd == 101 || fd == 102);
    return 0;
}
static ssize_t fixture_write(int fd, const void *src, size_t size)
{
    assert(fd == STDOUT_FILENO);
    if (size >= 10 && !memcmp(src, "BRMOVIE/1 ", 10)) {
        if (IS("usb-movie")) {
            errno = EIO;
            return -1;
        }
        after_movie = 1;
    }
    if (IS("usb-cpu") && size >= 8 && !memcmp(src, "BRCPU/1 ", 8)) {
        errno = EIO;
        return -1;
    }
    if (IS("fragment") && size > 17) size = 17;
    return write(fd, src, size);
}

#define pread fixture_read
#define fgetxattr fixture_label
#define close fixture_close
#define write fixture_write
#include "observer.h"

static uint64_t stamp(unsigned i)
{
    if (IS("prior") && !i) return brcad.barrier - 10000;
    if (IS("cross") && !i) return brcad.barrier + 10;
    return brcad.barrier + (i + 1) * 50000000ULL;
}

static ssize_t fixture_read(int fd, void *dst, size_t size, off_t off)
{
    if (fd == 102) {
        uint32_t status[] = {1, 0, !IS("permissive"), 1, 1};
        assert(!off && size == sizeof(status));
        ++status_reads;
        if (IS("stale") && status_reads == 2) status[1] = 1;
        if (IS("changed") && status_reads == 3) status[1] = 2;
        if (IS("disabled") && status_reads == 2) status[2] = 0;
        memcpy(dst, status, sizeof(status));
        return sizeof(status);
    }
    assert(fd == 101 && brcad.authorized && !brcad.stopped);
    if (!off) {
        int pos = snprintf(dst, size, "%u", count);
        for (unsigned i = 0; i < count; ++i)
            pos += snprintf((char *)dst + pos, size - pos, " %" PRIu64, stamp(i));
        assert((size_t)pos < size - 1);
        ((char *)dst)[pos++] = '\n';
        return pos;
    }
    if (off == BR_PHASE_OFFSET) {
        struct br_phase_report phase = {.magic = BR_PHASE_MAGIC, .count = count,
                                         .last_completion = stamp(count-1) + IS("phase")};
        assert(size == sizeof(phase));
        for (unsigned i = 0; i < count; ++i) {
            phase.low[i] = 3500000;
            phase.clips[i] = 1;
        }
        memcpy(dst, &phase, size);
    } else if (off == BR_MOVIE_OFFSET) {
        struct br_movie_report movie = {.magic = BR_MOVIE_MAGIC, .count = count + IS("movie"),
                                         .last_completion = stamp(count-1)};
        assert(size == sizeof(movie) && !movie_reads++);
        for (unsigned i = 0; i < count; ++i) movie.tags[i] = i % 104;
        memcpy(dst, &movie, size);
    } else {
        struct br_cpu_report report = {.magic = BR_CPU_MAGIC + IS("magic"),
            .count = count + IS("count"), .last_completion = stamp(count-1) + IS("time")};
        assert(off == BR_CPU_OFFSET && size == sizeof(report) && after_movie);
        assert(movie_reads == 1 && !cpu_reads++ && status_reads == 2 && labels == 2);
        for (unsigned i = 0; i < count; ++i) {
            report.rows[i] = (struct br_cpu_row){.start_ns = stamp(i)-1000,
                .online = UINT32_MAX, .runnable = i + 3, .span_ns = 500, .core = i % 32};
        }
        struct br_cpu_row *r = &report.rows[1];
        if (IS("flags")) {
            for (unsigned i = 0; i < 6; ++i)
                report.rows[i] = (struct br_cpu_row){.issues = i < 5 ? (1U << i) : 31U};
        }
        if (IS("invalid-bit")) r->issues = 32;
        if (IS("reserved")) r->reserved = 1;
        if (IS("tail")) report.rows[127].core = 1;
        if (IS("no-online")) r->online = 1;
        if (IS("core")) r->core = 32;
        if (IS("runnable")) r->runnable = 0;
        if (IS("span")) r->span_ns = 0;
        if (IS("start")) r->start_ns = 0;
        if (IS("prior-time")) r->start_ns = stamp(0)-1;
        if (IS("past-end")) r->start_ns = stamp(1)-1;
        if (IS("overflow")) r->start_ns = UINT64_MAX-1;
        if (IS("read")) return -1;
        memcpy(dst, &report, size);
        if (IS("short")) return size - 1;
    }
    return size;
}

int main(int argc, char **argv)
{
    assert(argc == 2);
    mode = argv[1];
    count = IS("full") || IS("fragment") ? 128 : IS("two") ? 2 : IS("three") ? 3 : 8;
    brcad.usb = STDOUT_FILENO;
    brcad.attr = 101;
    brcad.policy = 102;
    assert(!brcad_send("BRCAD/1 BEGIN cap=128 clock=monotonic event=simpledrm_blit_complete\n"));
    brcad_tick(1);
    brcad_end("deadline");
    assert(brcad.stopped);
    if (IS("label") || IS("permissive") || IS("phase") || IS("movie") || IS("usb-movie") ||
        IS("lost-label") || IS("disabled") || IS("stale")) assert(!cpu_reads);
    else assert(cpu_reads == 1);
    return 0;
}
