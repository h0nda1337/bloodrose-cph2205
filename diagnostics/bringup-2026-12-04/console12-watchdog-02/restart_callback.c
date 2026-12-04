/* SPDX-License-Identifier: BSD-2-Clause
 * Production callback source only. Local harness never links/executes this file.
 * Exactly ordinary restart: no mode string, BCB, filesystem or partition writes.
 */
#ifndef _GNU_SOURCE
#define _GNU_SOURCE 1
#endif
#include "watchdog.h"
#include <sys/syscall.h>
#include <linux/reboot.h>
#include <unistd.h>
void br_wd_normal_restart(void *unused,enum br_wd_reason why,int error){
    (void)unused;(void)why;(void)error;
    syscall(SYS_reboot,LINUX_REBOOT_MAGIC1,LINUX_REBOOT_MAGIC2,LINUX_REBOOT_CMD_RESTART,0);
    /* A returned reboot is a failure. Never exit actual PID1 on accidental use. */
    if(getpid()>1)_exit(BR_WD_RESTART_RETURNED);
    for(;;)pause();
}
