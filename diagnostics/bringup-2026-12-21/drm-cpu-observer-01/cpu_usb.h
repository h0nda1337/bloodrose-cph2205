/* SPDX-License-Identifier: BSD-2-Clause */
#include <stddef.h>
#include "cpu_record.h"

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
    (void)brcad_send(line);
    return;
unavailable:
    (void)brcad_send("BRCPU/1 unavailable\n");
}
