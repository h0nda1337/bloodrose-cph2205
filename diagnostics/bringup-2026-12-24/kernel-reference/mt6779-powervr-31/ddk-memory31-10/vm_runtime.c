/* SPDX-License-Identifier: MIT
 * QEMU ARM virt. No physical transport and no graphics device provided.
 */
#include <sys/wait.h>
#include "vk_runtime.h"
static int try_child(const char *app)
{
    pid_t pid=fork();
    if (!pid) vk_exec(app,1);
    int status=0;
    if (pid<0 || waitpid(pid,&status,0)!=pid) return -1;
    return WIFEXITED(status)?WEXITSTATUS(status):128+WTERMSIG(status);
}
static void run(void)
{
    char model[80]={0};
    if (mount("proc","/proc","proc",MS_NOSUID|MS_NOEXEC|MS_NODEV,NULL) ||
        mount("sysfs","/sys","sysfs",MS_NOSUID|MS_NOEXEC|MS_NODEV,NULL) ||
        access("/sys/class/drm/renderD128",F_OK)==0) { puts("BRVM mounts failed"); return; }
    /* Device tree strings are NUL-terminated binary properties. */
    int model_fd=open("/sys/firmware/devicetree/base/model",O_RDONLY|O_NOFOLLOW|O_CLOEXEC);
    if (model_fd<0 || read(model_fd,model,sizeof(model))!=sizeof("linux,dummy-virt") ||
        memcmp(model,"linux,dummy-virt",sizeof("linux,dummy-virt"))) {
        puts("BRVM model failed"); return;
    }
    close(model_fd);
    if (setup_minimal_dev() || vk_stddev()) { puts("BRVM dev failed"); return; }
    int rc=vk_unpack();
    printf("BRVM unpack=%d\n",rc);
    if (rc) return;
    int reject=try_child("/system/bin/br_vk");
    int link=try_child("/system/bin/vm_link");
    int zink=try_child("/system/bin/rose-egl");
    printf("BRVM mesa_without_node=%d\n",zink);
    printf("BRVM reject=%d link=%d hardware=0\n",reject,link);
}
int main(void)
{
    if (getpid()!=1 || getuid()!=0) return 1;
    mkdir("/dev",0755);
    mknod("/dev/console",S_IFCHR|0600,makedev(5,1));
    int tty=open("/dev/console",O_RDWR|O_NOCTTY);
    if (tty>=0) {dup2(tty,0);dup2(tty,1);dup2(tty,2);}
    setvbuf(stdout,NULL,_IONBF,0);
    puts("BRVM runtime");
    run();
    reboot(RB_POWER_OFF);
    for (;;) pause();
}
