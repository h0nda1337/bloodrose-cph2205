/* SPDX-License-Identifier: MIT
 * #31j. Keep the lk simpledrm scanout on card0. Open the signed module
 * and both firmware blobs from the pinned recovery archive alone.
 */
#include <sys/syscall.h>
#define BR_MFG_MODULE "/fixtures/pvrsrvkm.ko"
#define BR_MFG_FW "/lib/firmware/rgx.fw"
#define BR_MFG_SH "/lib/firmware/rgx.sh"
#define BR_MFG_SHA "95d7c53979b71bad89610abfb7cc69a87d145efeffad8f1c2c3f9718337ef892"
#define BR_FW_SHA "d73b5960cdf1bfaaeffa2661cc52f68caae333c0cb942c0d04e2609a7f0a0023"
#define BR_SH_SHA "c0b4b7ba2735c269d071c830b56119fee28e600d89ec679ce5c791fc7ef4ed1b"
#define BR_RENDER "/sys/class/drm/renderD128"
#define BR_GPU_CARD "/sys/class/drm/card1"
#define BR_SYNC "/sys/class/misc/pvr_sync"
static int br_file_fd(const char *name, off_t bytes, const char *expected)
{
    int fd=open(name,O_RDONLY|O_NOFOLLOW|O_CLOEXEC);
    if (fd<0) return -1;
    struct stat st;
    if (fstat(fd,&st) || !S_ISREG(st.st_mode) || (st.st_mode&07777)!=0400 ||
        st.st_uid || st.st_gid || st.st_size!=bytes || st.st_nlink!=1) {
        close(fd);
        return volume_failure(EINVAL);
    }
    unsigned char buf[8192];
    char out[65];
    struct hash256 hash;
    hash_init(&hash);
    for (off_t pos=0;pos<bytes;) {
        size_t n=bytes-pos<(off_t)sizeof(buf)?(size_t)(bytes-pos):sizeof(buf);
        ssize_t got=pread(fd,buf,n,pos);
        if (got<0 && errno==EINTR) continue;
        if (got<=0 || (size_t)got>n) {
            close(fd);
            return volume_failure(EIO);
        }
        hash_update(&hash,buf,(size_t)got);
        pos+=got;
    }
    hash_final(&hash,out);
    if (strcmp(out,expected)) {
        close(fd);
        return volume_failure(EBADMSG);
    }
    return fd;
}
static int br_gpu_link(const char *path, const char *suffix)
{
    char target[320];
    ssize_t n=readlink(path,target,sizeof(target));
    size_t l=strlen(suffix);
    return n>0 && (size_t)n<sizeof(target) && (size_t)n>=l && !memcmp(target+n-l,suffix,l);
}
static int br_nodes_expected(dev_t *sync)
{
    struct stat card,render,extra;
    dev_t a,b;
    if (volume_device(BR_GPU_CARD "/dev",&a) || a!=makedev(226,1) ||
        volume_device(BR_RENDER "/dev",&b) || b!=makedev(226,128) ||
        volume_device(BR_SYNC "/dev",sync) || major(*sync)!=10 || minor(*sync)>255 ||
        !br_gpu_link(BR_RENDER "/device/driver","/bus/platform/drivers/pvrsrvkm") ||
        !br_gpu_link(BR_RENDER "/device/of_node","/soc/mfg_lorne@13000000") ||
        stat(BR_GPU_CARD "/device",&card) || stat(BR_RENDER "/device",&render) ||
        !S_ISDIR(card.st_mode) || card.st_dev!=render.st_dev || card.st_ino!=render.st_ino ||
        !lstat("/sys/class/drm/card2",&extra) || errno!=ENOENT ||
        !lstat("/sys/class/drm/renderD129",&extra) || errno!=ENOENT)
        return volume_failure(ENODEV);
    return 0;
}
static int br_gpu_configured(void)
{
    const char *const markers[]={
        "format=3\n","\npre=1\n","\ndma=1\n","\nirq=1\n","\nfw=1\n","\nsh=1\n",
        "\nboard=1\n","\ncheck=1\n","\ncreated=1\n","\nsync=1\n","\nloaded=1\n",
        "\nregistered=1\n","\nfirst_error=0\n","\npower_err=0\n",
        "\npower_fault=0\n","\npower_uncertain=0\n","\nbvnc=0018003200d001f8\n"
    };
    char buf[1536];
    if (bootstrap_read_small("/sys/module/pvrsrvkm/parameters/bloodrose",buf,sizeof(buf),0))
        return -1;
    for (size_t i=0;i<sizeof(markers)/sizeof(markers[0]);i++)
        if (!strstr(buf,markers[i])) return volume_failure(ENODEV);
    return 0;
}
/* Match the first DRM open in the working probe-22 while the verified
 * firmware is still available in the private recovery filesystem. There
 * is no retained file descriptor or extra device node in Android. */
