// SPDX-License-Identifier: Apache-2.0
#ifndef BLOODROSE_PIPELINE_H
#define BLOODROSE_PIPELINE_H
#include <stdint.h>
#include <stddef.h>

#define BR_RGBA_BYTES (720u * 1612u * 4u)
#define BR_QUEUE 8u
#define BR_WORKERS 4u
struct br_event {
    uint64_t number, decode_start, ready, due, post_start, post_end;
    unsigned id;
};
struct br_pipeline {
    const unsigned char *zip; // Must be immutable until br_play returns.
    size_t bytes;
    unsigned workers;
    int pace; // 1 for playback. 0 for unpaced host throughput measurements only.
    uint64_t limit; // 0 means repeat until the stop callback requests exit.
    void *context;
    // Up to four simultaneous calls. Only this callback runs on worker threads.
    int (*decode)(void *,const unsigned char *,size_t,unsigned char *);
    // Caller thread. The buffer is borrowed only until post returns.
    int (*post)(void *,const unsigned char *,unsigned);
    int (*stop)(void *);
    void (*trace)(void *,const struct br_event *);
};
// Returns zero after orderly stop or reaching limit, positive errno on failure.
int br_play(const struct br_pipeline *config);
#endif
