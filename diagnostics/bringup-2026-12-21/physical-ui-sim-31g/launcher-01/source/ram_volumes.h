/* SPDX-License-Identifier: BSD-2-Clause */
#include <linux/fs.h>
#include <linux/loop.h>
#include <linux/magic.h>
#include <sys/statfs.h>
#include <sys/statvfs.h>

#include "sha256.h"

struct volume_pin {
    const char *name;
    uint64_t size;
    const char *sha;
    const char *witness;
};

#include "volume_pins.h"

#define VOLUME_COUNT (sizeof(volume_pins) / sizeof(volume_pins[0]))
#define VOLUME_PATH_MAX 192
#define VOLUME_WINDOW (64U * 1024)

struct volume_entry {
    int image;
    int loop;
    int configured;
    int mounted;
    char node[VOLUME_PATH_MAX];
    char mountpoint[VOLUME_PATH_MAX];
};

struct volume_bundle {
    char root[VOLUME_PATH_MAX];
    char backing_root[VOLUME_PATH_MAX];
    char devdir[VOLUME_PATH_MAX];
    char control_node[VOLUME_PATH_MAX];
    int tmpfs_mounted;
    int control;
    int64_t end;
    int64_t next_guard;
    int (*guard)(void);
    const char *stage;
    unsigned verified;
    unsigned mounted;
    struct volume_entry entries[VOLUME_COUNT];
};

static int volume_failure(int error)
{
    errno = error;
    return -1;
}

static int64_t volume_now(void)
{
    struct timespec ts;
    if (clock_gettime(CLOCK_MONOTONIC, &ts))
        return -1;
    return (int64_t)ts.tv_sec * 1000 + ts.tv_nsec / 1000000;
}

static int volume_continue(struct volume_bundle *bundle)
{
    int64_t now = volume_now();
    if (now < 0 || now >= bundle->end)
        return volume_failure(ETIMEDOUT);
    if (now >= bundle->next_guard) {
        if (!bundle->guard())
            return volume_failure(ECANCELED);
        bundle->next_guard = now + 1000;
    }
    return 0;
}

static ssize_t volume_io(int fd, void *buffer, size_t size, int writing, struct volume_bundle *bundle)
{
    struct pollfd descriptor = {fd, writing ? POLLOUT : POLLIN, 0};
    while (!volume_continue(bundle)) {
        int available = poll(&descriptor, 1, 80);
        if (available < 0 && errno == EINTR)
            continue;
        if (available < 0)
            return -1;
        if (descriptor.revents & (POLLNVAL | POLLERR))
            return volume_failure(EIO);
        if (!available)
            continue;
        if (!(descriptor.revents & descriptor.events))
            return volume_failure(EPIPE);
        ssize_t count = writing ? write(fd, buffer, size) : read(fd, buffer, size);
        if (count < 0 && (errno == EAGAIN || errno == EINTR))
            continue;
        if (!count)
            return volume_failure(EPIPE);
        return count;
    }
    return -1;
}

static int volume_line_send(int fd, char *line, struct volume_bundle *bundle)
{
    size_t remaining = strlen(line);
    while (remaining) {
        ssize_t count = volume_io(fd, line, remaining, 1, bundle);
        if (count < 0)
            return -1;
        line += count;
        remaining -= (size_t)count;
    }
    return 0;
}

static int volume_expect_commit(int fd, struct volume_bundle *bundle)
{
    static const char expected[] = "BRVOL/1 COMMIT " VOLUME_BUNDLE_DIGEST "\n";
    char received[sizeof(expected) - 1];
    size_t count = 0;
    while (count < sizeof(received)) {
        ssize_t n = volume_io(fd, received + count, sizeof(received) - count, 0, bundle);
        if (n < 0)
            return -1;
        if (memcmp(received + count, expected + count, (size_t)n))
            return volume_failure(EBADMSG);
        count += (size_t)n;
    }
    struct pollfd queued = {fd, POLLIN, 0};
    return poll(&queued, 1, 0) == 0 ? 0 : volume_failure(EBADMSG);
}

static int volume_join(char result[VOLUME_PATH_MAX], const char *directory, const char *name)
{
    int n = snprintf(result, VOLUME_PATH_MAX, "%s/%s", directory, name);
    return n > 0 && n < VOLUME_PATH_MAX ? 0 : volume_failure(ENAMETOOLONG);
}

