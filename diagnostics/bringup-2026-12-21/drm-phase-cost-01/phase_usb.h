/* SPDX-License-Identifier: BSD-2-Clause */
#include "phase_record.h"

/* Append one record after the original BRCAD/1 END. A legacy collector
 * stops at END. The extension only uses the already-authorized fd. */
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
    (void)brcad_send(line);
}