struct br_pvr_version {
    int major,minor,patch;
    size_t name_len;
    char *name;
    size_t date_len;
    char *date;
    size_t desc_len;
    char *desc;
};
_Static_assert(sizeof(struct br_pvr_version)==64 && sizeof(void *)==8,"DRM LP64 ABI");
#define BR_PVR_VERSION _IOWR('d',0x00,struct br_pvr_version)
static int br_pvr_open_once(void)
{
    const char path[]="/dev/br-gpu-init";
    struct stat st;
    dev_t expected=makedev(226,128);
    dev_t sync;
    if (getpid()!=1 || getuid() || geteuid() || !phase_guard() ||
        br_nodes_expected(&sync) || bootstrap_verify_disk_inventory())
        return volume_failure(EPERM);
    if (mknod(path,S_IFCHR|0600,expected)) return -1;
    pid_t probe=fork();
    if (!probe) {
        if (lstat(path,&st) || !S_ISCHR(st.st_mode) || st.st_rdev!=expected ||
            st.st_uid || st.st_gid || (st.st_mode&07777)!=0600) _exit(1);
        int fd=open(path,O_RDWR|O_CLOEXEC|O_NOFOLLOW);
        if (fd<0) _exit(2);
        char name[24]={0};
        struct br_pvr_version v={.name_len=sizeof(name)-1,.name=name};
        int ok=!fstat(fd,&st) && S_ISCHR(st.st_mode) && st.st_rdev==expected &&
            !ioctl(fd,BR_PVR_VERSION,&v) && v.major==1 && v.minor==13 &&
            v.patch==5776728 && v.name_len==3 && !strcmp(name,"pvr");
        _exit(!close(fd) && ok ? 0 : 3);
    }
    int err=0;
    if (probe<0) err=errno;
    else {
        int64_t start=monotonic_ms();
        for (;;) {
            int status=0;
            pid_t done=waitpid(probe,&status,WNOHANG);
            if (done==probe) {
                if (!WIFEXITED(status) || WEXITSTATUS(status)) err=ENODEV;
                break;
            }
            if (done<0 && errno!=EINTR) { err=errno; break; }
            int64_t now=monotonic_ms();
            if (start<0 || now<start || now-start>=23000 || !phase_guard()) {
                kill(probe,SIGKILL);
                err=ETIMEDOUT;
                break;
            }
            lab_pause(20);
        }
    }
    if (unlink(path)) return -1;
    if (err) return volume_failure(err);
    lab_pause(600);
    char buf[1536];
    if (!phase_guard() || br_gpu_configured() || br_nodes_expected(&sync) ||
        bootstrap_read_small("/sys/module/pvrsrvkm/parameters/bloodrose",buf,sizeof(buf),0) ||
        !strstr(buf,"\nfw_start=1\n") || !strstr(buf,"\nfw_started=1\n") ||
        !strstr(buf,"\ninitialise=1\n") || !strstr(buf,"\npower_step=110\n"))
        return volume_failure(ENODEV);
    return 0;
}
static int br_gpu_start(void)
{
    struct stat absent;
    dev_t display,sync;
    if (getpid()!=1 || getuid() || geteuid() || !phase_guard() ||
        physical_lk_card(&display) ||
        !lstat("/sys/module/pvrsrvkm",&absent) || errno!=ENOENT ||
        !lstat(BR_GPU_CARD,&absent) || errno!=ENOENT ||
        !lstat(BR_RENDER,&absent) || errno!=ENOENT)
        return volume_failure(EPERM);
    int fw=br_file_fd(BR_MFG_FW,118784,BR_FW_SHA);
    if (fw<0) return -1;
    if (close(fw)) return -1;
    fw=br_file_fd(BR_MFG_SH,153072,BR_SH_SHA);
    if (fw<0) return -1;
    if (close(fw)) return -1;
    int module=br_file_fd(BR_MFG_MODULE,2467905,BR_MFG_SHA);
    if (module<0) return -1;
    pid_t loader=fork();
    if (!loader) {
        int rc=syscall(SYS_finit_module,module,"",0);
        _exit(rc?1:0);
    }
    int error=errno;
    close(module);
    if (loader<0) return volume_failure(error);
    int64_t now=monotonic_ms();
    const int64_t limit=now+23000;
    for (;;) {
        int status=0;
        pid_t done=waitpid(loader,&status,WNOHANG);
        if (done==loader) {
            if (!WIFEXITED(status) || WEXITSTATUS(status)) return volume_failure(EIO);
            break;
        }
        if (done<0 && errno!=EINTR) return -1;
        now=monotonic_ms();
        if (now<0 || now>=limit || !phase_guard()) {
            kill(loader,SIGKILL);
            return volume_failure(ETIMEDOUT);
        }
        lab_pause(25);
    }
    if (!phase_guard() || physical_lk_card(&display) || br_gpu_configured() ||
        br_nodes_expected(&sync)) return volume_failure(ENODEV);
    return br_pvr_open_once();
}
/* Run in the existing Android ueventd preparer under its normal policy.
 * card1 is checked but never explicitly published by the preparer. */
static int br_graphics_device(const char *path,dev_t rdev)
{
    const char label[]="u:object_r:gpu_device:s0";
    const mode_t mode=0660;
    struct stat st;
    if (bootstrap_create_context(label)) return -1;
    int error=mknod(path,S_IFCHR|mode,rdev)?errno:0;
    if (bootstrap_create_context(NULL) && !error) error=errno;
    if (error) return volume_failure(error);
    if (chown(path,0,1003) || chmod(path,mode) || lstat(path,&st) ||
        !S_ISCHR(st.st_mode) || st.st_rdev!=rdev || st.st_uid || st.st_gid!=1003 ||
        (st.st_mode&07777)!=mode || bootstrap_xattr(path,label)) return volume_failure(EINVAL);
    return 0;
}
static int br_gpu_devices(void)
{
    dev_t sync;
    if (br_nodes_expected(&sync) || br_graphics_device("/dev/dri/renderD128",makedev(226,128)) ||
        br_graphics_device("/dev/pvr_sync",sync)) return -1;
    return 0;
}
