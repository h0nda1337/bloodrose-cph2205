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
#include "vk_events.h"
int main(void)
{
    start_events();
    atomic_store(&bind_phase,4);
    __android_log_write(ANDROID_LOG_ERROR,"BR_CONTROL","PVRSRV_ERROR_INVALID_PARAMS");
    NEED(atomic_load(&first_error)==3 && atomic_load(&first_phase)==4,"VM classification");
    emit_events();
    puts("BRVM classification OK");
    hal_open();
    hal_end();
    puts("BR_LINK_OK hardware=0");
    return 0;
}
