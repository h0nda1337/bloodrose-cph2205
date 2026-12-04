/* SPDX-License-Identifier: BSD-2-Clause: exact static predicate with mock reads only. */
#ifndef _GNU_SOURCE
#define _GNU_SOURCE 1
#endif
#include <sys/types.h>
#include <unistd.h>
#include <fcntl.h>
#include <stdio.h>
#include <string.h>
#include <stdlib.h>
static const unsigned char *data;static size_t bytes;
static int mock_open(const char *p,int f,...){(void)p;(void)f;return 99;}
static ssize_t mock_read(int fd,void *out,size_t size){if(fd!=99||bytes>size)abort();memcpy(out,data,bytes);return (ssize_t)bytes;}
static int mock_close(int fd){return fd==99?0:-1;}
#define open mock_open
#define read mock_read
#define close mock_close
#ifdef BR_EXPECT_OLD
#include "../console12-watchdog-01/watchdog.c"
#else
#include "watchdog.c"
#endif
#undef open
#undef read
#undef close
int main(void){
    struct item{const char *s;size_t n;int wanted;}cases[]={
        {"kernel",6,1},{"kernel\n",7,1},{"kernel\0",7,1},{"kernel\0\0",8,0},
        {"ker\0nel",7,0},{"kernel\0x",8,0},{"kernelX",7,0},{"kernel \0",8,0},
        {"kernel\n\0",8,0},{" kernel",7,0},{"",0,0},{"kernel\r\n",8,0},{"kernel\nx",8,0}};
    unsigned checked=0;int nul=0;
    for(unsigned i=0;i<sizeof(cases)/sizeof(*cases);++i){data=(const unsigned char *)cases[i].s;bytes=cases[i].n;int expected=cases[i].wanted;
#ifdef BR_EXPECT_OLD
        if(i==2)expected=0;
#endif
        int got=exact_text("/proc/self/attr/current","kernel");if(got!=expected)abort();if(i==2)nul=got;++checked;
    }
    printf("{\"exact_text_cases\":%u,\"kernel_NUL_accepted\":%s,\"embedded_or_double_NUL_rejected\":true}\n",checked,nul?"true":"false");return 0;
}
