/* Host test of the generated C representation. No files or device paths opened here. */
#include <stdio.h>
#include <string.h>
#include "apexdata_seed.h"

_Static_assert(BR_APEX_BYTES == 8388608U, "Image size");
_Static_assert(BR_APEX_BLOCK_SIZE == 4096U, "Block size");
_Static_assert(BR_APEX_BLOCK_COUNT * BR_APEX_BLOCK_SIZE == BR_APEX_BYTES, "Geometry");
static unsigned char image[BR_APEX_BYTES];
static const unsigned char zero[BR_APEX_BLOCK_SIZE];

int main(void)
{
    for (unsigned int i = 0; i < BR_APEX_DATA_COUNT; ++i) {
        const struct br_apex_block *block = &br_apex_blocks[i];
        if (block->number >= BR_APEX_BLOCK_COUNT ||
            (i && br_apex_blocks[i - 1].number >= block->number) ||
            !memcmp(block->bytes, zero, sizeof zero))
            return 1;
        memcpy(image + block->number * BR_APEX_BLOCK_SIZE, block->bytes, sizeof zero);
    }
    return fwrite(image, 1, sizeof image, stdout) != sizeof image || fflush(stdout);
}
