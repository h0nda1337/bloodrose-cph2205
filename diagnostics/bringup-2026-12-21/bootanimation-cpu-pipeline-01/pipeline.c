// SPDX-License-Identifier: Apache-2.0
#define _POSIX_C_SOURCE 200809L
#include "pipeline.h"
#include "source-movie/movie.h"
#include <errno.h>
#include <pthread.h>
#include <stdlib.h>
#include <time.h>

#define NS 1000000000ULL
enum phase { EMPTY, DECODING, READY, POSTING };
struct slot {
    enum phase phase;
    struct br_event event;
    unsigned char *rgba;
};
struct queue {
    pthread_mutex_t lock;
    pthread_cond_t changed;
    const struct br_pipeline *cfg;
    uint64_t next, consumed;
    int done, error;
    struct slot slots[BR_QUEUE];
};

static uint64_t now(void) {
    struct timespec t;
    if (clock_gettime(CLOCK_MONOTONIC, &t)) return 0;
    return (uint64_t)t.tv_sec * NS + t.tv_nsec;
}

static void finish(struct queue *q, int err) {
    q->done = 1;
    if (!q->error) q->error = err;
    pthread_cond_broadcast(&q->changed);
}

static void *produce(void *context) {
    struct queue *q = context;
    const struct br_pipeline *p = q->cfg;
    pthread_mutex_lock(&q->lock);
    for (;;) {
        while (!q->done && q->next - q->consumed >= BR_QUEUE)
            pthread_cond_wait(&q->changed, &q->lock);
        if (q->done || (p->limit && q->next >= p->limit)) break;
        if (q->next == UINT64_MAX) { finish(q, EOVERFLOW); break; }
        uint64_t seq = q->next++;
        struct slot *s = &q->slots[seq % BR_QUEUE];
        if (s->phase != EMPTY) { finish(q, EPROTO); break; }
        s->phase = DECODING;
        pthread_mutex_unlock(&q->lock);

        unsigned index = seq < 61 ? (unsigned)seq : 61 + (seq - 61) % 41;
        const unsigned char *png = NULL;
        size_t bytes = 0;
        struct br_event event = {.number = seq, .decode_start = now()};
        int failed = br_movie_frame(p->zip, p->bytes, index, &png, &bytes, &event.id)
            || !png || !bytes || p->decode(p->context, png, bytes, s->rgba);
        event.ready = now();
        pthread_mutex_lock(&q->lock);
        if (q->done) break;
        if (failed || !event.decode_start || event.ready < event.decode_start) {
            finish(q, failed ? EBADMSG : EIO);
            break;
        }
        s->event = event;
        s->phase = READY;
        pthread_cond_broadcast(&q->changed);
    }
    pthread_mutex_unlock(&q->lock);
    return NULL;
}

// Absolute deadlines preserve the 30 fps cadence. When late, restart from
// the actual submission time instead of dropping frames or issuing a burst.
static void consume(struct queue *q) {
    const struct br_pipeline *p = q->cfg;
    uint64_t due = 0;
    // Called with the mutex held, including on return.
    while (!q->done) {
        if (p->limit && q->consumed >= p->limit) break;
        if (p->stop) {
            pthread_mutex_unlock(&q->lock);
            int stop = p->stop(p->context);
            pthread_mutex_lock(&q->lock);
            if (stop || q->done) break;
        }
        struct slot *s = &q->slots[q->consumed % BR_QUEUE];
        uint64_t start = now();
        if (!start) { finish(q, EIO); break; }
        if (s->phase != READY || start < due) {
            uint64_t wake = start + NS/30;
            if (start < due && due < wake) wake = due;
            struct timespec t = {(time_t)(wake/NS), (long)(wake%NS)};
            int rc = pthread_cond_timedwait(&q->changed, &q->lock, &t);
            if (rc && rc != ETIMEDOUT) { finish(q, rc); break; }
            continue;
        }
        if (s->event.number != q->consumed) { finish(q, EPROTO); break; }
        s->phase = POSTING;
        struct br_event event = s->event;
        pthread_mutex_unlock(&q->lock);
        event.due = due;
        event.post_start = now();
        int status = p->post(p->context, s->rgba, event.id);
        event.post_end = now();
        if (!status && (event.post_start < start || event.post_end < event.post_start))
            status = -1;
        if (!status && p->trace) p->trace(p->context, &event);
        pthread_mutex_lock(&q->lock);
        if (status) { finish(q, EIO); break; }
        s->phase = EMPTY;
        ++q->consumed;
        if (p->pace)
            due = event.post_start + NS/30 + (q->consumed % 3 == 0 ? 1 : 0);
        pthread_cond_broadcast(&q->changed);
    }
}

int br_play(const struct br_pipeline *p) {
    if (!p || !p->zip || !p->decode || !p->post || (!p->limit && !p->stop)
        || p->workers < 1 || p->workers > BR_WORKERS || (p->pace != 0 && p->pace != 1))
        return EINVAL;
    if (p->stop && p->stop(p->context)) return 0;
    if (br_movie_verify(p->zip, p->bytes)) return EBADMSG;
    struct queue q = {.cfg = p};
    int r = pthread_mutex_init(&q.lock, NULL);
    if (r) return r;
    pthread_condattr_t attr;
    r = pthread_condattr_init(&attr);
    if (!r) {
        r = pthread_condattr_setclock(&attr, CLOCK_MONOTONIC);
        if (!r) r = pthread_cond_init(&q.changed, &attr);
        pthread_condattr_destroy(&attr);
    }
    if (r) { pthread_mutex_destroy(&q.lock); return r; }
    unsigned char *buf = malloc(BR_QUEUE * BR_RGBA_BYTES);
    if (!buf) q.error = ENOMEM;
    else {
        for (unsigned i = 0; i < BR_QUEUE; ++i) q.slots[i].rgba = buf + i * BR_RGBA_BYTES;
        pthread_t threads[BR_WORKERS];
        unsigned count = 0;
        pthread_mutex_lock(&q.lock);
        for (; count < p->workers; ++count) {
            r = pthread_create(&threads[count], NULL, produce, &q);
            if (r) { finish(&q, r); break; }
        }
        consume(&q);
        finish(&q, 0);
        pthread_mutex_unlock(&q.lock);
        for (unsigned i = 0; i < count; ++i) pthread_join(threads[i], NULL);
        free(buf);
    }
    pthread_cond_destroy(&q.changed);
    pthread_mutex_destroy(&q.lock);
    return q.error;
}
