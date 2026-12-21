/* SPDX-License-Identifier: BSD-2-Clause */
#ifndef BLOODROSE_SHA256_LIBCRYPTO_H
#define BLOODROSE_SHA256_LIBCRYPTO_H
#include <stddef.h>

#ifdef __ANDROID__
/* Private Android system ABI. The builder pins the donor DSO and its exported function. */
extern unsigned char *SHA256(const unsigned char *, size_t, unsigned char *);
#else
#include <openssl/sha.h>
#endif

static int br_crypto_sha256_hex(const unsigned char *data, size_t size, char output[65])
{
    static const char hex[] = "0123456789abcdef";
    unsigned char digest[32] = {0};
    if (SHA256(data, size, digest) != digest)
        return -1;
    for (size_t i = 0; i < sizeof digest; ++i) {
        output[2*i] = hex[digest[i] >> 4];
        output[2*i + 1] = hex[digest[i] & 15];
    }
    output[64] = '\0';
    return 0;
}
#endif
