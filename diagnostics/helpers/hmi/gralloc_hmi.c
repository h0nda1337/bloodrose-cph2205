#include "bloodrose_private_identity.h"
// SPDX-License-Identifier: BSD-2-Clause
// Copyright (c) 2026 h0nda1337
/* Loader-only identity/closure probe. No HMI or framebuffer method invoked.
 * dlopen/dlclose may run ELF dependency constructors/destructors: not a claim
 * that third-party library code has no side effects. Never run on host/ColorOS.
 */
#define _GNU_SOURCE
#include <dlfcn.h>
#include <errno.h>
#include <fcntl.h>
#include <limits.h>
#include <link.h>
#include <linux/magic.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <sys/statfs.h>
#include <sys/types.h>
#include <sys/utsname.h>
#include <time.h>
#include <unistd.h>
static int utc_syntax(const char *value)
{
    static const char shape[] = "0000-00-00T00:00:00Z";
    for (size_t index = 0; index < sizeof(shape) - 1; ++index) {
        if (shape[index] == '0') {
            if (value[index] < '0' || value[index] > '9')
                return 0;
        } else if (value[index] != shape[index]) {
            return 0;
        }
    }
    return 1;
}

static int canonical_preflight(const char *text, size_t count)
{
    static const char prefix[] = "BLOODROSE_HOST_PREFLIGHT_V1\n"
        "model=CPH2205\nserial=" BLOODROSE_EXPECTED_SERIAL "\nnormal_boot_completed=1\n"
        "battery_percent=";
    static const char suffix[] = "observed_utc=";
    const char *cursor, *end = text + count;
    unsigned int battery = 0, digits = 0;
    if (count <= sizeof(prefix) - 1 || memcmp(text, prefix, sizeof(prefix) - 1))
        return 0;
    cursor = text + sizeof(prefix) - 1;
    if (*cursor == '0')
        return 0;
    while (cursor < end && *cursor >= '0' && *cursor <= '9') {
        if (++digits > 3)
            return 0;
        battery = battery * 10 + (unsigned int)(*cursor++ - '0');
    }
    if (!digits || battery < 20 || battery > 100 || cursor == end || *cursor++ != '\n')
        return 0;
    if ((size_t)(end - cursor) != sizeof(suffix) - 1 + 20 + 1 ||
        memcmp(cursor, suffix, sizeof(suffix) - 1))
        return 0;
    cursor += sizeof(suffix) - 1;
    /* Syntax only: freshness belongs to the validated host/PID1 contract. */
    return utc_syntax(cursor) && cursor[20] == '\n';
}

static int lab_context_valid(void)
{
    struct utsname kernel;
    struct statfs filesystem;
    struct stat info;
    struct timespec now;
    char text[4096];
    int fd, count;
    if (geteuid() != 0 || getppid() != 1 || uname(&kernel) ||
        strcmp(kernel.release, "6.6.89-cph2205-lab-gebbf6177d5ae-dirty") ||
        clock_gettime(CLOCK_MONOTONIC, &now) || now.tv_sec < 0 || now.tv_sec >= 45)
        return 0;
    /* TMPFS_MAGIC is shared by tmpfs/devtmpfs, not mount provenance. */
    if (statfs("/dev", &filesystem) || filesystem.f_type != TMPFS_MAGIC ||
        statfs("/sys", &filesystem) || filesystem.f_type != SYSFS_MAGIC)
        return 0;
    fd = open("/host-preflight.txt", O_RDONLY | O_CLOEXEC | O_NOFOLLOW);
    if (fd < 0)
        return 0;
    if (fstat(fd, &info) || !S_ISREG(info.st_mode) || info.st_size <= 0 || info.st_size > 4096) {
        close(fd);
        return 0;
    }
    count = (int)read(fd, text, sizeof(text));
    close(fd);
    if (count != info.st_size)
        return 0;
    return canonical_preflight(text, (size_t)count);
}

#define PREFIX "/payload/gralloc-hmi"
#define MODULE_PATH PREFIX "/module/gralloc.default.so"
#include "hmi_abi.h"

