/* SPDX-License-Identifier: BSD-2-Clause */
#include "movie.h"
#include <limits.h>
#include <stdint.h>
#include <string.h>
#include "movie_sha.inc"

struct br_entry {
    uint32_t offset;
    uint32_t length;
    unsigned id;
};
#include "movie_table.inc"
_Static_assert(sizeof(br_entries) / sizeof(br_entries[0]) == 102, "Movie length mismatch");
_Static_assert(sizeof(br_zip_sha) == 65, "Expected lowercase hex SHA-256");

int br_movie_verify(const unsigned char *zip, size_t bytes)
{
    if (!zip || bytes != BR_ZIP_BYTES) return -1;
    struct hash256 state;
    char actual[65];
    hash_init(&state);
    hash_update(&state, zip, bytes);
    hash_final(&state, actual);
    return memcmp(actual, br_zip_sha, sizeof(actual)) == 0 ? 0 : -1;
}

int br_movie_frame(const unsigned char *verified_zip, size_t size, unsigned index,
                   const unsigned char **png, size_t *len, unsigned *id)
{
    if (png) *png = NULL;
    if (len) *len = 0;
    if (id) *id = UINT_MAX;
    if (!verified_zip || !png || !len || !id || size != BR_ZIP_BYTES || index >= 102)
        return -1;
    const struct br_entry *entry = &br_entries[index];
    if (entry->offset > size || entry->length > size - entry->offset ||
        entry->length < 45 || entry->id >= 102) return -1;
    const unsigned char *p = verified_zip + entry->offset;
    if (memcmp(p, "\x89PNG\r\n\x1a\n", 8) || memcmp(p + entry->length - 8, "IEND", 4))
        return -1;
    *png = p;
    *len = entry->length;
    *id = entry->id;
    return 0;
}
