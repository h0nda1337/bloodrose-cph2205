/* Linux host only, synthetic sysfs, status and xattr. stdout is a pipe. */
#define _GNU_SOURCE
#include <assert.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#include <sys/xattr.h>
static const char *mode;
static ssize_t mock_read(int, void *, size_t, off_t);
static ssize_t mock_label(int fd, const char *key, void *buf, size_t size)
{
    const char expected[] = "u:object_r:bloodrose_recovery_cadence:s0";
    assert(fd == 101 && !strcmp(key, "security.selinux") && size >= sizeof(expected));
    memcpy(buf, expected, sizeof(expected));
    return !strcmp(mode, "label") ? -1 : (ssize_t)sizeof(expected);
}
#define pread mock_read
#define fgetxattr mock_label
#include "observer.h"
#define IS(x) (!strcmp(mode, x))
static unsigned count;
static uint64_t stamp(unsigned i) { return brcad.barrier + (i + 1) * 50000000ULL; }
static ssize_t mock_read(int fd, void *dst, size_t size, off_t off)
{
    if (fd == 102) {
        uint32_t status[] = {1, 0, !IS("permissive"), 1, 1};
        assert(!off && size == sizeof(status));
        memcpy(dst, status, size);
    } else if (!off) {
        assert(fd == 101 && brcad.authorized);
        int pos = snprintf(dst, size, "%u", count);
        for (unsigned i = 0; i < count; ++i)
            pos += snprintf((char *)dst + pos, size - pos, " %" PRIu64, stamp(i));
        assert((size_t)pos < size - 1);
        ((char *)dst)[pos++] = '\n';
        return pos;
    } else if (off == BR_PHASE_OFFSET) {
        struct br_phase_report phase = { .magic = BR_PHASE_MAGIC, .count = count,
            .last_completion = stamp(count-1) + IS("phase") };
        assert(fd == 101 && size == sizeof(phase) && brcad.authorized);
        for (unsigned i = 0; i < count; ++i) {
            phase.low[i] = 3500000;
            phase.clips[i] = 1;
        }
        memcpy(dst, &phase, size);
    } else {
        struct br_movie_report movie = { .magic = BR_MOVIE_MAGIC + IS("magic"),
            .count = count + IS("count"), .last_completion = stamp(count-1) + IS("time") };
        assert(fd == 101 && size == sizeof(movie) && off == BR_MOVIE_OFFSET && brcad.authorized);
        assert(!IS("phase"));
        for (unsigned i = 0; i < count; ++i) movie.tags[i] = i % 104;
        if (IS("tag")) movie.tags[1] = 104;
        if (IS("tail")) movie.tags[127] = 1;
        memcpy(dst, &movie, size);
        if (IS("short")) return size - 1;
    }
    return (ssize_t)size;
}

int main(int argc, char **argv)
{
    assert(argc == 2);
    mode = argv[1];
    count = IS("full") ? 128 : 8;
    brcad.usb = STDOUT_FILENO;
    brcad.attr = 101;
    brcad.policy = 102;
    assert(!brcad_send("BRCAD/1 BEGIN cap=128 clock=monotonic event=simpledrm_blit_complete\n"));
    brcad_tick(1);
    brcad_end("deadline");
    return !brcad.stopped;
}
