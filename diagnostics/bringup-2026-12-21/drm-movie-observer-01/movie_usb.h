/* SPDX-License-Identifier: BSD-2-Clause */
#include "movie_record.h"

_Static_assert(BR_MOVIE_OFFSET >= 4 + 21 * BR_MOVIE_MAX &&
               BR_MOVIE_OFFSET + sizeof(struct br_movie_report) <= BR_PHASE_OFFSET,
               "Movie snapshot must not overlap either cadence format");
_Static_assert(BR_MOVIE_MAX == BR_PHASE_MAX && sizeof(struct br_movie_report) == 144 &&
               BR_MOVIE_OFFSET == 2816 && BR_MOVIE_MAGIC == 0x314d5242U, "Movie ABI mismatch");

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
    (void)brcad_send(line);
    return;
unavailable:
    (void)brcad_send("BRMOVIE/1 unavailable\n");
}
