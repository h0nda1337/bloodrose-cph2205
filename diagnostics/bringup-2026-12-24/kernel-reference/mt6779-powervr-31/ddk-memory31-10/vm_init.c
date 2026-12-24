/* SPDX-License-Identifier: BSD-2-Clause */
/* Boot inside ARM virt, no PowerVR node. Exercise actual module initialization. */
#define _GNU_SOURCE
#include <sys/sysmacros.h>
#include <sys/syscall.h>
#include <sys/reboot.h>
#include <sys/stat.h>
#include <sys/mount.h>
#include <unistd.h>
#include <errno.h>
#include <stdio.h>
#include <fcntl.h>
#include <string.h>
#include <stdlib.h>
int main(void)
{
    if (getpid()!=1 || getuid()!=0) return 3;
    mkdir("/dev",0755);
    mknod("/dev/console",S_IFCHR|0600,makedev(5,1));
    int tty=open("/dev/console",O_RDWR|O_NOCTTY);
    if (tty>=0) {dup2(tty,1);dup2(tty,2);}
    setvbuf(stdout,NULL,_IONBF,0);
    puts("BRVM pid1");
    mkdir("/proc",0755);
    mkdir("/sys",0755);
    if (mount("proc","/proc","proc",0,NULL) || mount("sysfs","/sys","sysfs",0,NULL) ||
        access("/sys/firmware/devicetree/base/soc/mfg_lorne@13000000",F_OK)==0)
        goto out;
    int fd=open("/pvrsrvkm.ko",O_RDONLY|O_CLOEXEC);
    printf("BRVM driver fd=%d\n",fd);
    if (fd>=0) {
        int rc=syscall(SYS_finit_module,fd,"",0);
        int e=rc?errno:0;
        printf("BRVM finit_module=%d errno=%d\n",rc,e);
        close(fd);
        if (!rc) {
            int p=open("/sys/module/pvrsrvkm/parameters/bloodrose",O_RDONLY);
            char txt[1024]={0};
            if (p>=0 && read(p,txt,sizeof(txt)-1)>0)
                printf("BRVM trace\n%s",txt);
            if (p>=0) close(p);
            int mf=open("/sys/module/pvrsrvkm/parameters/br_memory", O_RDONLY|O_CLOEXEC);
            char mtxt[1024]={0};
            static const char zero[]="op_pmr=0\nerr_pmr=0\nop_locked=0\nerr_locked=0\nop_map=0\nerr_map=0\nop_reserve=0\nerr_reserve=0\nop_pages=0\nerr_pages=0\nop_import=0\nerr_import=0\nop_export=0\nerr_export=0\nop_context=0\nerr_context=0\nop_ta3d=0\nerr_ta3d=0\nop_tq=0\nerr_tq=0\nop_xrsv=0\nerr_xrsv=0\nop_xmap=0\nerr_xmap=0\nop_rsv2=0\nerr_rsv2=0\nop_map2=0\nerr_map2=0\nbr_calls=0\nbr_rejects=0\nbr_mm=0\nbr_pages=0\nhead_group=0\nhead_cmd=0\nhead_in=0\nhead_out=0\nhead_err=0\ntail_group=0\ntail_cmd=0\ntail_in=0\ntail_out=0\ntail_err=0\nsvc_good=0\nsvc_retry=0\nsvc_fail=0\nsvc_first=0\nsvc_last=0\nsvc_mem=0\nsvc_gpu=0\nsvc_okid=0\nsvc_cpu=0\nsvc_cpuerr=0\n";
            if (mf<0 || read(mf,mtxt,sizeof(mtxt)-1)!=(ssize_t)sizeof(zero)-1 || strcmp(mtxt,zero)) {
                puts("BRVM counters failed");
                goto out;
            }
            close(mf);
            puts("BRVM memory counters zero");
            usleep(400000);
            puts("BRVM module ready");
        }
    }
out:
    reboot(RB_POWER_OFF);
    for (;;) pause();
}