/* SPDX-License-Identifier: BSD-2-Clause
 * Copyright (c) 2026 h0nda1337
 * Small SHA-256 implementation for fixed read-only payload identity checks.
 */
struct hash256 {
    uint32_t h[8];
    uint64_t total;
    unsigned char block[64];
    size_t used;
};
static uint32_t rotr32(uint32_t x, unsigned int n) { return (x >> n) | (x << (32-n)); }
static void hash_block(struct hash256 *s, const unsigned char *b)
{
    static const uint32_t k[64] = {
        0x428a2f98,0x71374491,0xb5c0fbcf,0xe9b5dba5,0x3956c25b,0x59f111f1,0x923f82a4,0xab1c5ed5,
        0xd807aa98,0x12835b01,0x243185be,0x550c7dc3,0x72be5d74,0x80deb1fe,0x9bdc06a7,0xc19bf174,
        0xe49b69c1,0xefbe4786,0x0fc19dc6,0x240ca1cc,0x2de92c6f,0x4a7484aa,0x5cb0a9dc,0x76f988da,
        0x983e5152,0xa831c66d,0xb00327c8,0xbf597fc7,0xc6e00bf3,0xd5a79147,0x06ca6351,0x14292967,
        0x27b70a85,0x2e1b2138,0x4d2c6dfc,0x53380d13,0x650a7354,0x766a0abb,0x81c2c92e,0x92722c85,
        0xa2bfe8a1,0xa81a664b,0xc24b8b70,0xc76c51a3,0xd192e819,0xd6990624,0xf40e3585,0x106aa070,
        0x19a4c116,0x1e376c08,0x2748774c,0x34b0bcb5,0x391c0cb3,0x4ed8aa4a,0x5b9cca4f,0x682e6ff3,
        0x748f82ee,0x78a5636f,0x84c87814,0x8cc70208,0x90befffa,0xa4506ceb,0xbef9a3f7,0xc67178f2,
    };
    uint32_t w[64], a=s->h[0], c=s->h[2], b0=s->h[1], d=s->h[3], e=s->h[4], f=s->h[5], g=s->h[6], h=s->h[7];
    for (unsigned int i=0;i<16;i++) w[i]=(uint32_t)b[i*4]<<24|(uint32_t)b[i*4+1]<<16|(uint32_t)b[i*4+2]<<8|b[i*4+3];
    for (unsigned int i=16;i<64;i++) {
        uint32_t x=w[i-15], y=w[i-2];
        w[i]=w[i-16]+(rotr32(x,7)^rotr32(x,18)^(x>>3))+w[i-7]+(rotr32(y,17)^rotr32(y,19)^(y>>10));
    }
    for (unsigned int i=0;i<64;i++) {
        uint32_t t1=h+(rotr32(e,6)^rotr32(e,11)^rotr32(e,25))+((e&f)^(~e&g))+k[i]+w[i];
        uint32_t t2=(rotr32(a,2)^rotr32(a,13)^rotr32(a,22))+((a&b0)^(a&c)^(b0&c));
        h=g;g=f;f=e;e=d+t1;d=c;c=b0;b0=a;a=t1+t2;
    }
    s->h[0]+=a;s->h[1]+=b0;s->h[2]+=c;s->h[3]+=d;s->h[4]+=e;s->h[5]+=f;s->h[6]+=g;s->h[7]+=h;
}
static void hash_init(struct hash256 *s)
{
    *s=(struct hash256){.h={0x6a09e667,0xbb67ae85,0x3c6ef372,0xa54ff53a,0x510e527f,0x9b05688c,0x1f83d9ab,0x5be0cd19}};
}
static void hash_update(struct hash256 *s, const unsigned char *b, size_t n)
{
    s->total+=n;
    while(n) {
        size_t take=64-s->used;if(take>n)take=n;
        memcpy(s->block+s->used,b,take);s->used+=take;b+=take;n-=take;
        if(s->used==64){hash_block(s,s->block);s->used=0;}
    }
}
static void hash_final(struct hash256 *s,char output[65])
{
    static const char hex[]="0123456789abcdef";
    uint64_t bits=s->total*8;
    s->block[s->used++]=0x80;
    if(s->used>56){memset(s->block+s->used,0,64-s->used);hash_block(s,s->block);s->used=0;}
    memset(s->block+s->used,0,56-s->used);
    for(unsigned int i=0;i<8;i++)s->block[56+i]=(unsigned char)(bits>>(56-i*8));
    hash_block(s,s->block);
    for(unsigned int i=0;i<32;i++){unsigned int x=(s->h[i/4]>>(24-(i%4)*8))&255;output[i*2]=hex[x>>4];output[i*2+1]=hex[x&15];}
    output[64]=0;
}

