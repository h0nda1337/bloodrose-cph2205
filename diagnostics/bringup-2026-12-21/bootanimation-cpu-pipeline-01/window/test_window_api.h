/* SPDX-License-Identifier: Apache-2.0 */
#ifndef BR_WINDOW_HOST_TEST
#error Mock declarations are only for the test process
#endif
#ifndef BR_WINDOW_TEST_API_H
#define BR_WINDOW_TEST_API_H
#include <stdint.h>
#include <stddef.h>
typedef struct AImageDecoder AImageDecoder;
typedef struct AImageDecoderHeaderInfo AImageDecoderHeaderInfo;
enum { ANDROID_BITMAP_FORMAT_RGBA_8888 = 1, ANDROID_IMAGE_DECODER_SUCCESS = 0 };
int AImageDecoder_createFromBuffer(const void *, size_t, AImageDecoder **);
void AImageDecoder_delete(AImageDecoder *);
const AImageDecoderHeaderInfo *AImageDecoder_getHeaderInfo(const AImageDecoder *);
int32_t AImageDecoderHeaderInfo_getWidth(const AImageDecoderHeaderInfo *);
int32_t AImageDecoderHeaderInfo_getHeight(const AImageDecoderHeaderInfo *);
int AImageDecoder_setAndroidBitmapFormat(AImageDecoder *, int32_t);
size_t AImageDecoder_getMinimumStride(AImageDecoder *);
int AImageDecoder_decodeImage(AImageDecoder *, void *, size_t, size_t);

enum { WINDOW_FORMAT_RGBA_8888 = 1, WINDOW_FORMAT_RGBX_8888 = 2 };
typedef struct ANativeWindow ANativeWindow;
typedef struct ARect ARect;
typedef struct {
    int32_t width, height, stride, format;
    void *bits;
    uint32_t reserved[6];
} ANativeWindow_Buffer;
int32_t ANativeWindow_getWidth(ANativeWindow *);
int32_t ANativeWindow_getHeight(ANativeWindow *);
int32_t ANativeWindow_getFormat(ANativeWindow *);
int32_t ANativeWindow_lock(ANativeWindow *, ANativeWindow_Buffer *, ARect *);
int32_t ANativeWindow_unlockAndPost(ANativeWindow *);
#endif
