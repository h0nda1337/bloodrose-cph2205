/* SPDX-License-Identifier: MIT
 * QEMU only. Stop at the Android hardware module interface, no physical GPU. */
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <unistd.h>
#include <vulkan/vulkan.h>
static void die(const char *why, int result)
{
    fprintf(stderr,"BR_LINK_FAIL step=%s result=%d\n",why,result);
    _exit(1);
}
#define NEED(expr,name) do { if (!(expr)) die(name,-1); } while (0)
#include "hal.h"
int main(void)
{
    hal_open();
    hal_end();
    puts("BR_LINK_OK hardware=0");
    return 0;
}