static int volume_memory_ok(void)
{
    const uint64_t required = VOLUME_BUNDLE_BYTES / 1024 + UINT64_C(1024) * 1024;
    char line[128];
    uint64_t available = 0;
    FILE *info = fopen("/proc/meminfo", "re");
    if (!info)
        return -1;
    while (fgets(line, sizeof(line), info)) {
        if (sscanf(line, "MemAvailable: %" SCNu64 " kB", &available) == 1)
            break;
    }
    fclose(info);
    return available >= required ? 0 : volume_failure(ENOMEM);
}

static int volume_prepare_rootfs_backing(struct volume_bundle *bundle)
{
    FILE *swaps = fopen("/proc/swaps", "re");
    char row[160];
    if (!swaps)
        return -1;
    int empty = fgets(row, sizeof(row), swaps) && !strncmp(row, "Filename", 8) &&
                !fgets(row, sizeof(row), swaps) && !ferror(swaps);
    fclose(swaps);
    if (!empty)
        return volume_failure(EPERM);
    struct stat root, private;
    struct statfs fs;
    if (statfs("/", &fs) || (fs.f_type != TMPFS_MAGIC && fs.f_type != RAMFS_MAGIC) || stat("/", &root))
        return volume_failure(EPERM);
    if (!mkdtemp(strcpy(bundle->backing_root, "/bloodrose-ram-backing.XXXXXX"))) {
        bundle->backing_root[0] = 0;
        return -1;
    }
    if (lstat(bundle->backing_root, &private) || !S_ISDIR(private.st_mode) || private.st_dev != root.st_dev ||
        private.st_uid || private.st_gid || (private.st_mode & 07777) != 0700)
        return volume_failure(EPERM);
    return 0;
}

static int volume_prepare(struct volume_bundle *bundle)
{
    struct statfs fs;
    char options[96];
    if (statfs("/tmp", &fs) || (fs.f_type != TMPFS_MAGIC && fs.f_type != RAMFS_MAGIC) ||
        statfs("/dev", &fs) || fs.f_type != TMPFS_MAGIC)
        return volume_failure(ENODEV);
    if (volume_memory_ok())
        return -1;
    if (!mkdtemp(strcpy(bundle->root, "/tmp/bloodrose-volumes.XXXXXX"))) {
        bundle->root[0] = 0;
        return -1;
    }
    snprintf(options, sizeof(options), "size=%" PRIu64 ",mode=0700,noswap",
             VOLUME_BUNDLE_BYTES + UINT64_C(16) * 1024 * 1024);
    if (mount("bloodrose-volumes", bundle->root, "tmpfs", MS_NOSUID | MS_NODEV | MS_NOEXEC, options))
        return -1;
    bundle->tmpfs_mounted = 1;
    return volume_prepare_rootfs_backing(bundle);
}

static int volume_erofs_header(int fd, uint64_t bytes)
{
    static const unsigned char erofs_head[1028] = {[1024] = 0xe2, 0xe1, 0xf5, 0xe0};
    unsigned char head[sizeof(erofs_head)], tail[8];
    if (bytes < 4096 || bytes % 4096 || pread(fd, head, sizeof(head), 0) != sizeof(head) ||
        memcmp(head, erofs_head, sizeof(head)) || pread(fd, tail, sizeof(tail), (off_t)bytes - 512) != sizeof(tail) ||
        !memcmp(tail, "EFI PART", sizeof(tail)))
        return volume_failure(EBADMSG);
    return 0;
}

