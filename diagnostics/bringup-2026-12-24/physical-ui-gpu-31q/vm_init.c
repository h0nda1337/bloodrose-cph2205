/* SPDX-License-Identifier: MIT */
#define _GNU_SOURCE
#include <fcntl.h>
#include <sys/wait.h>
#include <sys/mount.h>
#include <sys/reboot.h>
#include <sys/sysmacros.h>
#include <sys/stat.h>
#include <unistd.h>
#include <grp.h>
#include <stdio.h>
static int enter(void) {
    unsigned long flags=MS_NOEXEC|MS_NODEV|MS_NOSUID;
    if (mount("proc","/proc","proc",flags,0)||mount("sysfs","/sys","sysfs",flags,0)) return 80;
    if (mknod("/dev/null",S_IFCHR|0666,makedev(1,3))||mknod("/dev/zero",S_IFCHR|0666,makedev(1,5))||
        mknod("/dev/random",S_IFCHR|0444,makedev(1,8))||mknod("/dev/urandom",S_IFCHR|0444,makedev(1,9))) return 81;
    pid_t pid=fork();
    if (pid<0) return 82;
    if (!pid) {
        if (setgroups(0,NULL)||setresgid(1003,1003,1003)||setresuid(1000,1000,1000)) _exit(83);
        char *argv[]={"/vendor/bin/hw/rose-link",NULL};
        char *env[]={"MESA_LOADER_DRIVER_OVERRIDE=zink","LIBGL_DRIVERS_PATH=/vendor/lib64","GALLIUM_THREAD=0",NULL};
        execve(argv[0],argv,env);perror("execve");_exit(84);
    }
    int status=0;
    if (waitpid(pid,&status,0)!=pid) return 85;
    return WIFEXITED(status)?WEXITSTATUS(status):128+WTERMSIG(status);
}
int main(void) {
    if (getpid()!=1 || getuid()!=0) return 1;
    umask(0);
    mknod("/dev/console",S_IFCHR|0600,makedev(5,1));
    int fd=open("/dev/console",O_RDWR|O_NOCTTY);
    if (fd>=0) {dup2(fd,0);dup2(fd,1);dup2(fd,2);}
    setvbuf(stdout,NULL,_IONBF,0);
    printf("BRVM exit=%d\n",enter());
    reboot(RB_POWER_OFF);
    for (;;) pause();
}
