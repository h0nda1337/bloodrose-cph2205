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
            usleep(400000);
            puts("BRVM module ready");
        }
    }
out:
    reboot(RB_POWER_OFF);
    for (;;) pause();
}