static int volume_receive(int source, size_t index, struct volume_bundle *bundle)
{
    const struct volume_pin *pin = &volume_pins[index];
    struct volume_entry *entry = &bundle->entries[index];
    unsigned char data[VOLUME_WINDOW];
    char line[160];
    struct hash256 actual;
    char digest[65];
    struct stat original, reopened;
    int failed = 1;
    int upload = -1;
    char path[VOLUME_PATH_MAX];
    if (volume_join(path, bundle->backing_root, ".incoming"))
        return -1;
    if ((upload = open(path, O_WRONLY | O_CREAT | O_EXCL | O_NOFOLLOW | O_CLOEXEC, 0600)) < 0)
        return -1;
    if (fstat(upload, &original))
        goto done;
    /* Keep only descriptors referenced to a file on the private RAM mount. */
    entry->image = open(path, O_RDONLY | O_NOFOLLOW | O_CLOEXEC);
    if (entry->image < 0 || fstat(entry->image, &reopened) ||
        original.st_dev != reopened.st_dev || original.st_ino != reopened.st_ino ||
        !S_ISREG(reopened.st_mode) || unlink(path))
        goto done;
    hash_init(&actual);
    snprintf(line, sizeof(line), "BRVOL/1 WANT %zu %s %" PRIu64 " %s\n",
             index, pin->name, pin->size, pin->sha);
    if (volume_line_send(source, line, bundle))
        goto done;
    uint64_t remaining = pin->size;
    while (remaining) {
        size_t wanted = remaining < sizeof(data) ? (size_t)remaining : sizeof(data);
        ssize_t read_count = volume_io(source, data, wanted, 0, bundle);
        if (read_count < 0)
            goto done;
        size_t sent = 0;
        while (sent < (size_t)read_count) {
            ssize_t n = write(upload, data + sent, (size_t)read_count - sent);
            if (n < 0 && errno == EINTR)
                continue;
            if (n <= 0) {
                if (!n)
                    errno = EIO;
                goto done;
            }
            sent += (size_t)n;
        }
        hash_update(&actual, data, (size_t)read_count);
        remaining -= (size_t)read_count;
    }
    hash_final(&actual, digest);
    if (strcmp(digest, pin->sha)) {
        errno = EBADMSG;
        goto done;
    }
    if (fstat(entry->image, &reopened) || (uint64_t)reopened.st_size != pin->size || reopened.st_nlink) {
        errno = EIO;
        goto done;
    }
    if (volume_erofs_header(entry->image, pin->size))
        goto done;
    failed = 0;

done: {
        int problem = errno;
        if (close(upload) && !failed) {
            problem = errno;
            failed = 1;
        }
        unlink(path);
        errno = problem;
        return failed ? -1 : 0;
    }
}

static int volume_device(const char *sysfs, dev_t *number)
{
    FILE *file = fopen(sysfs, "re");
    if (!file)
        return -1;
    unsigned major_number, minor_number;
    int count = fscanf(file, "%u:%u", &major_number, &minor_number);
    fclose(file);
    if (count != 2)
        return volume_failure(ENODEV);
    *number = makedev(major_number, minor_number);
    return 0;
}

static int volume_same_path(const char *link, const char *expected)
{
    char *resolved = realpath(link, NULL);
    int matches = resolved && !strcmp(resolved, expected);
    free(resolved);
    return matches;
}

static int volume_open_control(struct volume_bundle *bundle)
{
    dev_t node;
    struct stat info;
    if (!volume_same_path("/sys/class/misc/loop-control", "/sys/devices/virtual/misc/loop-control") ||
        volume_device("/sys/class/misc/loop-control/dev", &node) || node != makedev(10, 237))
        return volume_failure(ENODEV);
    if (!mkdtemp(strcpy(bundle->devdir, "/dev/bloodrose-volumes.XXXXXX"))) {
        bundle->devdir[0] = 0;
        return -1;
    }
    if (volume_join(bundle->control_node, bundle->devdir, "control") ||
        mknod(bundle->control_node, S_IFCHR | 0600, node))
        return -1;
    bundle->control = open(bundle->control_node, O_RDWR | O_NOFOLLOW | O_CLOEXEC | O_NONBLOCK);
    if (bundle->control < 0 || fstat(bundle->control, &info) || !S_ISCHR(info.st_mode) || info.st_rdev != node)
        return volume_failure(ENODEV);
    return 0;
}

static int volume_no_partitions(const char *sysdir, const char *loop_name)
{
    DIR *dir = opendir(sysdir);
    if (!dir)
        return -1;
    size_t len = strlen(loop_name);
    int error = 0;
    struct dirent *entry;
    errno = 0;
    while ((entry = readdir(dir))) {
        if (!strncmp(entry->d_name, loop_name, len) && entry->d_name[len] == 'p') {
            error = EINVAL;
            break;
        }
    }
    if (!error)
        error = errno;
    closedir(dir);
    return error ? volume_failure(error) : 0;
}