struct fixed_file { const char *path; size_t bytes; const char *sha256; };
static const struct fixed_file fixed_files[] = {
    {PREFIX "/bin/linker64", 2052376, "e8f52fbe91d5fb71b964bafe6d821ba4ed9903cead5a271ee2656ee67a2f188e"},
    {PREFIX "/lib64/bootstrap/libc.so", 1231680, "44f78e917c5b100416be2132a82e493fb7fda92e49507635b6c5f1e9b0b073af"},
    {PREFIX "/lib64/bootstrap/libdl.so", 136608, "26bc3f69c2e51373c44bfee4c22451d2e12dab3cae5e61af361e2eb72141e763"},
    {PREFIX "/lib64/bootstrap/libm.so", 331656, "ff780dcc9008e05eefb5a2b11cf2277c25a5a30b55070a3984626dbb75d96de9"},
    {PREFIX "/lib64/libbase.so", 337400, "188a33ecdc02576493364d1ede322f4e54045210e0deeac089991eff05150b47"},
    {PREFIX "/lib64/libc++.so", 819944, "fd8158583a6ada70c7ac30347c1583de8dc77f529ca7124cb3e10d593a35236c"},
    {PREFIX "/lib64/libcutils.so", 140616, "31f32628ef5e3e1a8d26b9393650929e042b00e51ca596aa86054a58c643a77a"},
    {PREFIX "/lib64/liblog.so", 136016, "e8e9f129a36a6c0145d08574a6b80731bdd63e38fc7d24432c85f67974c263cc"},
    {PREFIX "/module/gralloc.default.so", 20080, "f9b387b03fd430cc6635cf87b5355a31136d683bf5c10131a438e37c1960fb6c"},
};
#define FIXED_FILE_COUNT (sizeof(fixed_files)/sizeof(*fixed_files))

static int fixed_file_valid(const struct fixed_file *spec)
{
    struct stat info;
    struct hash256 hash;
    unsigned char block[16384];
    char hex[65];
    size_t total=0;
    ssize_t n;
    int fd=open(spec->path,O_RDONLY|O_CLOEXEC|O_NOFOLLOW);
    if(fd<0)return 0;
    if(fstat(fd,&info)||!S_ISREG(info.st_mode)||info.st_size<0||
       (uint64_t)info.st_size!=spec->bytes){close(fd);return 0;}
    hash_init(&hash);
    while((n=read(fd,block,sizeof(block)))>0){
        if((size_t)n>spec->bytes-total){close(fd);return 0;}
        hash_update(&hash,block,(size_t)n);total+=(size_t)n;
    }
    close(fd);
    if(n<0||total!=spec->bytes)return 0;
    hash_final(&hash,hex);
    return !strcmp(hex,spec->sha256);
}

static int same_module_address(const void *address)
{
    Dl_info info;
    char path[PATH_MAX];
    return address&&dladdr(address,&info)&&info.dli_fname&&realpath(info.dli_fname,path)&&!strcmp(path,MODULE_PATH);
}

static int printable_string(const char *text,size_t maximum)
{
    if(!same_module_address(text))return 0;
    size_t size=strnlen(text,maximum);
    if(!size||size==maximum)return 0;
    for(size_t i=0;i<size;i++)if((unsigned char)text[i]<32||(unsigned char)text[i]>126)return 0;
    return 1;
}

