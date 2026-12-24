/* SPDX-License-Identifier: MIT
 * The caller has verified the recovery initramfs. There is no persistent root.
 * Only place preselected, verified, immutable files at compiled paths.
 */
#include <grp.h>
#include <sys/prctl.h>
#include <sys/resource.h>

#include <zlib.h>
struct br_asset {
    const char *to, *hash;
    unsigned long compressed, size;
    mode_t mode;
};
#include "vk_files.h"

static int vk_unpack_file(int archive, const struct br_asset *a)
{
    int err=5, fd=-1;
    unsigned char *input=malloc(a->compressed), *plain=malloc(a->size);
    if (!input || !plain) goto out;
    size_t done=0;
    while (done<a->compressed) {
        ssize_t n=read(archive,input+done,a->compressed-done);
        if (n<0 && errno==EINTR) continue;
        if (n<=0) goto out;
        done+=(size_t)n;
    }
    unsigned long size=a->size, packed=a->compressed;
    err=6;
    if (uncompress2(plain,&size,input,&packed)!=Z_OK ||
        size!=a->size || packed!=a->compressed) goto out;
    err=7;
    fd=open(a->to,O_CREAT|O_EXCL|O_NOFOLLOW|O_CLOEXEC|O_RDWR,0400);
    if (fd<0) goto out;
    done=0;
    while (done<a->size) {
        ssize_t n=write(fd,plain+done,a->size-done);
        if (n<0 && errno==EINTR) continue;
        if (n<=0) goto out;
        done+=(size_t)n;
    }
    err=8;
    if (verify_file(fd,a->size,a->hash) || fchmod(fd,a->mode)) goto out;
    err=0;
out:
    if (fd>=0 && close(fd)) err=9;
    free(plain);
    free(input);
    return err;
}
static int vk_unpack(void)
{
    struct statfs fs;
    if (statfs("/", &fs) || (fs.f_type!=TMPFS_MAGIC && fs.f_type!=RAMFS_MAGIC))
        return 1;
    int fd=open("/fixtures/vk-runtime",O_RDONLY|O_CLOEXEC|O_NOFOLLOW);
    if (fd<0) return 2;
    int rc=3;
    if (verify_file(fd,VK_ARCHIVE_BYTES,VK_ARCHIVE_SHA)) goto out;
    rc=4;
    for (size_t i=0; i<sizeof(br_dirs)/sizeof(br_dirs[0]); ++i)
        if (mkdir(br_dirs[i],0755) || chmod(br_dirs[i],0755)) goto out;
    for (size_t i=0; i<sizeof(br_files)/sizeof(br_files[0]); ++i) {
        rc=vk_unpack_file(fd,&br_files[i]);
        if (rc) goto out;
    }
    if (lseek(fd,0,SEEK_CUR)!=VK_ARCHIVE_BYTES) rc=10;
out:
    close(fd);
    return rc;
}

/* No block devices, no binder, no shell, no network tools. Only a private
 * graphics group can open the supplied render and fence nodes. */
static int vk_grant(const char *path, unsigned int a, unsigned int b)
{
    struct stat st;
    if (lstat(path,&st) || !S_ISCHR(st.st_mode) || st.st_rdev!=makedev(a,b))
        return -1;
    return chown(path,0,1003) || chmod(path,0660);
}
static int vk_stddev(void)
{
    return vk_grant("/dev/null",1,3) || vk_grant("/dev/zero",1,5) ||
           vk_grant("/dev/random",1,8) || vk_grant("/dev/urandom",1,9);
}

static __attribute__((noreturn)) void vk_exec(const char *app, int output)
{
    struct rlimit limit={0,0};
    char *const args[]={(char *)app,NULL};
    char *const env[]={
        "ANDROID_ROOT=/system","ANDROID_RUNTIME_ROOT=/apex/com.android.runtime",
        "PATH=/system/bin","LANG=C",NULL
    };
    int in=open("/dev/null",O_RDONLY|O_CLOEXEC);
    if (in<0 || output<0 || dup2(in,0)<0 || dup2(output,1)<0 || dup2(output,2)<0) _exit(120);
    if (close_range(3,~0U,0) || chdir("/") || setrlimit(RLIMIT_CORE,&limit) ||
        prctl(PR_SET_NO_NEW_PRIVS,1,0,0,0) || setgroups(0,NULL) ||
        setresgid(1003,1003,1003) || setresuid(2000,2000,2000) ||
        getuid()!=2000 || geteuid()!=2000 || getgid()!=1003 || getegid()!=1003)
        _exit(121);
    execve(app,args,env);
    _exit(122);
}
