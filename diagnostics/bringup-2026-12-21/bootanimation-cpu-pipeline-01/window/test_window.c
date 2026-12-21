/* SPDX-License-Identifier: Apache-2.0 */
#include "window.h"
#include "test_window_api.h"
#include <assert.h>
#include <errno.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

enum { WIDTH = 720, HEIGHT = 1612, SIZE = WIDTH * HEIGHT * 4, W = 1080, H = 2400 };
enum { OK, CREATE, ABSENT, NO_HEADER, WRONG_WIDTH, WRONG_HEIGHT, FORMAT, PITCH, PARTIAL, ERROR,
       FIRST_ALPHA, MIDDLE_ALPHA, LAST_ALPHA };
static unsigned char reference[SIZE];
static const unsigned char png[12] = {137,80,78,71,13,10,26,10};
struct AImageDecoderHeaderInfo { int width, height; };
struct AImageDecoder { AImageDecoderHeaderInfo header; int formatted, live; };
static AImageDecoder decoder;
static unsigned mode, creates, deletes, calls;
static void valid(const AImageDecoder *d) { assert(d == &decoder && d->live); }

int AImageDecoder_createFromBuffer(const void *input, size_t bytes, AImageDecoder **out)
{
    assert(input == png && bytes == sizeof(png) && out && !*out && !decoder.live);
    if (mode == CREATE) return -2;
    if (mode == ABSENT) return 0;
    ++creates;
    decoder = (AImageDecoder){{WIDTH + (mode == WRONG_WIDTH), HEIGHT - (mode == WRONG_HEIGHT)}, 0, 1};
    *out = &decoder;
    return 0;
}

void AImageDecoder_delete(AImageDecoder *d)
{
    valid(d);
    ++deletes;
    d->live = 0;
}

const AImageDecoderHeaderInfo *AImageDecoder_getHeaderInfo(const AImageDecoder *d)
{
    valid(d);
    return mode == NO_HEADER ? NULL : &d->header;
}

int32_t AImageDecoderHeaderInfo_getWidth(const AImageDecoderHeaderInfo *h) { return h->width; }
int32_t AImageDecoderHeaderInfo_getHeight(const AImageDecoderHeaderInfo *h) { return h->height; }
int AImageDecoder_setAndroidBitmapFormat(AImageDecoder *d, int32_t fmt)
{
    valid(d);
    assert(fmt == ANDROID_BITMAP_FORMAT_RGBA_8888 && d->header.width == WIDTH && d->header.height == HEIGHT);
    d->formatted = 1;
    return mode == FORMAT ? -3 : 0;
}

size_t AImageDecoder_getMinimumStride(AImageDecoder *d)
{
    valid(d);
    assert(d->formatted && mode != FORMAT);
    return WIDTH * 4 + (mode == PITCH);
}

int AImageDecoder_decodeImage(AImageDecoder *d, void *dst, size_t stride, size_t bytes)
{
    valid(d);
    assert(d->formatted && mode != PITCH && stride == WIDTH * 4 && bytes == SIZE);
    ++calls;
    unsigned char *out = dst;
    memcpy(out, reference, bytes);
    if (mode == FIRST_ALPHA) out[3] = 254;
    if (mode == MIDDLE_ALPHA) out[SIZE/2 + 3] = 0;
    if (mode == LAST_ALPHA) out[SIZE - 1] = 127;
    if (mode == PARTIAL) return -1;
    return mode == ERROR ? -2 : 0;
}

struct ANativeWindow {
    int width, height, format, lock_status, post_status, locked;
    unsigned locks, posts;
    ANativeWindow_Buffer buf;
};
int32_t ANativeWindow_getWidth(ANativeWindow *w) { return w->width; }
int32_t ANativeWindow_getHeight(ANativeWindow *w) { return w->height; }
int32_t ANativeWindow_getFormat(ANativeWindow *w) { return w->format; }
int32_t ANativeWindow_lock(ANativeWindow *w, ANativeWindow_Buffer *out, ARect *dirty)
{
    assert(!w->locked && !dirty);
    ++w->locks;
    if (w->lock_status) return w->lock_status;
    w->locked = 1;
    *out = w->buf;
    return 0;
}
int32_t ANativeWindow_unlockAndPost(ANativeWindow *w)
{
    assert(w->locked);
    ++w->posts;
    w->locked = 0;
    return w->post_status;
}