struct closure_check { unsigned int seen[FIXED_FILE_COUNT]; unsigned int total; int rejected; };
static int check_loaded_object(struct dl_phdr_info *info,size_t size,void *data)
{
    struct closure_check *check=data;
    char path[PATH_MAX];
    (void)size;
    if(!info->dlpi_name||!info->dlpi_name[0]){check->rejected=1;return 1;}
    if(!strcmp(info->dlpi_name,"[vdso]")||!strcmp(info->dlpi_name,"linux-vdso.so.1"))return 0;
    if(!realpath(info->dlpi_name,path)){check->rejected=1;return 1;}
    if(!strcmp(path,PREFIX "/bin/gralloc-hmi"))return 0;
    for(unsigned int i=0;i<FIXED_FILE_COUNT;i++)if(!strcmp(path,fixed_files[i].path)){
        if(++check->seen[i]!=1){check->rejected=1;return 1;}
        check->total++;return 0;
    }
    check->rejected=1;return 1;
}

static int inspect_hmi(const hw_module_t *module)
{
    if(!same_module_address(module)||module->tag!=HARDWARE_MODULE_TAG||
       module->module_api_version!=1||module->hal_api_version!=0||
       !printable_string(module->id,32)||strcmp(module->id,"gralloc")||
       !printable_string(module->name,128)||!printable_string(module->author,128)||
       !same_module_address(module->methods)||!same_module_address((const void *)module->methods->open))
        return 0;
    printf("gralloc_hmi_tag=0x%08x\ngralloc_hmi_module_api=0x%04x\ngralloc_hmi_hal_api=0x%04x\n"
           "gralloc_hmi_id=%s\ngralloc_hmi_name=%s\ngralloc_hmi_author=%s\n"
           "gralloc_hmi_open_pointer=present-not-called\n",module->tag,module->module_api_version,module->hal_api_version,
           module->id,module->name,module->author);
    return 1;
}

int main(void)
{
    void *library;
    const hw_module_t *module;
    struct closure_check check={0};
    int result=0;
    setvbuf(stdout,NULL,_IONBF,0);
    puts("BLOODROSE_GRALLOC_HMI_V1 scope=Bionic loader and HMI only; no HAL method call, framebuffer open, allocation or post");
    if(!lab_context_valid()){puts("gralloc_hmi_context=rejected");return 77;}
    for(unsigned int i=0;i<FIXED_FILE_COUNT;i++)if(!fixed_file_valid(&fixed_files[i])){
        printf("gralloc_hmi_payload_index=%u\ngralloc_hmi_payload=rejected\n",i);return 78;
    }
    if(!lab_context_valid()){puts("gralloc_hmi_preload_deadline=rejected");return 77;}
    dlerror();
    library=dlopen(MODULE_PATH,RTLD_NOW|RTLD_LOCAL);
    if(!library){puts("gralloc_hmi_dlopen=failed\ngralloc_hmi_complete=no");return 79;}
    puts("gralloc_hmi_dlopen=success\ngralloc_hmi_loader_flags=NOW|LOCAL");
    dlerror();module=(const hw_module_t *)dlsym(library,"HMI");
    if(dlerror()||!inspect_hmi(module)){puts("gralloc_hmi_identity=rejected");result=80;}
    if(!result){
        dl_iterate_phdr(check_loaded_object,&check);
        if(check.rejected||check.total!=FIXED_FILE_COUNT){puts("gralloc_hmi_loaded_closure=rejected");result=81;}
        for(unsigned int i=0;!result&&i<FIXED_FILE_COUNT;i++)if(check.seen[i]!=1)result=81;
    }
    /* Only unload the handle; no HMI dso assignment, module/device method call. */
    if(dlclose(library)){puts("gralloc_hmi_dlclose=failed");result=82;}
    else puts("gralloc_hmi_dlclose=success");
    if(!lab_context_valid()){puts("gralloc_hmi_post_context=rejected");return 77;}
    if(!result)printf("gralloc_hmi_verified_payloads=%u\ngralloc_hmi_loaded_closure=verified\n"
       "gralloc_hmi_module_operations=0\ngralloc_hmi_framebuffer_operations=0\n"
       "gralloc_hmi_buffer_operations=0\ngralloc_hmi_complete=yes\n",(unsigned int)FIXED_FILE_COUNT);
    else puts("gralloc_hmi_complete=no");
    return result;
}
