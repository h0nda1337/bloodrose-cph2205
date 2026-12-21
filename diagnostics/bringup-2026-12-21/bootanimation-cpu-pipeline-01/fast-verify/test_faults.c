/* SPDX-License-Identifier: BSD-2-Clause */
/* Fault injection for a dedicated host test. Never linked to the benchmark or Android. */
#include "movie.h"
#include "pipeline.h"
#include <assert.h>
#include <errno.h>
#include <openssl/sha.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

enum { ZIP_BYTES=101413651, NULL_RESULT=256, WRONG_RESULT, EMPTY_RESULT };
static unsigned char *input, correct[SHA256_DIGEST_LENGTH];
static int fault;
static unsigned calls;
extern unsigned char *__real_SHA256(const unsigned char *, size_t, unsigned char *);

unsigned char *__wrap_SHA256(const unsigned char *p, size_t size, unsigned char *out)
{
    assert(p == input && size == ZIP_BYTES && out);
    ++calls;
    if (fault == EMPTY_RESULT) return out;
    memcpy(out, correct, sizeof correct);
    if (fault == NULL_RESULT) return NULL;
    if (fault == WRONG_RESULT) return correct;
    out[fault/8] ^= 1u << (fault%8);
    return out;
}

static int no_decode(void *ctx, const unsigned char *data, size_t n, unsigned char *rgba)
{
    (void)ctx; (void)data; (void)n; (void)rgba;
    abort();
}
static int no_post(void *ctx, const unsigned char *data, unsigned index)
{
    (void)ctx; (void)data; (void)index;
    abort();
}

int main(void)
{
    input = malloc(ZIP_BYTES);
    assert(input && fread(input, 1, ZIP_BYTES, stdin) == ZIP_BYTES && fgetc(stdin) == EOF);
    assert(__real_SHA256(input, ZIP_BYTES, correct) == correct);
    assert(br_movie_verify(NULL, ZIP_BYTES) == -1);
    const size_t bad[] = {0, 1, ZIP_BYTES-1, ZIP_BYTES+1, SIZE_MAX};
    for (size_t i=0; i<sizeof bad/sizeof *bad; ++i)
        assert(br_movie_verify(input, bad[i]) == -1);
    assert(!calls);
    struct br_pipeline fixture = {
        .zip=input, .bytes=ZIP_BYTES, .workers=1, .limit=1, .decode=no_decode, .post=no_post
    };
    for (fault=0; fault<=EMPTY_RESULT; ++fault) {
        assert(br_movie_verify(input, ZIP_BYTES) == -1);
        assert(br_play(&fixture) == EBADMSG);
    }
    assert(calls == 2*(EMPTY_RESULT+1));
    free(input);
    puts("259 digest and return faults rejected before decode or post");
    return 0;
}
