/* SPDX-License-Identifier: BSD-2-Clause */
#include "watchdog.h"
#include <errno.h>
#include <stdio.h>
static int calls;
static void terminal(void *p,enum br_wd_reason why,int e){(void)p;(void)why;(void)e;++calls;}
int main(void){
    uint64_t now=br_wd_now_ns();struct br_wd_config c={.absolute_deadline_ns=now+200000000,.ready_deadline_ns=now+50000000,.reviewed_direct_boot=1,.terminal=terminal};
    struct br_wd_handle h;int e=br_wd_arm(&c,&h);
    if(e!=EPERM||h.pid!=-1||calls)return 1;
    if(br_wd_arm(&c,&h)!=EALREADY||h.pid!=-1||calls)return 1;
    puts("{\"production_guard_wrong_PID1_rejected\":true,\"children_spawned\":0,\"callbacks\":0}");return 0;
}
