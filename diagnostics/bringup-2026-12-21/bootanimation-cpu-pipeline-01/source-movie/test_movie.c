/* SPDX-License-Identifier: BSD-2-Clause */
#include "movie.h"
#include <assert.h>
#include <limits.h>
#include <pthread.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

enum { BYTES=101413651, N=102, THREADS=4, PASSES=8 };
struct record { const unsigned char *png; size_t len; unsigned id; };
struct worker { const unsigned char *zip; const struct record *gold; unsigned seed; };
static void *exercise(void *arg)
{
    const struct worker *w = arg;
    for (unsigned i=0; i<N*PASSES; ++i) {
        unsigned slot = (i * 37 + w->seed) % N;
        struct record got;
        assert(!br_movie_frame(w->zip,BYTES,slot,&got.png,&got.len,&got.id));
        assert(got.png == w->gold[slot].png && got.len == w->gold[slot].len &&
               got.id == w->gold[slot].id);
    }
    return NULL;
}

static void invalid(const unsigned char *zip, size_t size, unsigned index)
{
    const unsigned char *png = (const unsigned char *)"not cleared";
    size_t len = 1;
    unsigned id = 1;
    assert(br_movie_frame(zip,size,index,&png,&len,&id) != 0);
    assert(!png && !len && id == UINT_MAX);
}

int main(void)
{
    unsigned char *zip=malloc(BYTES);
    assert(zip && fread(zip,1,BYTES,stdin)==BYTES && fgetc(stdin)==EOF);
    assert(br_movie_verify(NULL,BYTES) != 0);
    assert(br_movie_verify(zip,0) != 0);
    assert(br_movie_verify(zip,BYTES-1) != 0);
    assert(br_movie_verify(zip,SIZE_MAX) != 0);
    assert(br_movie_verify(zip,BYTES) == 0);
    invalid(NULL,BYTES,0);
    invalid(zip,0,0);
    invalid(zip,BYTES-1,0);
    invalid(zip,SIZE_MAX,0);
    invalid(zip,BYTES,N);
    invalid(zip,BYTES,UINT_MAX);
    struct record rows[N];
    assert(br_movie_frame(zip,BYTES,0,NULL,&rows[0].len,&rows[0].id));
    assert(br_movie_frame(zip,BYTES,0,&rows[0].png,NULL,&rows[0].id));
    assert(br_movie_frame(zip,BYTES,0,&rows[0].png,&rows[0].len,NULL));
    for (unsigned i=0;i<N;++i) {
        struct record *r=rows+i;
        assert(!br_movie_frame(zip,BYTES,i,&r->png,&r->len,&r->id));
        assert(r->png >= zip && r->png < zip + BYTES && r->len <= (size_t)(zip+BYTES-r->png));
        assert(r->id == (i < 61 ? i : i < 63 ? i+39 : i-2));
        printf("%u %u %zu %zu\n",i,r->id,(size_t)(r->png-zip),r->len);
    }
    struct worker jobs[THREADS];
    pthread_t threads[THREADS];
    for (unsigned i=0;i<THREADS;++i) {
        jobs[i]=(struct worker){zip,rows,i*19};
        assert(!pthread_create(threads+i,NULL,exercise,jobs+i));
    }
    for (unsigned i=0;i<THREADS;++i) assert(!pthread_join(threads[i],NULL));
    /* Mutations are deliberately after joining all readers. */
    size_t pos=(size_t)(rows[0].png-zip);
    zip[pos]^=1;
    invalid(zip,BYTES,0);
    zip[pos]^=1;
    pos+=rows[0].len-8;
    zip[pos]^=1;
    invalid(zip,BYTES,0);
    zip[pos]^=1;
    zip[BYTES/2]^=1;
    assert(br_movie_verify(zip,BYTES) != 0);
    zip[BYTES/2]^=1;
    zip[BYTES-1]^=1;
    assert(br_movie_verify(zip,BYTES) != 0);
    free(zip);
    return 0;
}
