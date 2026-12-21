/* Only for the nested Android PID 1 in the CPH2205 private mount namespace.
 * The two immutable BR_MISC/BR_USER tables and br_area_check precede this code.
 * All failures return to the existing supervisor. No alternate block devices. */
_Static_assert(VOLUME_COUNT == 5 && BR_MISC_DATA_COUNT == 6 && BR_USER_DATA_COUNT == 6,
               "review the storage and RAM budget");
_Static_assert(sizeof(br_area) / sizeof(br_area[0]) == 2, "two volatile volumes only");

#define BR25_STAGE "/br-private-ram"
#define BR25_NEED_KIB (UINT64_C(1024) * 1024 + 2 * ((BR_MISC_BYTES + BR_USER_BYTES) / 1024))
static const char *const br25_nodes[] = {BR25_STAGE "/misc", BR25_STAGE "/user"};

/* The immutable EROFS volumes already occupy RAM. Preserve the original 1 GiB
 * margin and budget the entire 64 MiB brd capacity plus another 64 MiB of cache. */
static int br25_memory(void)
{
    struct statfs fs;
    char line[192];
    uint64_t available = 0;
    if (statfs("/proc", &fs) || fs.f_type != PROC_SUPER_MAGIC)
        return volume_failure(EPERM);
    FILE *fp = fopen("/proc/swaps", "re");
    if (!fp) return -1;
    int empty = fgets(line, sizeof(line), fp) && !strncmp(line, "Filename", 8) &&
                strchr(line, '\n') && !fgets(line, sizeof(line), fp) && feof(fp) && !ferror(fp);
    if (fclose(fp) || !empty) return volume_failure(EPERM);
    fp = fopen("/proc/meminfo", "re");
    if (!fp) return -1;
    while (fgets(line, sizeof(line), fp)) {
        char unit[8];
        if (sscanf(line, "MemAvailable: %" SCNu64 " %7s", &available, unit) == 2 &&
            !strcmp(unit, "kB")) break;
        available = 0;
    }
    int error = ferror(fp);
    if (fclose(fp) || error || available < BR25_NEED_KIB)
        return volume_failure(ENOMEM);
    return 0;
}

static int br25_identity(const struct br_ram_area *a)
{
    dev_t dev;
    struct statfs fs;
    if (a->minor_number > 1 || a != &br_area[a->minor_number] ||
        !volume_same_path(a->sysclass, a->sysvirtual) || !volume_same_path(a->sysdev, a->sysvirtual) ||
        statfs(a->sysvirtual, &fs) || fs.f_type != SYSFS_MAGIC ||
        volume_device(a->node, &dev) || dev != makedev(1, a->minor_number))
        return volume_failure(ENODEV);
    return 0;
}

static int br25_guard(void)
{
    if (getpid() != 1 || getppid() != 0 || getuid() || geteuid() || runtime_platform_identity() ||
        bootstrap_enforcing(0) || bootstrap_verify_disk_inventory() ||
        br25_identity(&br_area[0]) || br25_identity(&br_area[1]))
        return volume_failure(EPERM);
    return br25_memory();
}

/* Both temporary nodes are new in a separate, noswap tmpfs. The host /dev and
 * Android /dev never receive an entry here. Match every fd to its original inode. */
static int br25_node(const struct br_ram_area *a, int fd, dev_t stage)
{
    struct stat st, opened;
    uint64_t bytes;
    if (lstat(br25_nodes[a->minor_number], &st) || !S_ISBLK(st.st_mode) ||
        st.st_dev != stage || st.st_rdev != makedev(1, a->minor_number) ||
        st.st_uid || st.st_gid || st.st_nlink != 1 || (st.st_mode & 07777) != 0600)
        return volume_failure(EPERM);
    if (fd >= 0 && (fstat(fd, &opened) || !S_ISBLK(opened.st_mode) ||
        opened.st_dev != stage || opened.st_ino != st.st_ino || opened.st_rdev != st.st_rdev ||
        ioctl(fd, BLKGETSIZE64, &bytes) || bytes != BR_MISC_BYTES))
        return volume_failure(ENODEV);
    return 0;
}

