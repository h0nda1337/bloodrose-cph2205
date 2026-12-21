/* Compile both headers into one host program and reconstruct each byte on demand. */
#include <stdio.h>
#include <string.h>
#include <misc_seed.h>
#include <user_seed.h>

_Static_assert(BR_MISC_BYTES == 33554432U && BR_USER_BYTES == BR_MISC_BYTES, "Image size");
_Static_assert(BR_MISC_BLOCK_SIZE == 4096U && BR_USER_BLOCK_SIZE == BR_MISC_BLOCK_SIZE, "Block size");
_Static_assert(BR_MISC_BLOCK_COUNT == 8192U && BR_USER_BLOCK_COUNT == 8192U, "Geometry");

static unsigned char image[BR_MISC_BYTES];
static const unsigned char zero[BR_MISC_BLOCK_SIZE];
static unsigned int previous;

static int append(unsigned int i, unsigned int number, const unsigned char *block)
{
    if (number >= BR_MISC_BLOCK_COUNT || (i && number <= previous) ||
        !memcmp(block, zero, sizeof zero))
        return 1;
    memcpy(image + number * BR_MISC_BLOCK_SIZE, block, sizeof zero);
    previous = number;
    return 0;
}

int main(int argc, char **argv)
{
    if (argc != 2 || !strcmp(BR_MISC_SHA256, BR_USER_SHA256) ||
        !strcmp(BR_MISC_UUID, BR_USER_UUID) || strcmp(BR_MISC_LABEL, BR_USER_LABEL))
        return 1;
    if (!strcmp(argv[1], "misc")) {
        for (unsigned int i = 0; i < BR_MISC_DATA_COUNT; ++i)
            if (append(i, br_misc_blocks[i].number, br_misc_blocks[i].bytes))
                return 1;
    } else if (!strcmp(argv[1], "user")) {
        for (unsigned int i = 0; i < BR_USER_DATA_COUNT; ++i)
            if (append(i, br_user_blocks[i].number, br_user_blocks[i].bytes))
                return 1;
    } else {
        return 1;
    }
    return fwrite(image, 1, sizeof image, stdout) != sizeof image || fflush(stdout);
}
