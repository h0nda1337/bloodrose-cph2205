// SPDX-License-Identifier: BSD-2-Clause
/* Linux host API mocks; no actual dlopen or hardware call is made. */
#define main audited_hmi_main
#define open(...) fake_open(__VA_ARGS__)
#define read fake_read
#define close fake_close
#define fstat fake_fstat
#define geteuid fake_geteuid
#define getppid fake_getppid
#define uname fake_uname
#define clock_gettime fake_clock_gettime
#define statfs(...) fake_statfs(__VA_ARGS__)
#define realpath fake_realpath
#define dlopen fake_dlopen
#define dlclose fake_dlclose
#define dlsym fake_dlsym
#define dladdr fake_dladdr
#define dlerror fake_dlerror
#define dl_iterate_phdr fake_dl_iterate_phdr
#include "gralloc_hmi.c"
#undef main
#undef open
#undef read
#undef close
#undef fstat
#undef geteuid
#undef getppid
#undef uname
#undef clock_gettime
#undef statfs
#undef realpath
#undef dlopen
#undef dlclose
#undef dlsym
#undef dladdr
#undef dlerror
#undef dl_iterate_phdr
#include <assert.h>
#include <stdarg.h>
extern int open(const char *,int,...);
extern ssize_t read(int,void *,size_t);
extern int close(int);
extern int fstat(int,struct stat *);
static const char *scenario;
static char preflight[512],longname[129];
static int current_index=-1,payload_opens,dlopens,dlcloses,hal_calls,dlsyms,clock_calls,corrupted;
static hw_module_t fake_module;
static hw_module_methods_t fake_methods;
static int is_case(const char *s){return !strcmp(scenario,s);}
static int forbidden_hal_open(const struct hw_module_t *m,const char *name,struct hw_device_t **dev){(void)m;(void)name;(void)dev;hal_calls++;assert(!"HAL open must never be called");return -1;}
static void fixture(void){
    /* PRIVATE_PREFLIGHT_INSERTED */
    fake_methods.open=forbidden_hal_open;
    fake_module=(hw_module_t){.tag=HARDWARE_MODULE_TAG,.module_api_version=1,.id="gralloc",.name="Mock gralloc",.author="Mock author",.methods=&fake_methods};
    if(is_case("bad-tag"))fake_module.tag^=1;
    if(is_case("bad-module-api"))fake_module.module_api_version=0x100;
    if(is_case("bad-hal-api"))fake_module.hal_api_version=1;
    if(is_case("bad-id"))fake_module.id="audio";
    if(is_case("null-methods"))fake_module.methods=NULL;
    if(is_case("null-open"))fake_methods.open=NULL;
    if(is_case("bad-name"))fake_module.name="Fake\nmarker";
    if(is_case("long-name")){memset(longname,'X',128);longname[128]=0;fake_module.name=longname;}
}
int fake_open(const char *p,int flags,...){
    assert((flags&O_ACCMODE)==O_RDONLY);
    if(!strcmp(p,"/host-preflight.txt"))return 10000;
    for(unsigned int i=0;i<FIXED_FILE_COUNT;i++)if(!strcmp(p,fixed_files[i].path)){
        char path[4096];snprintf(path,sizeof(path),"%s%s",LOCAL_RUNTIME,p+strlen(PREFIX));current_index=(int)i;
        payload_opens++;if(is_case("missing-file")&&i==0){errno=ENOENT;return -1;}return open(path,flags);
    }
    assert(!"unexpected file open");return -1;
}
ssize_t fake_read(int fd,void *buffer,size_t capacity){
    if(fd==10000){size_t n=strlen(preflight);assert(n<=capacity);memcpy(buffer,preflight,n);return (ssize_t)n;}
    ssize_t n=read(fd,buffer,capacity);
    if(is_case("bad-payload-sha")&&current_index==0&&!corrupted&&n>0){((unsigned char*)buffer)[0]^=1;corrupted=1;}
    return n;
}
int fake_close(int fd){return fd==10000?0:close(fd);}
int fake_fstat(int fd,struct stat *s){
    if(fd==10000){memset(s,0,sizeof(*s));s->st_mode=S_IFREG;s->st_size=(off_t)strlen(preflight);return 0;}
    int rc=fstat(fd,s);if(is_case("bad-payload-size")&&current_index==0)s->st_size++;return rc;
}
uid_t fake_geteuid(void){return is_case("nonroot")?1000:0;}
pid_t fake_getppid(void){return is_case("wrong-parent")?2:1;}
int fake_uname(struct utsname *u){memset(u,0,sizeof(*u));strcpy(u->release,is_case("wrong-kernel")?"4.19.191+":"6.6.89-cph2205-lab-gebbf6177d5ae-dirty");return 0;}
int fake_clock_gettime(clockid_t id,struct timespec *t){assert(id==CLOCK_MONOTONIC);clock_calls++;t->tv_sec=is_case("expired")||(is_case("post-deadline")&&clock_calls>=3)?45:1;t->tv_nsec=0;return 0;}
int fake_statfs(const char *p,struct statfs *s){memset(s,0,sizeof(*s));s->f_type=is_case("bad-filesystem")?0:!strcmp(p,"/dev")?TMPFS_MAGIC:SYSFS_MAGIC;return 0;}
char *fake_realpath(const char *p,char *out){assert(strlen(p)<PATH_MAX);strcpy(out,p);return out;}
void *fake_dlopen(const char *p,int flags){assert(!strcmp(p,MODULE_PATH)&&flags==(RTLD_NOW|RTLD_LOCAL));dlopens++;return is_case("dlopen-fail")?NULL:(void*)1;}
int fake_dlclose(void *h){assert(h==(void*)1);dlcloses++;return is_case("dlclose-fail")?-1:0;}
void *fake_dlsym(void *h,const char *name){assert(h==(void*)1&&!strcmp(name,"HMI"));dlsyms++;return is_case("missing-HMI")?NULL:&fake_module;}
char *fake_dlerror(void){return is_case("dlsym-error")&&dlsyms?"mock error":NULL;}
int fake_dladdr(const void *address,Dl_info *info){(void)address;memset(info,0,sizeof(*info));info->dli_fname=is_case("wrong-HMI-origin")?PREFIX "/module/other.so":MODULE_PATH;return 1;}
int fake_dl_iterate_phdr(int (*fn)(struct dl_phdr_info *,size_t,void *),void *data){
    struct dl_phdr_info i={.dlpi_name=PREFIX "/bin/gralloc-hmi"};if(fn(&i,sizeof(i),data))return 1;
    i.dlpi_name="[vdso]";if(fn(&i,sizeof(i),data))return 1;
    for(unsigned int n=0;n<FIXED_FILE_COUNT;n++){
        if(n==0&&is_case("missing-loaded"))continue;
        i.dlpi_name=fixed_files[n].path;if(fn(&i,sizeof(i),data))return 1;
    }
    if(is_case("extra-loaded")||is_case("duplicate-loaded")){
        i.dlpi_name=is_case("extra-loaded")?"/vendor/lib64/other.so":fixed_files[0].path;return fn(&i,sizeof(i),data);
    }
    return 0;
}
int main(int argc,char **argv){
    assert(argc==2);scenario=argv[1];fixture();
    if(is_case("hash-stdin")){
        unsigned char buf[7];char hex[65];ssize_t n;struct hash256 h;hash_init(&h);
        while((n=read(0,buf,sizeof(buf)))>0)hash_update(&h,buf,(size_t)n);
        assert(n==0);hash_final(&h,hex);puts(hex);return 0;
    }
    int rc=audited_hmi_main();
    if(is_case("good"))assert(rc==0&&payload_opens==FIXED_FILE_COUNT&&dlopens==1&&dlcloses==1);
    else assert(rc!=0);
    if(is_case("bad-payload-sha")||is_case("bad-payload-size")||is_case("missing-file"))assert(dlopens==0);
    assert(hal_calls==0);printf("HOST_PASS=%s rc=%d dlopens=%d dlcloses=%d hal_calls=0\n",scenario,rc,dlopens,dlcloses);return 0;
}
