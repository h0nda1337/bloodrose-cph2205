/* SPDX-License-Identifier: BSD-2-Clause */
#ifndef BLOODROSE_SOURCE_MOVIE_H
#define BLOODROSE_SOURCE_MOVIE_H
#include <stddef.h>

#ifdef __cplusplus
extern "C" {
#endif

/* Call once before sharing the read-only mapping with workers. Returns zero
 * only for the original donor ZIP, including the directory and descriptor. */
int br_movie_verify(const unsigned char *zip, size_t bytes);

/* The same verified mapping must stay immutable and alive through the last
 * consumer. index is the playback slot (0..101). id is the numeric filename
 * suffix (0..60,100,101,61..99). The result borrows the PNG in the mapping.
 * No allocation, decoding, shared cursor or implicit wrap. Zero on success. */
int br_movie_frame(const unsigned char *verified_zip, size_t size, unsigned index,
                   const unsigned char **png, size_t *len, unsigned *id);

#ifdef __cplusplus
}
#endif
#endif