static int volume_assign_loop(struct volume_bundle *bundle, size_t index)
{
    struct volume_entry *entry = &bundle->entries[index];
    const struct volume_pin *pin = &volume_pins[index];
    char loop_name[20], sysdir[128], sysnum[160], expected[160];
    struct loop_info64 current;
    struct loop_config config = {0};
    const unsigned loop_flags = LO_FLAGS_READ_ONLY | LO_FLAGS_AUTOCLEAR;
    config.fd = (uint32_t)entry->image;
    config.block_size = 4096;
    config.info.lo_flags = loop_flags;
    config.info.lo_sizelimit = pin->size;
    for (int attempt = 0; attempt < 5; ++attempt) {
        if (volume_continue(bundle))
            return -1;
        int number = ioctl(bundle->control, LOOP_CTL_GET_FREE);
        if (number < 0 || number > 65535)
            return volume_failure(ENODEV);
        snprintf(loop_name, sizeof(loop_name), "loop%d", number);
        snprintf(sysdir, sizeof(sysdir), "/sys/class/block/%s", loop_name);
        snprintf(expected, sizeof(expected), "/sys/devices/virtual/block/%s", loop_name);
        snprintf(sysnum, sizeof(sysnum), "%s/dev", sysdir);
        dev_t node;
        if (!volume_same_path(sysdir, expected) || volume_device(sysnum, &node) || major(node) != 7)
            return volume_failure(ENODEV);
        if (volume_join(entry->node, bundle->devdir, pin->name) || mknod(entry->node, S_IFBLK | 0600, node))
            return -1;
        struct stat info;
        entry->loop = open(entry->node, O_RDWR | O_NOFOLLOW | O_CLOEXEC | O_NONBLOCK);
        if (entry->loop < 0 || fstat(entry->loop, &info) || !S_ISBLK(info.st_mode) || info.st_rdev != node)
            return volume_failure(ENODEV);
        if (!ioctl(entry->loop, LOOP_CONFIGURE, &config)) {
            entry->configured = 1;
            int read_only = 0;
            uint64_t bytes = 0;
            if (ioctl(entry->loop, LOOP_GET_STATUS64, &current) ||
                (current.lo_flags & loop_flags) != loop_flags || current.lo_number != (unsigned)number ||
                current.lo_offset || current.lo_sizelimit != pin->size ||
                ioctl(entry->loop, BLKROGET, &read_only) || !read_only ||
                ioctl(entry->loop, BLKGETSIZE64, &bytes) || bytes != pin->size)
                return volume_failure(EIO);
            return volume_no_partitions(sysdir, loop_name);
        }
        if (errno != EBUSY)
            return -1;
        close(entry->loop);
        entry->loop = -1;
        if (unlink(entry->node))
            return -1;
        entry->node[0] = 0;
    }
    return volume_failure(EBUSY);
}

static int volume_mount_one(struct volume_bundle *bundle, size_t index)
{
    struct volume_entry *entry = &bundle->entries[index];
    const struct volume_pin *pin = &volume_pins[index];
    struct statfs fs;
    struct statvfs options;
    if (volume_join(entry->mountpoint, bundle->root, pin->name) || mkdir(entry->mountpoint, 0700) ||
        mount(entry->node, entry->mountpoint, "erofs", MS_RDONLY | MS_NOSUID | MS_NODEV | MS_NOEXEC, NULL))
        return -1;
    entry->mounted = 1;
    const unsigned long flags = ST_RDONLY | ST_NOSUID | ST_NODEV | ST_NOEXEC;
    if (statfs(entry->mountpoint, &fs) || fs.f_type != EROFS_SUPER_MAGIC_V1 ||
        statvfs(entry->mountpoint, &options) || (options.f_flag & flags) != flags)
        return volume_failure(EIO);
    char witness[VOLUME_PATH_MAX];
    struct stat volume, observed;
    if (volume_join(witness, entry->mountpoint, pin->witness) || stat(entry->mountpoint, &volume) ||
        lstat(witness, &observed) || !S_ISREG(observed.st_mode) || !observed.st_size || observed.st_dev != volume.st_dev)
        return volume_failure(EIO);
    return 0;
}