static void decoder_checks(void)
{
    unsigned char *out = malloc(SIZE + 2);
    assert(out);
    memset(out, 0x83, SIZE + 2);
    assert(br_decode(NULL, NULL, sizeof(png), out+1) < 0);
    assert(br_decode(NULL, png, sizeof(png), NULL) < 0);
    assert(br_decode(NULL, png, 7, out+1) < 0);
    assert(br_decode(NULL, reference, SIZE, out+1) < 0);
    for (mode = OK; mode <= LAST_ALPHA; ++mode) {
        int rc = br_decode(NULL, png, sizeof(png), out+1);
        if (mode == OK) assert(!rc && !memcmp(out+1, reference, SIZE));
        else assert(rc < 0);
        assert(!decoder.live && creates == deletes);
        assert(out[0] == 0x83 && out[SIZE+1] == 0x83);
    }
    assert(calls == 6 && creates == 11);
    free(out);
}

static void check_pixels(const unsigned char *dst, unsigned stride, int changed)
{
    for (unsigned y = 0; y < H; ++y) {
        for (unsigned x = 0; x < stride; ++x) {
            const unsigned char *pixel = dst + (y*stride + x)*4;
            if (!changed || x >= W) assert(!memcmp(pixel, "\xA5\xA5\xA5\xA5", 4));
            else if (x >= 180 && x < 900 && y >= 394 && y < 2006)
                assert(!memcmp(pixel, reference + ((y-394)*WIDTH + x-180)*4, 4));
            else assert(!memcmp(pixel, "\0\0\0\xff", 4));
        }
    }
    assert(dst[-1] == 0xa5 && dst[stride*H*4] == 0xa5);
}

static void success(unsigned stride, int format)
{
    size_t bytes = (size_t)stride * H * 4;
    unsigned char *allocation = malloc(bytes + 2);
    assert(allocation);
    memset(allocation, 0xa5, bytes + 2);
    ANativeWindow w = {.width=W,.height=H,.format=format,
        .buf={W,H,(int)stride,format,allocation+1,{0}}};
    assert(!br_post(&w, reference, 101) && w.locks == 1 && w.posts == 1 && !w.locked);
    check_pixels(allocation+1, stride, 1);
    free(allocation);
}

static void errors(void)
{
    size_t bytes = W * H * 4;
    unsigned char *allocation = malloc(bytes + 2);
    assert(allocation);
    memset(allocation, 0xa5, bytes + 2);
    unsigned char *bits = allocation + 1;
    assert(br_center(bits, 1079, reference) < 0);
    assert(br_center(bits, SIZE_MAX, reference) < 0);
    assert(br_center(bits, W, NULL) < 0 && br_center(NULL, W, reference) < 0);
    assert(br_center(bits, W, bits+8) < 0 && br_center(bits+8, W, bits) < 0);
    ANativeWindow w = {.width=W,.height=H,.format=1,.buf={W,H,W,1,bits,{0}}};
    ANativeWindow_Buffer good = w.buf;
    assert(br_post(NULL, reference, 0) < 0 && br_post(&w, NULL, 0) < 0);
    w.width = 1079;
    assert(br_post(&w, reference, 0) < 0);
    w.width = W;
    w.height = -1;
    assert(br_post(&w, reference, 0) < 0);
    w.height = H;
    w.format = 4;
    assert(br_post(&w, reference, 0) < 0 && !w.locks && !w.posts);
    w.format = 1;
    w.lock_status = -EAGAIN;
    assert(br_post(&w, reference, 0) == -EAGAIN && w.locks == 1 && !w.posts);
    w.lock_status = 0;
    for (unsigned i = 0; i < 7; ++i) {
        w.buf = good;
        switch (i) {
        case 0: w.buf.width++; break;
        case 1: w.buf.height--; break;
        case 2: w.buf.format = 4; break;
        case 3: w.buf.bits = NULL; break;
        case 4: w.buf.stride = W-1; break;
        case 5: w.buf.stride = -1; break;
        case 6: w.buf.stride = INT32_MAX; break;
        }
        assert(br_post(&w, reference, i) < 0 && !w.locked && w.posts == i+1);
    }
    check_pixels(bits,W,0);
    w.buf = good;
    w.post_status = -EPIPE;
    assert(br_post(&w, reference, 0) == -EPIPE && !w.locked && w.locks == 9 && w.posts == 8);
    check_pixels(bits,W,1);
    free(allocation);
}

int main(void)
{
    for (unsigned i=0; i<SIZE; i+=4) {
        reference[i]=(unsigned char)(i/4);
        reference[i+1]=(unsigned char)(i/2880);
        reference[i+2]=(unsigned char)(37 + i/256);
        reference[i+3]=255;
    }
    decoder_checks();
    success(W,1);
    success(1088,2);
    success(1091,1);
    errors();
    puts("PASS synthetic AImageDecoder, RGBA/RGBX, stride 1080/1088/1091, guard bytes, invalid surfaces, balanced unlock");
    return 0;
}
