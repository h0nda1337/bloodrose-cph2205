// SPDX-License-Identifier: Apache-2.0
// Linux user-mode AArch64 only. No Android dependencies or graphics devices.
#define _GNU_SOURCE 1
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <unistd.h>

enum { WIDTH = 720, SRC = WIDTH*4, DST = WIDTH*3, EDGE = 32, OFFSET = 16 };
void pack_source(const uint8_t *, uint8_t *);
void pack_linked(const uint8_t *, uint8_t *);
typedef void (*packer)(const uint8_t *, uint8_t *);
static const packer packers[2] = {pack_source, pack_linked};

static void reference(const uint8_t *row, uint8_t *rgb) {
    for (unsigned i = 0; i < WIDTH; ++i) {
        rgb[i*3] = row[i*4];
        rgb[i*3+1] = row[i*4+1];
        rgb[i*3+2] = row[i*4+2];
    }
}

static int check(const uint8_t *src, unsigned in_offset, unsigned out_offset) {
    _Alignas(16) uint8_t input[SRC + OFFSET + 2*EDGE], saved[sizeof(input)];
    _Alignas(16) uint8_t output[DST + OFFSET + 2*EDGE], expected[sizeof(output)];
    uint8_t *row = input + EDGE + in_offset;
    memset(input, 0x6a, sizeof(input));
    memcpy(row, src, SRC);
    memcpy(saved, input, sizeof(input));
    memset(expected, 0xb7, sizeof(expected));
    reference(row, expected + EDGE + out_offset);
    for (unsigned p=0; p<2; ++p) {
        memset(output, 0xb7, sizeof(output));
        packers[p](row, output + EDGE + out_offset);
        if (memcmp(output, expected, sizeof(output)) || memcmp(saved, input, sizeof(input))) return 1;
    }
    return 0;
}

static int guard(const uint8_t *row) {
    long page = sysconf(_SC_PAGESIZE);
    if (page < SRC) return 1;
    uint8_t *a = mmap(NULL, 5*page, PROT_NONE, MAP_PRIVATE|MAP_ANONYMOUS, -1, 0);
    if (a == MAP_FAILED || mprotect(a+page,page,PROT_READ|PROT_WRITE) ||
        mprotect(a+3*page,page,PROT_READ|PROT_WRITE)) return 1;
    uint8_t expected[DST];
    reference(row,expected);
    for (unsigned end=0; end<2; ++end) {
        uint8_t *src = a+page+(end ? page-SRC : 0);
        uint8_t *dst = a+3*page+(end ? page-DST : 0);
        memcpy(src,row,SRC);
        if (mprotect(a+page,page,PROT_READ)) return 1;
        for (unsigned p=0; p<2; ++p) {
            memset(dst,0xbd,DST);
            packers[p](src,dst);
            if (memcmp(dst,expected,DST)) return 1;
        }
        if (mprotect(a+page,page,PROT_READ|PROT_WRITE)) return 1;
    }
    return munmap(a,5*page) != 0;
}

int main(void) {
    uint8_t row[SRC];
    for (unsigned i=0; i<WIDTH; ++i) {
        uint8_t value = (uint8_t)(i*31+(i>>8));
        row[4*i] = value;
        row[4*i+1] = value ^ 0x55;
        row[4*i+2] = value ^ 0xaa;
        row[4*i+3] = value ^ 0xff;
    }
    if (guard(row)) return 1;
    for (unsigned round=0; round<2; ++round) {
        for (unsigned i=0; i<OFFSET; ++i)
            for (unsigned j=0; j<OFFSET; ++j)
                if (check(row,i,j)) return 2;
        for (unsigned x=0;x<WIDTH;++x) row[4*x+3] ^= 0xd3;
    }
    for (unsigned idx=0; idx<102*1612; ++idx) {
        if (fread(row,1,SRC,stdin) != SRC) return 3;
        if (check(row,idx%16,(idx/16)%16)) return 4;
    }
    if (fgetc(stdin) != EOF || ferror(stdin)) return 5;
    puts("ok 2 loops 512 synthetic rows 2 guard cases 164424 movie rows");
    return 0;
}