static int br25_metadata(const struct br_ram_area *a)
{
    struct statfs fs;
    struct statvfs opts;
    struct stat st;
    unsigned long mask = ST_RDONLY | ST_NOSUID | ST_NODEV | ST_NOEXEC;
    unsigned long want = ST_NOSUID | ST_NODEV | (a->allow_execution ? 0 : ST_NOEXEC);
    if (lstat(a->path, &st) || !S_ISDIR(st.st_mode) || st.st_dev != makedev(1, a->minor_number) ||
        st.st_ino != 2 || (st.st_mode & 07777) != 01771 || st.st_uid != 1000 || st.st_gid != 9998 ||
        statfs(a->path, &fs) || fs.f_type != 0xef53 || statvfs(a->path, &opts) ||
        (opts.f_flag & mask) != want || opts.f_frsize != BR_MISC_BLOCK_SIZE || opts.f_files != 4096 ||
        opts.f_blocks > BR_MISC_BLOCK_COUNT || opts.f_blocks < 7931)
        return volume_failure(EINVAL);
    return 0;
}

static int br25_probe(const struct br_ram_area *a)
{
    static const unsigned char payload[] = "Android virtual RAM test";
    static const unsigned char expected[32] = {BR25_PROBE_DIGEST};
    unsigned char copy[sizeof(payload)];
    char path[VOLUME_PATH_MAX];
    if (br25_guard() || br25_metadata(a) || volume_join(path, a->path, ".br-probe")) return -1;
    int fd = open(path, O_WRONLY | O_CREAT | O_EXCL | O_NOFOLLOW | O_CLOEXEC, 0600);
    if (fd < 0) return -1;
    int issue = bootstrap_write_all(fd, payload, sizeof(payload)) || fsync(fd);
    if (close(fd) || issue) return volume_failure(EIO);
    if (br25_guard() || br25_metadata(a)) return -1;
    fd = open(path, O_RDONLY | O_NOFOLLOW | O_CLOEXEC);
    if (fd < 0) return -1;
    struct fsverity_enable_arg arg = {.version=1, .hash_algorithm=FS_VERITY_HASH_ALG_SHA256,
                                      .block_size=BR_MISC_BLOCK_SIZE};
    union { uint64_t align; unsigned char data[sizeof(struct fsverity_digest) + 64]; } storage = {0};
    struct fsverity_digest *h = (struct fsverity_digest *)(void *)storage.data;
    h->digest_size = 64;
    issue = ioctl(fd, FS_IOC_ENABLE_VERITY, &arg) || ioctl(fd, FS_IOC_MEASURE_VERITY, h) ||
            h->digest_algorithm != FS_VERITY_HASH_ALG_SHA256 || h->digest_size != sizeof(expected) ||
            memcmp(h->digest, expected, sizeof(expected)) ||
            pread(fd, copy, sizeof(copy), 0) != (ssize_t)sizeof(copy) ||
            memcmp(copy, payload, sizeof(payload));
    if (close(fd) || issue || br25_guard() || br25_metadata(a) || unlink(path))
        return volume_failure(EIO);
    return 0;
}

