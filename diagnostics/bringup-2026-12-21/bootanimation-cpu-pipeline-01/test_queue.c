// Simulated test, no Android file, window or donor required.
#define _POSIX_C_SOURCE 200809L
#include "pipeline.h"
#include "source-movie/movie.h"
#include <assert.h>
#include <errno.h>
#include <stdatomic.h>
#include <stdio.h>
#include <time.h>

static const unsigned char mock[102] = {0};
int br_movie_verify(const unsigned char *p, size_t n) {
    return p != mock || n != sizeof(mock);
}
int br_movie_frame(const unsigned char *zip, size_t size, unsigned i, const unsigned char **png,
                   size_t *len, unsigned *id) {
    assert(i < 102 && !br_movie_verify(zip, size));
    *png = zip + i;
    *len = 1;
    *id = i < 61 ? i : (i < 63 ? i + 39 : i - 2);
    return 0;
}
struct state {
    _Atomic unsigned started;
    unsigned emitted, traced, stop_at;
    int err_decode, err_post, pace;
    uint64_t end, next;
};

static int decode(void *data, const unsigned char *png, size_t n, unsigned char *rgba) {
    struct state *s = data;
    assert(n == 1);
    unsigned i = (unsigned)(png-mock);
    atomic_fetch_add(&s->started, 1);
    if (s->err_decode && i == 3) return -1;
    if (!(i % 11)) nanosleep(&(struct timespec){0, 2000000}, NULL);
    rgba[0] = i;
    rgba[BR_RGBA_BYTES-1] = (unsigned char)(255 - i);
    return 0;
}

static int post(void *data, const unsigned char *rgba, unsigned id) {
    struct state *s = data;
    unsigned seq = s->emitted;
    assert(atomic_load(&s->started) <= seq + BR_QUEUE);
    unsigned i = seq < 61 ? seq : 61 + (seq - 61) % 41;
    assert(rgba[0] == i && rgba[BR_RGBA_BYTES-1] == 255 - i);
    assert(id == (i < 61 ? i : (i < 63 ? i + 39 : i - 2)));
    if (s->err_post && seq == 2) return -1;
    if (s->pace && seq == 1) nanosleep(&(struct timespec){0, 50000000}, NULL);
    ++s->emitted;
    return 0;
}

static int stop(void *data) {
    struct state *s = data;
    return s->emitted == s->stop_at;
}

static void trace(void *data, const struct br_event *e) {
    struct state *s = data;
    assert(e->number == s->traced && e->decode_start <= e->ready && e->ready <= e->post_start);
    assert(e->post_start >= s->end && e->post_end >= e->post_start);
    assert(e->due == s->next && e->post_start >= e->due);
    s->end = e->post_end;
    ++s->traced;
    if (s->pace) s->next = e->post_start + 33333333 + (s->traced % 3 == 0);
}
int main(void) {
    for (unsigned w = 1; w <= BR_WORKERS; ++w) {
        struct state s = {0};
        struct br_pipeline p = {mock, sizeof(mock), w, 0, 225, &s, decode, post, NULL, trace};
        assert(br_play(&p) == 0 && s.emitted == 225 && s.traced == 225 && s.started == 225);
        s = (struct state){.err_decode=1};
        assert(br_play(&p) == EBADMSG && s.emitted <= 3);
        s = (struct state){.err_post=1};
        assert(br_play(&p) == EIO && s.emitted == 2 && s.traced == 2);
        s = (struct state){0};
        p.limit = 0;
        assert(br_play(&p) == EINVAL);
        p.stop = stop;
        assert(br_play(&p) == 0 && !s.started);
        s = (struct state){.stop_at=6,.pace=1};
        p.pace = 1;
        assert(br_play(&p) == 0 && s.emitted == 6 && s.traced == 6);
        s = (struct state){.stop_at=6};
        p.bytes--;
        assert(br_play(&p) == EBADMSG && !s.started);
        p.workers = 5;
        assert(br_play(&p) == EINVAL);
    }
    puts("PASS 1..4 workers, bounded reorder, wrap, pacing, no burst, graceful stop and error paths");
}
