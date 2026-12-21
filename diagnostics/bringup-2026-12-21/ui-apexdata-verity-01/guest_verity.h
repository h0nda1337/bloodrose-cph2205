/* Only linked into the AArch64 diskless QEMU guest. No arguments or device selection. */
#include <linux/fsverity.h>
#include <linux/fs.h>
#include <sys/ioctl.h>
#include <sys/xattr.h>
#define BR_APEX_PATH "/br-de-apexdata"
#define BR_SEED_NODE "/br-private-ram/seed"
_Static_assert(BR_APEX_BYTES == 8388608U && BR_APEX_BLOCK_SIZE == 4096U &&
               BR_APEX_BLOCK_COUNT == 2048U && BR_APEX_DATA_COUNT == 6, "wrong RAM profile");

/* Check every block before the first write, and verify the whole device afterwards. */
static int br_apex_verify(int fd, int seeded)
{
    unsigned char buf[BR_APEX_BLOCK_SIZE];
    static const unsigned char zeros[BR_APEX_BLOCK_SIZE];
    struct hash256 sum;
    char digest[65];
    hash_init(&sum);
    for (unsigned i = 0; i < BR_APEX_BLOCK_COUNT; ++i) {
        if (pread(fd, buf, sizeof(buf), (off_t)i * BR_APEX_BLOCK_SIZE) != (ssize_t)sizeof(buf))
            return volume_failure(EIO);
        if (!seeded && memcmp(buf, zeros, sizeof(buf)))
            return volume_failure(EBUSY);
        hash_update(&sum, buf, sizeof(buf));
    }
    hash_final(&sum, digest);
    return seeded && strcmp(digest, BR_APEX_SHA256) ? volume_failure(EIO) : 0;
}

static int br_apex_seed(void)
{
    dev_t disk;
    struct stat st;
    if (getpid()!=1 || getppid()!=0 || runtime_guest_identity() || bootstrap_verify_disk_inventory() ||
        !volume_same_path("/sys/class/block/ram0","/sys/devices/virtual/block/ram0") ||
        !volume_same_path("/sys/dev/block/1:0","/sys/devices/virtual/block/ram0") ||
        volume_device("/sys/class/block/ram0/dev", &disk) || disk != makedev(1, 0) ||
        mkdir("/br-private-ram", 0700) || mkdir(BR_APEX_PATH, 0700) ||
        mount("tmpfs","/br-private-ram","tmpfs",MS_NOSUID|MS_NOEXEC,"size=16k,mode=0700,noswap") ||
        mknod(BR_SEED_NODE,S_IFBLK|0600,disk) || lstat(BR_SEED_NODE,&st) ||
        !S_ISBLK(st.st_mode) || st.st_rdev!=disk || st.st_uid || st.st_nlink!=1)
        return volume_failure(EPERM);
    int fd=open(BR_SEED_NODE,O_RDWR|O_EXCL|O_CLOEXEC|O_NOFOLLOW);
    if (fd<0) return -1;
    uint64_t bytes=0;
    int problem=0;
    if (fstat(fd,&st) || !S_ISBLK(st.st_mode) || st.st_rdev!=disk ||
        ioctl(fd,BLKGETSIZE64,&bytes) || bytes!=BR_APEX_BYTES || br_apex_verify(fd,0))
        problem=EINVAL;
    for (unsigned i=0; !problem && i<BR_APEX_DATA_COUNT; ++i) {
        const struct br_apex_block *p=&br_apex_blocks[i];
        if (p->number>=BR_APEX_BLOCK_COUNT || (i && p->number<=br_apex_blocks[i-1].number) ||
            pwrite(fd,p->bytes,sizeof(p->bytes),(off_t)p->number*BR_APEX_BLOCK_SIZE)!=(ssize_t)sizeof(p->bytes))
            problem=EIO;
    }
    if (!problem && (fsync(fd) || br_apex_verify(fd,1))) problem=EIO;
    if (close(fd) || problem) return volume_failure(problem ? problem : EIO);
    if (mount(BR_SEED_NODE,BR_APEX_PATH,"ext4",MS_NODEV|MS_NOSUID|MS_NOEXEC,"errors=remount-ro") ||
        unlink(BR_SEED_NODE) || umount2("/br-private-ram",0) || rmdir("/br-private-ram"))
        return -1;
    runtime_log("vm-ram0-8m-verified-ext4",0);
    return 0;
}

static int br_apex_probe(void)
{
    struct statfs fs;
    struct statvfs options;
    struct stat st;
    const unsigned long mask=ST_RDONLY|ST_NOSUID|ST_NODEV|ST_NOEXEC;
    if (statfs(BR_APEX_PATH,&fs) || fs.f_type!=0xef53 ||
        statvfs(BR_APEX_PATH,&options) || (options.f_flag & mask)!=(mask & ~ST_RDONLY) ||
        lstat(BR_APEX_PATH,&st) || !S_ISDIR(st.st_mode) || st.st_dev!=makedev(1,0) ||
        st.st_uid || st.st_gid || (st.st_mode & 07777)!=0711)
        return volume_failure(EINVAL);
    static const char probe[]=BR_APEX_PATH "/.br-verity-check";
    static const unsigned char data[]="guest fs-verity probe";
    int fd=open(probe,O_WRONLY|O_CREAT|O_NOFOLLOW|O_EXCL|O_CLOEXEC,0600);
    if (fd<0 || bootstrap_write_all(fd,data,sizeof(data)) || fsync(fd) || close(fd)) return -1;
    fd=open(probe,O_RDONLY|O_NOFOLLOW|O_CLOEXEC);
    struct fsverity_enable_arg arg={.version=1,.hash_algorithm=FS_VERITY_HASH_ALG_SHA256,.block_size=4096};
    union { uint64_t alignment; unsigned char buf[sizeof(struct fsverity_digest)+64]; } storage={0};
    struct fsverity_digest *hash=(struct fsverity_digest *)(void *)storage.buf;
    hash->digest_size=64;
    if (fd<0 || ioctl(fd,FS_IOC_ENABLE_VERITY,&arg) || ioctl(fd,FS_IOC_MEASURE_VERITY,hash) ||
        hash->digest_algorithm!=FS_VERITY_HASH_ALG_SHA256 || hash->digest_size!=32 ||
        close(fd) || unlink(probe)) return -1;
    runtime_log("vm-apexdata-verity-enabled-and-measured",0);
    return 0;
}
