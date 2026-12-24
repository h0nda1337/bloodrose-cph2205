/* SPDX-License-Identifier: MIT */
#include "br_layers.h"
#include "br_gpu_diag.h"
#include <dlfcn.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#include <pwd.h>
#include <grp.h>
static int check_owner(void) {
    FILE *f=fopen("/vendor/etc/ueventd.rc","re");
    if (!f) return 0;
    char path[64],perm[8],owner[24],group[24],extra;
    int n=fscanf(f,"%63s %7s %23s %23s %c",path,perm,owner,group,&extra);
    fclose(f);
    if (n!=4 || strcmp(path,"/dev/pvr_sync") || strcmp(perm,"0660") ||
        strcmp(owner,"root") || strcmp(group,"graphics")) return 0;
    char *end=NULL;
    long mode=strtol(perm,&end,8);
    struct passwd *pw=getpwnam(owner);
    if (!end || *end || mode!=0660 || !pw || pw->pw_uid!=0) return 0;
    struct group *grp=getgrnam(group);
    if (!grp || grp->gr_gid!=1003 || grp->gr_gid!=getgid()) return 0;
    printf("BRVM rule path=%s mode=%04lo uid=0 gid=%d\n",path,mode,getgid());
    return 1;
}
static void *check(const char *path,const char *symbol) {
    void *lib=dlopen(path,RTLD_NOW|RTLD_LOCAL);
    if (!lib) {
        printf("BRVM dlopen %s: %s\n",path,dlerror());
        return NULL;
    }
    void *api=dlsym(lib,symbol);
    if (!api) printf("BRVM missing %s\n",symbol);
    return api;
}
int main(void) {
    setvbuf(stdout,NULL,_IONBF,0);
    printf("BRVM Android14 uid=%d gid=%d\n",getuid(),getgid());
    if (getuid()!=1000 || getgid()!=1003 || !access("/dev/dri/renderD128",F_OK)) return 10;
    if (!check_owner()) return 18;
    br_compose_fn fn=(br_compose_fn)check("/vendor/lib64/libbr_gles.so","br_compose_v1");
    if (!fn) return 11;
    br_retained_fn retain=(br_retained_fn)check("/vendor/lib64/libbr_gles.so","br_compose_retained_v2");
    if (!retain) return 20;
    unsigned char data[16];
    memset(data,0xa5,sizeof(data));
    struct br_target t={.abi=BR_ABI,.count=1,.base=data,.length=sizeof(data),.width=2,.height=2,.stride=8,
        .layers={{.format=BR_SOLID,.opacity=1.f,.w=2,.h=2,.rgba={1,0,0,1}}}};
    for (int i=0;i<3;i++) if (fn(&t)!=BR_NO_DEVICE) return 12;
    struct br_retained receipt={.serial=7,.first=0,.limit=2};
    if (retain(&t,&receipt)!=BR_NO_DEVICE || receipt.serial || receipt.first || receipt.limit) return 21;
    puts("BRVM retained failure cleared");
    for (int i=0;i<16;i++) if (data[i]!=0xa5) return 13;
    puts("BRVM fallback=3 preserved=16");
    if (!check("/vendor/lib64/zink_dri.so","__driDriverGetExtensions_zink")) return 14;
    unsigned (*status)(void)=(unsigned(*)(void))check("/vendor/lib64/zink_dri.so","br_zink_status_v1");
    if (!status) return 15;
    unsigned code=status();
    printf("BRVM phase=%u detail=%u\n",code&31,code>>5);
    if (access("/vendor/lib64/libusc.so",F_OK)) {
        if ((code&31)!=BS_VK_DSO || (code>>5)!=30) return 16;
        puts("BRVM absent usc detected");
        return 0;
    }
    if (code!=br_info(BS_NODE,0) || !check("/vendor/lib64/hw/vulkan.mt6779.so","HMI")) return 17;
    unsigned (*query)(void)=(unsigned(*)(void))check("/vendor/lib64/zink_dri.so","br_zink_ahb_status_v1");
    if (!query || query()!=0u) return 19;
    puts("BRVM AHB no device status=0");
    puts("BRVM vendor elf linkage ok hardware=0");
    return 0;
}
