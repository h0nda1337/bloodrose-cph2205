/* Host harness for the exact generated publication, reader and observer code. */
#define _GNU_SOURCE
#include <assert.h>
#include <errno.h>
#include <inttypes.h>
#include <stdbool.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/xattr.h>
#include <unistd.h>

typedef uint64_t u64;
typedef uint32_t u32;
typedef uint16_t u16;
struct kobject;
struct kobj_attribute;
struct bin_attribute;
struct file;
struct simpledrm_device { bool br_cadence_enabled; };
static int reader_pid = 1;
static uint64_t simulated_now;
#define PAGE_SIZE 4096
#define DEFINE_SPINLOCK(name) int name
#define spin_lock_irqsave(lock, flags) ((void)(lock), (flags) = 0)
#define spin_unlock_irqrestore(lock, flags) ((void)(lock), (void)(flags))
#define READ_ONCE(x) (x)
#define WRITE_ONCE(x, value) ((x) = (value))
#define ktime_get_ns() simulated_now
#define task_pid_nr(task) reader_pid
#define sysfs_emit(out, ...) snprintf((out), PAGE_SIZE, __VA_ARGS__)
#define sysfs_emit_at(out, pos, ...) snprintf((out) + (pos), PAGE_SIZE - (pos), __VA_ARGS__)
#define __get_free_page(flags) aligned_alloc(PAGE_SIZE, PAGE_SIZE)
#define free_page(ptr) free((void *)(ptr))
static ssize_t memory_read_from_buffer(char *out, size_t len, loff_t *offset,
                                      const char *data, size_t size)
{
    if (*offset < 0) return -EINVAL;
    if ((size_t)*offset >= size) return 0;
    if (len > size - (size_t)*offset) len = size - (size_t)*offset;
    memcpy(out, data + *offset, len);
    *offset += (loff_t)len;
    return (ssize_t)len;
}
#include "kernel_test.h"

static unsigned status[5] = {1, 0, 1, 1, 1};
static ssize_t test_pread(int fd, void *dst, size_t n, off_t pos)
{
    if (fd == 10001) {
        assert(n == sizeof(status) && !pos);
        memcpy(dst, status, n);
        return (ssize_t)n;
    }
    assert(fd == 10000);
    return br_phase_read(NULL, NULL, NULL, dst, pos, n);
}
static ssize_t test_label(int fd, const char *key, void *dst, size_t size)
{
    const char label[] = "u:object_r:bloodrose_recovery_cadence:s0";
    assert(fd == 10000 && !strcmp(key, "security.selinux") && size >= sizeof(label));
    memcpy(dst, label, sizeof(label));
    return sizeof(label);
}
#define pread test_pread
#define fgetxattr test_label
#include "observer.h"

int main(int argc, char **argv)
{
    assert(argc == 2);
    const char *mode = argv[1];
    struct simpledrm_device owner = {.br_cadence_enabled = true};
    struct simpledrm_device foreign = {.br_cadence_enabled = true};
    br_cadence_owner = &owner;
    char legacy[3072];
    struct br_phase_report report;
    reader_pid = 2;
    assert(test_pread(10000, legacy, sizeof(legacy), 0) == -EACCES);
    assert(test_pread(10000, &report, sizeof(report), BR_PHASE_OFFSET) == -EACCES);
    reader_pid = 1;
    assert(test_pread(10000, &report, sizeof(report)-1, BR_PHASE_OFFSET) == -EINVAL);
    assert(test_pread(10000, legacy, sizeof(legacy), 0) == 2 && !memcmp(legacy, "0\n", 2));
    brcad.usb = STDOUT_FILENO;
    brcad.attr = 10000;
    brcad.policy = 10001;
    assert(!brcad_send("BRCAD/1 BEGIN cap=128 clock=monotonic event=simpledrm_blit_complete\n"));
    brcad_tick(0);
    assert(brcad.authorized);
    uint64_t t = brcad.barrier;
    struct br_phase_update gap = {0};
    br_cadence_copied(&foreign, &gap);
    owner.br_cadence_enabled = false;
    br_cadence_copied(&owner, &gap);
    assert(!br_cadence_count);
    owner.br_cadence_enabled = true;
    const unsigned count = !strcmp(mode, "empty") ? 0 : !strcmp(mode, "full") ? 128 : 12;
    for (unsigned i = 0; i < count; ++i) {
        struct br_phase_update update = {0};
        uint64_t step = 50000000;
        uint64_t start = t + 1000000;
        if (!strcmp(mode, "overlap") && i == 6) start = t - 1;
        if (!strcmp(mode, "long") && i == 6) step = 8000000000ULL;
        int rc = (!strcmp(mode, "error") && i == 6) ? -EINVAL : 0;
        br_phase_clip(&update, start, start + 3000000, rc);
        br_phase_clip(&update, t + 7000000, t + step - 39000000, 0);
        if (!strcmp(mode, "overflow") && i == 6)
            br_phase_clip(&update, t + step - 3000000, t + (1ULL << 49), 0);
        simulated_now = t + step;
        br_cadence_copied(&owner, &update);
        t = simulated_now;
        brcad_tick(0);
    }
    if (!strcmp(mode, "drift")) br_phases.last_completion--;
    if (!strcmp(mode, "policy")) status[2] = 0;
    brcad_tick(1);
    brcad_end("deadline");
    if (count == 128) {
        br_cadence_copied(&owner, &gap);
        assert(br_cadence_count == 128 && br_phases.count == 128);
    }
    ssize_t length = test_pread(10000, legacy, sizeof(legacy), 0);
    assert(length > 0 && legacy[length-1] == '\n');
    assert(test_pread(10000, legacy, sizeof(legacy), length) == 0);
    return 0;
}
