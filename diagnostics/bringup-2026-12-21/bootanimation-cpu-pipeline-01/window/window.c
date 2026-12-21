/* SPDX-License-Identifier: Apache-2.0 */
#include "window.h"

#include <errno.h>
#include <stdint.h>
#include <string.h>
#ifdef BR_WINDOW_HOST_TEST
#ifdef __ANDROID__
#error Android builds require the real NDK
#endif
#include "test_window_api.h"
#else
#include <android/imagedecoder.h>
#include <android/native_window.h>
#endif

enum { MW = 720, MH = 1612, ROW = MW * 4, BYTES = MH * ROW };

int br_decode(void *unused, const unsigned char *png, size_t bytes, unsigned char *rgba)
{
    static const unsigned char signature[] = {137, 80, 78, 71, 13, 10, 26, 10};
    (void)unused;
    if (!png || !rgba || bytes < sizeof(signature))
        return -EINVAL;
    if (memcmp(png, signature, sizeof(signature)))
        return -EBADMSG;

    AImageDecoder *decoder = NULL;
    int status = AImageDecoder_createFromBuffer(png, bytes, &decoder);
    if (status != ANDROID_IMAGE_DECODER_SUCCESS || !decoder)
        return -EBADMSG;
    int result = -EBADMSG;
    const AImageDecoderHeaderInfo *info = AImageDecoder_getHeaderInfo(decoder);
    if (info && AImageDecoderHeaderInfo_getWidth(info) == MW &&
        AImageDecoderHeaderInfo_getHeight(info) == MH &&
        AImageDecoder_setAndroidBitmapFormat(decoder, ANDROID_BITMAP_FORMAT_RGBA_8888) ==
            ANDROID_IMAGE_DECODER_SUCCESS &&
        AImageDecoder_getMinimumStride(decoder) == ROW &&
        AImageDecoder_decodeImage(decoder, rgba, ROW, BYTES) == ANDROID_IMAGE_DECODER_SUCCESS) {
        /* PNG may declare alpha while every decoded sample is fully opaque.
         * No conversion, alpha repair or in-place channel exchange. */
        unsigned char a = 255;
        for (size_t i = 3; i < BYTES; i += 4)
            a &= rgba[i];
        if (a == 255)
            result = 0;
    }
    AImageDecoder_delete(decoder);
    return result;
}

static int valid_format(int32_t format)
{
    return format == WINDOW_FORMAT_RGBA_8888 || format == WINDOW_FORMAT_RGBX_8888;
}

int br_post(void *window, const unsigned char *rgba, unsigned id)
{
    (void)id;
    ANativeWindow *surface = window;
    if (!surface || !rgba)
        return -EINVAL;
    if (ANativeWindow_getWidth(surface) != 1080 || ANativeWindow_getHeight(surface) != 2400 ||
        !valid_format(ANativeWindow_getFormat(surface)))
        return -EINVAL;
    ANativeWindow_Buffer buffer = {0};
    int status = ANativeWindow_lock(surface, &buffer, NULL);
    if (status)
        return status < 0 ? status : -EIO;
    /* Even if the geometry changed between the query and the lock, balance
     * the lock exactly once. The public CPU API has no separate cancel. */
    int result = -EINVAL;
    if (buffer.width == 1080 && buffer.height == 2400 && valid_format(buffer.format) &&
        buffer.stride >= 1080 && buffer.bits)
        result = br_center(buffer.bits, (size_t)buffer.stride, rgba);
    status = ANativeWindow_unlockAndPost(surface);
    return status ? (status < 0 ? status : -EIO) : result;
}