static int volume_receive_bundle(int usb, struct volume_bundle *bundle)
{
    char ready[160];
    bundle->stage = "ram";
    if (volume_continue(bundle) || volume_prepare(bundle))
        return -1;
    snprintf(ready, sizeof(ready), "BRVOL/1 READY %s %zu %" PRIu64 "\n",
             VOLUME_BUNDLE_DIGEST, VOLUME_COUNT, VOLUME_BUNDLE_BYTES);
    bundle->stage = "transport";
    if (volume_line_send(usb, ready, bundle))
        return -1;
    for (size_t i = 0; i < VOLUME_COUNT; ++i) {
        bundle->stage = "receive";
        if (volume_receive(usb, i, bundle))
            return -1;
        ++bundle->verified;
    }
    bundle->stage = "commit";
    if (volume_expect_commit(usb, bundle))
        return -1;
    bundle->stage = "loop";
    if (volume_continue(bundle) || volume_open_control(bundle))
        return -1;
    for (size_t i = 0; i < VOLUME_COUNT; ++i) {
        bundle->stage = "loop";
        if (volume_assign_loop(bundle, i))
            return -1;
        bundle->stage = "mount";
        if (volume_continue(bundle) || volume_mount_one(bundle, i))
            return -1;
        ++bundle->mounted;
    }
    bundle->stage = "completed";
    return 0;
}

static int volume_unmount(const char *path)
{
    /* Closing a loop backing file can finish asynchronously in the kernel. */
    const struct timespec delay = {.tv_nsec = 20 * 1000 * 1000};
    for (unsigned attempt = 0; attempt < 25; ++attempt) {
        if (umount2(path, 0) == 0)
            return 0;
        if (errno != EBUSY)
            return -1;
        nanosleep(&delay, NULL);
    }
    return volume_failure(EBUSY);
}

static int volume_cleanup(struct volume_bundle *bundle)
{
    int ok = 1;
    for (size_t count = VOLUME_COUNT; count; --count) {
        struct volume_entry *entry = &bundle->entries[count - 1];
        if (entry->mounted && volume_unmount(entry->mountpoint)) {
            perror("unmounting EROFS");
            ok = 0;
            umount2(entry->mountpoint, MNT_DETACH);
        }
        if (entry->configured && ioctl(entry->loop, LOOP_CLR_FD) && errno != ENXIO) {
            perror("clearing read-only loop");
            ok = 0;
        }
        if (entry->loop >= 0 && close(entry->loop))
            ok = 0;
        if (entry->image >= 0 && close(entry->image))
            ok = 0;
        if (entry->node[0] && unlink(entry->node) && errno != ENOENT)
            ok = 0;
    }
    if (bundle->control >= 0 && close(bundle->control))
        ok = 0;
    if (bundle->control_node[0] && unlink(bundle->control_node) && errno != ENOENT)
        ok = 0;
    if (bundle->devdir[0] && rmdir(bundle->devdir))
        ok = 0;
    if (bundle->tmpfs_mounted && volume_unmount(bundle->root)) {
        perror("unmounting volume tmpfs");
        ok = 0;
        umount2(bundle->root, MNT_DETACH);
    }
    if (bundle->root[0] && rmdir(bundle->root))
        ok = 0;
    if (bundle->backing_root[0] && rmdir(bundle->backing_root))
        ok = 0;
    return ok;
}

static int volume_trial(int fd, int64_t deadline, int (*guard)(void))
{
    struct volume_bundle bundle = {.control = -1, .end = deadline, .guard = guard};
    char result[180];
    for (size_t i = 0; i < VOLUME_COUNT; ++i) {
        bundle.entries[i].image = -1;
        bundle.entries[i].loop = -1;
    }
    int success = volume_receive_bundle(fd, &bundle) == 0;
    int problem = success ? 0 : errno;
    int cleaned = volume_cleanup(&bundle);
    snprintf(result, sizeof(result), "BRVOL/1 RESULT ok=%d stage=%s errno=%d verified=%u mounted=%u cleanup=%d\n",
             success && cleaned, cleaned ? bundle.stage : "cleanup", cleaned ? problem : EIO,
             bundle.verified, bundle.mounted, cleaned);
    int reported = volume_line_send(fd, result, &bundle) == 0;
    return success && cleaned && reported ? 0 : -1;
}
