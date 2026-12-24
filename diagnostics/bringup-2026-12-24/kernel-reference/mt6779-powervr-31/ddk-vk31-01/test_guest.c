/* SPDX-License-Identifier: BSD-2-Clause */
/* Native simulation. No device accesses or modules. Link open/ioctl/syscall
 * only to the three mocks below, never install a test module on the host. */
#define main recovery_main
#include "init.c"
#undef main
#include <assert.h>
#include <sys/socket.h>
static int fault, hits;
int __wrap_open(const char *path,int flags,...)
{
    if (!strcmp(path, "/sys/class/power_supply/battery/capacity")) {
        errno = ENOENT;
        return -1;
    }
    assert(!strcmp(path,NODE) && flags==(O_RDWR|O_NOFOLLOW|O_CLOEXEC));
    if (fault==1) {
        errno=ENODEV;
        return -1;
    }
    return dup(1);
}
long __wrap_syscall(long nr,...)
{
    assert(nr==SYS_finit_module);
    errno=EPERM;
    return -1;
}
int __wrap_ioctl(int fd,unsigned long cmd,...)
{
    assert(fd>=0 && cmd==DRM_IOCTL_VERSION);
    ++hits;
    if (fault==2) {
        errno=EIO;
        return -1;
    }
    va_list ap;
    va_start(ap,cmd);
    struct drm_version *v=va_arg(ap,struct drm_version *);
    va_end(ap);
    assert(v->name_len>=4 && v->name && !v->date && !v->desc);
    memcpy(v->name, fault==4 ? "bad" : "pvr", 4);
    v->name_len=3;
    v->version_major=1;
    v->version_minor=13;
    v->version_patchlevel=fault==3 ? 0 : 5776728;
    return 0;
}
int main(void)
{
    int sv[2];
    struct br_result r;
    char good[]="format=3\npre=1\ndma=1\nirq=1\nfw=1\nsh=1\nboard=1\ncheck=1\n"
       "created=1\nsync=1\nloaded=1\nregistered=1\nfw_start=0\nfw_started=0\n"
       "initialise=0\nfirst_error=0\npower_err=0\npower_step=110\npower_fault=0\n"
       "power_uncertain=0\nup=1\ndown=1\nbvnc=0018003200d001f8\n";
    assert(ready(good) && !ready("") && !ready("format=3\npre=1\n"));
    int refused=0;
    for(char *p=strchr(good,'=');p;p=strchr(p+1,'=')) {
        char c=p[1];
        p[1]='9';
        if (!ready(good))
            refused++;
        p[1]=c;
    }
    assert(refused==17);
    assert(!bootstrap_ram_disk_name("sda") && !bootstrap_ram_disk_name("mmcblk0") &&
           bootstrap_ram_disk_name("loop0"));
    assert(!socketpair(AF_UNIX,SOCK_STREAM,0,sv));
    host_preflight_valid=1;
    lab_deadline=monotonic_ms()+4000;
    const char a[]="BRGPU4-VULKAN\n", b[]="BRGPU4-RETURN\n", c[]="BRGPU3-DRIVER\n";
    assert(write(sv[1],a,sizeof(a)-1)==(int)sizeof(a)-1 && !physical_read_transfer_command(sv[0]));
    assert(write(sv[1],c,sizeof(c)-1)==(int)sizeof(c)-1 && physical_read_transfer_command(sv[0])<0);
    assert(write(sv[1],b,sizeof(b)-1)==(int)sizeof(b)-1 && !physical_read_finish(sv[0]));
    for(fault=0;fault<=4;fault++){
        memset(&r,0,sizeof(r));
        drm_test(&r);
        assert(r.valid==(fault==0) && r.opened==(fault!=1));
        assert(r.err==(fault==1 ? ENODEV : fault==2 ? EIO : 0));
    }
    assert(hits==4);
    fault=0;
    assert(!run_stage(0,sv[0],&r) && r.err==EPERM);
    assert(!run_stage(-1,sv[0],&r) && !r.err && r.valid && r.opened);
    close(sv[0]);close(sv[1]);
    char sample[BR_VK_LIMIT]={0};
    for(unsigned i=0;i<10;i++) strcat(sample,milestones[i]);
    strcat(sample,BR_GOOD);
    size_t len=strlen(sample);
    struct vk_result ok={0};
    parse_vk(sample,len,&ok);
    assert(ok.valid && ok.stage==10 && !ok.err && ok.log_size==(int)len);
    for(size_t i=0;i<len;i++) {
        char prior=sample[i];
        sample[i]='?';
        struct vk_result bad={0};
        parse_vk(sample,len,&bad);
        assert(!bad.valid);
        sample[i]=prior;
    }
    for(int i=0;i<3;i++) {
        struct vk_result bad={.status=i==0,.sig=i==1,.setup=i==2};
        parse_vk(sample,len,&bad);
        assert(!bad.valid);
    }
    struct vk_result bad={0};
    sample[len/2]=0;
    parse_vk(sample,len,&bad);
    assert(!bad.valid && bad.log_error);
    printf("VK transcript bytes %zu, status, signal and setup mutations rejected\n",len);
    assert(report("format=%d\n",3)==0 && !strcmp(record,"format=3\n"));
    assert(report("%04100d",1)!=0);
    puts("OK 17 handoff rejections, DRM version and 4 errors, child isolation, driver USB and bounds");
    return 0;
}
