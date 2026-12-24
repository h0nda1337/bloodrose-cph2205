"""Offline, unprivileged LP64 UAPI and mock first-open validation. No device access."""
from pathlib import Path
import tempfile, subprocess, os
here=Path(__file__).resolve().parent
source=(here/'power_gpu.h').read_text()
hdr=Path.home()/'mesa-gm9446-lab/fresh-two/libdrm-2.4.125/include'
assert os.geteuid()!=0 and (hdr/'drm/drm.h').is_file()
code=r'''
#define _GNU_SOURCE
#include <drm/drm.h>
#include <unistd.h>
#include <stdio.h>
#include <stdint.h>
#include <stddef.h>
#include <fcntl.h>
#include <stdlib.h>
#include <string.h>
#include <sys/wait.h>
#include <sys/stat.h>
#include <sys/sysmacros.h>
#include <errno.h>
#include <assert.h>
static int test, made, removed, waited, ticks;
static int br_nodes_expected(dev_t *s){*s=makedev(10,1);return test==1;}
static int phase_guard(void){return test!=2;}
static int bootstrap_verify_disk_inventory(void){return test==3;}
static int br_gpu_configured(void){return test==9;}
static int volume_failure(int x){errno=x;return -1;}
static int64_t monotonic_ms(void){return test==11 && ticks++?24000:0;}
static void lab_pause(int time){if(time==600)waited++;else assert(time==20);usleep(1000);}
static int fake_node(const char *p,int m,dev_t d){
   assert(!strcmp(p,"/dev/br-gpu-init") && m==(S_IFCHR|0600) && d==makedev(226,128));
   if (test==4){errno=EEXIST;return -1;}
   made++;return 0;
}
static int fake_unlink(const char *path){assert(!strcmp(path,"/dev/br-gpu-init")&&made==1);removed++;return 0;}
static int stat_fake(struct stat *s){s->st_uid=s->st_gid=0;s->st_mode=S_IFCHR|0600;s->st_rdev=makedev(226,test==5?0:128);return 0;}
static int fake_open(int flags){assert(flags==(O_RDWR|O_NOFOLLOW|O_CLOEXEC));if(test==11)usleep(400000);return test==6?-1:35;}
static int fake_version(int fd,unsigned int cmd,void *arg){
    assert(fd==35 && cmd==DRM_IOCTL_VERSION);
    struct drm_version *v=(struct drm_version *)arg;
    assert(v->name_len==23);
    memcpy(v->name,"pvr",4);v->name_len=3;v->version_major=1;v->version_minor=13;
    v->version_patchlevel=(test==8)?0:5776728;
    return test==7?-1:0;
}
static int bootstrap_read_small(const char *path,char *p,size_t n,int flags){
    assert(!strcmp(path,"/sys/module/pvrsrvkm/parameters/bloodrose")&&!flags);
    snprintf(p,n,"\nfw_start=1\nfw_started=%d\ninitialise=%d\npower_step=%d\n",test!=10,test!=12,test==13?1:110);return 0;
}
#define getpid() 1
#define getuid() 0
#define geteuid() 0
#define mknod(a,b,c) fake_node(a,b,c)
#define lstat(a,b) stat_fake(b)
#define fstat(a,b) stat_fake(b)
#define open(a,b) fake_open(b)
#define close(a) ((a)==35?0:1)
#define unlink(a) fake_unlink(a)
#define ioctl(a,b,c) fake_version(a,b,c)
''' + source[source.index('struct br_pvr_version {'):source.index('static int br_gpu_start(void)')] + r'''
_Static_assert(BR_PVR_VERSION==DRM_IOCTL_VERSION,"ioctl");
_Static_assert(sizeof(struct br_pvr_version)==sizeof(struct drm_version),"DRM size");
_Static_assert(offsetof(struct br_pvr_version,name)==offsetof(struct drm_version,name),"name offset");
_Static_assert(offsetof(struct br_pvr_version,name_len)==offsetof(struct drm_version,name_len),"length offset");
_Static_assert(offsetof(struct br_pvr_version,patch)==offsetof(struct drm_version,version_patchlevel),"patch offset");
int main(void){
    for(test=0;test<=13;++test){
        made=removed=waited=ticks=0;
        int ok=!br_pvr_open_once();
        if(test==11)while(waitpid(-1,NULL,0)>0){}
        assert(ok==(test==0));
        assert(made==removed && made==(test==0||test>=5));
        assert(waited==(test==0||test==9||test==10||test>=12));
    }
    puts("LP64 DRM ABI verified. 1 accepted, 13 rejected. No device access.");
    return 0;
}
'''
with tempfile.TemporaryDirectory() as scratch:
    exe=Path(scratch)/'check'
    subprocess.run(['cc','-I',str(hdr),'-Wall','-Werror','-Wextra','-O2','-fno-strict-aliasing','-x','c','-','-o',exe],
                    input=code,text=True,check=True,timeout=25)
    subprocess.run([exe],check=True,timeout=5)