static int br25_stage(const struct volume_bundle *batch, int fds[2])
{
    struct stat root, stage;
    struct statfs fs;
    struct statvfs opts;
    if (!batch || batch->verified != VOLUME_COUNT || batch->mounted != VOLUME_COUNT ||
        br25_guard() || lstat("/", &root) || statfs("/", &fs) || fs.f_type != TMPFS_MAGIC ||
        mkdir("/br-volatile", 0700) || mkdir(BR25_STAGE, 0700) ||
        mount("tmpfs", BR25_STAGE, "tmpfs", MS_NOSUID | MS_NOEXEC, "size=16k,mode=0700,noswap") ||
        lstat(BR25_STAGE, &stage) || !S_ISDIR(stage.st_mode) || stage.st_dev == root.st_dev ||
        stage.st_uid || stage.st_gid || (stage.st_mode & 07777) != 0700 ||
        statfs(BR25_STAGE, &fs) || fs.f_type != TMPFS_MAGIC || statvfs(BR25_STAGE, &opts) ||
        (opts.f_flag & (ST_RDONLY | ST_NODEV | ST_NOSUID | ST_NOEXEC)) != (ST_NOSUID | ST_NOEXEC))
        return volume_failure(EPERM);

    /* Exclusively open and verify BOTH 32 MiB zero images before any sector write. */
    for (unsigned i = 0; i < 2; ++i) {
        const struct br_ram_area *a = &br_area[i];
        if (br25_guard() || mkdir(a->path, 0700) ||
            mknod(br25_nodes[i], S_IFBLK | 0600, makedev(1, i)) || br25_node(a, -1, stage.st_dev))
            return -1;
        fds[i] = open(br25_nodes[i], O_RDWR | O_EXCL | O_CLOEXEC | O_NOFOLLOW);
        if (fds[i] < 0 || br25_node(a, fds[i], stage.st_dev) || br_area_check(fds[i], NULL))
            return -1;
    }
    for (unsigned i = 0; i < 2; ++i) {
        const struct br_ram_area *a = &br_area[i];
        for (unsigned j = 0; j < a->nblocks; ++j) {
            const struct br_misc_block *b = &a->blocks[j];
            if (b->number >= BR_MISC_BLOCK_COUNT || (j && b->number <= a->blocks[j-1].number) ||
                br25_guard() || br25_node(a, fds[i], stage.st_dev) ||
                pwrite(fds[i], b->bytes, sizeof(b->bytes), (off_t)b->number * BR_MISC_BLOCK_SIZE)
                    != (ssize_t)sizeof(b->bytes))
                return volume_failure(EIO);
        }
        if (fsync(fds[i]) || br25_guard() || br25_node(a, fds[i], stage.st_dev) ||
            br_area_check(fds[i], a->expected)) return -1;
    }
    for (unsigned i = 0; i < 2; ++i) {
        const struct br_ram_area *a = &br_area[i];
        unsigned long flags = MS_NODEV | MS_NOSUID | (a->allow_execution ? 0 : MS_NOEXEC);
        if (br25_guard() || br25_node(a, fds[i], stage.st_dev)) return -1;
        int fd = fds[i];
        fds[i] = -1;
        if (close(fd) || br25_node(a, -1, stage.st_dev) ||
            mount(br25_nodes[i], a->path, "ext4", flags, "errors=remount-ro") ||
            unlink(br25_nodes[i]) || br25_probe(a)) return -1;
    }
    if (umount2(BR25_STAGE, 0) || rmdir(BR25_STAGE) || br25_guard()) return -1;
    runtime_log("physical-ext4-ram-measured", 0);
    return 0;
}

static int br25_prepare(const struct volume_bundle *batch)
{
    int fds[] = {-1, -1};
    int status = br25_stage(batch, fds);
    int saved = errno;
    for (unsigned i = 0; i < 2; ++i)
        if (fds[i] >= 0) (void)close(fds[i]);
    if (status) runtime_log("physical-ext4-ram-rejected", saved);
    return status ? volume_failure(saved ? saved : EIO) : 0;
}

/* After SELinux policy installation the kernel domain cannot enumerate sysfs.
 * This phase only reads mounted metadata and xattrs, with enforcement checked. */
static int br25_labels(void)
{
    if (bootstrap_enforcing(1) || br25_metadata(&br_area[0]) || br25_metadata(&br_area[1]) ||
        bootstrap_xattr(br_area[0].path, BR_MISC_LABEL) || bootstrap_xattr(br_area[1].path, BR_USER_LABEL))
        return volume_failure(EPERM);
    runtime_log("physical-ext4-ram-labeled", 0);
    return 0;
}
