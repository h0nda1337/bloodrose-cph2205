/* SPDX-License-Identifier: BSD-2-Clause */
#ifndef BLOODROSE_HANDOFF_BOOTSTRAP_H
#define BLOODROSE_HANDOFF_BOOTSTRAP_H

#include <linux/random.h>
#include <sys/syscall.h>
#include <sys/xattr.h>

#include "layout.h"

struct bootstrap_asset {
    const char *path;
    const unsigned char *data;
    size_t size;
    const char *sha;
};

#include "bootstrap_assets.generated.h"

static int bootstrap_ram_disk_name(const char *name)
{
    const char *const prefixes[] = {"loop", "ram", "zram"};
    for (size_t i = 0; i < sizeof(prefixes) / sizeof(prefixes[0]); ++i) {
        size_t length = strlen(prefixes[i]);
        if (!strncmp(name, prefixes[i], length)) {
            const char *suffix = name + length;
            size_t digits = strspn(suffix, "0123456789");
            return digits > 0 && digits < 6 && suffix[digits] == '\0';
        }
    }
    return 0;
}

static int bootstrap_verify_disk_inventory(void)
{
    struct statfs fs;
    DIR *directory = opendir("/sys/class/block");
    if (!directory)
        return -1;
    int issue = 0;
    if (fstatfs(dirfd(directory), &fs) || fs.f_type != SYSFS_MAGIC)
        issue = EINVAL;
    for (;;) {
        if (issue)
            break;
        errno = 0;
        struct dirent *item = readdir(directory);
        if (!item) {
            issue = errno;
            break;
        }
        if (!strcmp(item->d_name, ".") || !strcmp(item->d_name, ".."))
            continue;
        char class_path[VOLUME_PATH_MAX], virtual_path[VOLUME_PATH_MAX];
        if (!bootstrap_ram_disk_name(item->d_name) ||
            volume_join(class_path, "/sys/class/block", item->d_name) ||
            volume_join(virtual_path, "/sys/devices/virtual/block", item->d_name) ||
            !volume_same_path(class_path, virtual_path)) {
            issue = EPERM;
            break;
        }
    }
    closedir(directory);
    return issue ? volume_failure(issue) : 0;
}

static int bootstrap_write_all(int fd, const unsigned char *data, size_t size)
{
    while (size) {
        ssize_t count = write(fd, data, size);
        if (count < 0 && errno == EINTR)
            continue;
        if (count <= 0)
            return count ? -1 : volume_failure(EIO);
        data += count;
        size -= (size_t)count;
    }
    return 0;
}

static int bootstrap_check_asset(const struct bootstrap_asset *asset)
{
    struct stat file;
    unsigned char block[4096];
    struct hash256 hash;
    char digest[65];
    int fd = open(asset->path, O_RDONLY | O_CLOEXEC | O_NOFOLLOW);
    if (fd < 0)
        return -1;
    int error = 0;
    size_t bytes = 0;
    hash_init(&hash);
    if (fstat(fd, &file) || !S_ISREG(file.st_mode) || file.st_uid || file.st_gid ||
        file.st_nlink != 1 || (file.st_mode & 07777) != 0444 || (uint64_t)file.st_size != asset->size)
        error = EINVAL;
    while (!error && bytes < asset->size) {
        ssize_t count = read(fd, block, sizeof(block));
        if (count < 0 && errno == EINTR)
            continue;
        if (count <= 0 || (size_t)count > asset->size - bytes)
            error = count < 0 ? errno : EIO;
        else {
            hash_update(&hash, block, (size_t)count);
            bytes += (size_t)count;
        }
    }
    hash_final(&hash, digest);
    if (close(fd) && !error)
        error = errno;
    if (!error && strcmp(digest, asset->sha))
        error = EBADMSG;
    return error ? volume_failure(error) : 0;
}

static int bootstrap_install_assets(void)
{
    for (size_t i = 0; i < sizeof(bootstrap_assets) / sizeof(bootstrap_assets[0]); ++i) {
        const struct bootstrap_asset *asset = &bootstrap_assets[i];
        int fd = open(asset->path, O_WRONLY | O_CREAT | O_EXCL | O_CLOEXEC | O_NOFOLLOW, 0444);
        if (fd < 0)
            return -1;
        int error = bootstrap_write_all(fd, asset->data, asset->size) ? errno : 0;
        if (close(fd) && !error)
            error = errno;
        if (error || bootstrap_check_asset(asset))
            return error ? volume_failure(error) : -1;
    }
    const unsigned long flags = MS_RDONLY | MS_NODEV | MS_NOEXEC | MS_NOSUID;
    const unsigned long required = ST_RDONLY | ST_NODEV | ST_NOEXEC | ST_NOSUID;
    struct statvfs mode;
    if (mount("/bloodrose", "/bloodrose", NULL, MS_BIND, NULL) ||
        mount(NULL, "/bloodrose", NULL, MS_REMOUNT | MS_BIND | flags, NULL) ||
        statvfs("/bloodrose", &mode) || (mode.f_flag & required) != required)
        return -1;
    return bootstrap_check_asset(&bootstrap_assets[0]);
}

static int bootstrap_read_small(const char *path, char *result, size_t capacity, int optional)
{
    int fd = open(path, O_RDONLY | O_NOFOLLOW | O_CLOEXEC);
    if (fd < 0) {
        if (!optional || errno != ENOENT)
            return -1;
        result[0] = '\0';
        return 0;
    }
    ssize_t bytes = read(fd, result, capacity);
    int error = errno;
    close(fd);
    if (bytes < 0)
        return volume_failure(error);
    if ((size_t)bytes == capacity || memchr(result, '\0', (size_t)bytes))
        return volume_failure(EINVAL);
    result[bytes] = '\0';
    return 0;
}

static int bootstrap_selector(char *command, const char *bootconfig, int dt_override)
{
    const char input[] = "androidboot.init_rc";
    const char required[] = "androidboot.init_rc=/bloodrose/init.rc";
    int matches = 0;
    char *again = NULL;
    if (dt_override || strstr(bootconfig, "androidboot.init_rc") || strstr(bootconfig, "androidboot.android_dt_dir"))
        return volume_failure(EPERM);
    for (char *argument = strtok_r(command, " \t\r\n", &again); argument;
         argument = strtok_r(NULL, " \t\r\n", &again)) {
        if (strstr(argument, "androidboot.android_dt_dir"))
            return volume_failure(EPERM);
        if (strstr(argument, input)) {
            if (strcmp(argument, required))
                return volume_failure(EPERM);
            ++matches;
        }
    }
    return matches == 1 ? 0 : volume_failure(EPERM);
}

static int bootstrap_validate_selector(void)
{
    char command[4096], bootconfig[8192];
    const char *const paths[] = {"/proc/device-tree/firmware/android/init_rc",
                                "/sys/firmware/devicetree/base/firmware/android/init_rc"};
    struct stat found;
    for (size_t i = 0; i < sizeof(paths) / sizeof(paths[0]); ++i) {
        if (!lstat(paths[i], &found) || errno != ENOENT)
            return volume_failure(EPERM);
    }
    if (bootstrap_read_small("/proc/cmdline", command, sizeof(command), 0) ||
        bootstrap_read_small("/proc/bootconfig", bootconfig, sizeof(bootconfig), 1))
        return -1;
    return bootstrap_selector(command, bootconfig, 0);
}

static int bootstrap_empty_dirs(void)
{
    const char *const paths[] = {"/proc", "/sys", "/dev", "/binderlab", "/bloodrose", "/data", "/metadata", "/apex",
                                "/linkerconfig", "/storage", "/mnt", "/etc", "/odm",
#ifndef BR_RAM14_FULL_PRODUCT
                                "/product/etc",
#endif
                                "/vendor/etc/selinux"};
    for (size_t i = 0; i < sizeof(paths) / sizeof(paths[0]); ++i) {
        if (mkdir(paths[i], 0755))
            return -1;
    }
    return 0;
}

static int bootstrap_mount_views(void)
{
    struct stat proc_self, proc_init;
    struct statfs ns, hardware;
    struct statvfs options;
    const unsigned long protections = MS_NOSUID | MS_NODEV | MS_NOEXEC;
    if (getpid() != 1 || getppid() != 0)
        return volume_failure(EPERM);
    if (mount("proc", "/proc", "proc", protections, NULL) ||
        mount("sysfs", "/sys", "sysfs", protections | MS_RDONLY, NULL))
        return -1;
    if (statfs("/proc", &ns) || ns.f_type != PROC_SUPER_MAGIC || statfs("/sys", &hardware) ||
        hardware.f_type != SYSFS_MAGIC || statvfs("/sys", &options) || !(options.f_flag & ST_RDONLY) ||
        stat("/proc/self/ns/pid", &proc_self) ||
        stat("/proc/1/ns/pid", &proc_init) || proc_self.st_ino != proc_init.st_ino)
        return volume_failure(EINVAL);
    return 0;
}

static int bootstrap_binder_mount(void)
{
    struct stat binder;
    struct statfs fs;
    if (mount("binder", "/binderlab", "binder", MS_NOSUID | MS_NOEXEC, "max=3"))
        return -1;
    if (statfs("/binderlab", &fs) || fs.f_type != BINDERFS_SUPER_MAGIC ||
        lstat("/binderlab/binder", &binder) || !S_ISCHR(binder.st_mode))
        return volume_failure(EINVAL);
    return chown("/binderlab/binder", 1000, 1000) || chmod("/binderlab/binder", 0660) ? -1 : 0;
}

static int bootstrap_enforcing(int loaded)
{
    const char *path = "/sys/fs/selinux/status";
    uint32_t entry[5];
    int fd = open(path, O_RDONLY | O_CLOEXEC | O_NOFOLLOW);
    if (fd < 0)
        return -1;
    ssize_t bytes = read(fd, entry, sizeof(entry));
    int error = errno;
    close(fd);
    if (bytes < 0)
        return volume_failure(error);
    if (bytes != sizeof(entry) || entry[0] != 1 || (entry[1] & 1) || entry[2] != 1 ||
        (loaded ? entry[3] == 0 : entry[3] != 0) || entry[4] > 1)
        return volume_failure(EPERM);
    return 0;
}

static int bootstrap_xattr(const char *path, const char *label)
{
    char data[128];
    ssize_t length = getxattr(path, "security.selinux", data, sizeof(data));
    size_t expected = strlen(label);
    return length == (ssize_t)(expected + 1) && !memcmp(data, label, expected + 1) ? 0 : volume_failure(EINVAL);
}

static int bootstrap_create_context(const char *label)
{
    const char *path = "/proc/self/attr/fscreate";
    int fd = open(path, O_WRONLY | O_CLOEXEC | O_NOFOLLOW);
    if (fd < 0)
        return -1;
    size_t bytes = label ? strlen(label) + 1 : 0;
    ssize_t count = write(fd, label ? label : "", bytes);
    int error = count < 0 ? errno : (size_t)count != bytes ? EIO : 0;
    if (close(fd) && !error)
        error = errno;
    return error ? volume_failure(error) : 0;
}

static int bootstrap_char(const char *path, const char *label, mode_t mode, dev_t device)
{
    struct stat file;
    const char *initial = "u:object_r:tmpfs:s0";
    if (label && bootstrap_create_context(initial))
        return -1;
    int error = mknod(path, S_IFCHR | mode, device) ? errno : 0;
    if (label && bootstrap_create_context(NULL) && !error)
        error = errno;
    if (error)
        return volume_failure(error);
    if (label && (bootstrap_xattr(path, initial) || setxattr(path, "security.selinux", label, strlen(label) + 1, 0) ||
                  bootstrap_xattr(path, label)))
        return -1;
    if (lstat(path, &file) || !S_ISCHR(file.st_mode) || file.st_rdev != device || (file.st_mode & 07777) != mode)
        return volume_failure(EINVAL);
    return 0;
}

static int bootstrap_private_dev(int enforcing)
{
    struct statfs fs;
#ifndef BLOODROSE_BOOTSTRAP_TEST
    if (!enforcing)
        return volume_failure(EPERM);
#endif
    const char *options = enforcing ? "mode=0755,size=128m,noswap,rootcontext=u:object_r:device:s0" :
                                     "mode=0755,size=128m,noswap";
    umask(0);
    if (mount("tmpfs", "/dev", "tmpfs", MS_NOSUID | MS_NOEXEC, options) || statfs("/dev", &fs) ||
        fs.f_type != TMPFS_MAGIC)
        return -1;
    if (bootstrap_char("/dev/null", enforcing ? "u:object_r:null_device:s0" : NULL, 0666, makedev(1, 3)) ||
        bootstrap_char("/dev/kmsg", enforcing ? "u:object_r:kmsg_device:s0" : NULL, 0600, makedev(1, 11)) ||
        bootstrap_char("/dev/console", enforcing ? "u:object_r:console_device:s0" : NULL, 0600, makedev(5, 1)) ||
        bootstrap_char("/dev/urandom", enforcing ? "u:object_r:random_device:s0" : NULL, 0666, makedev(1, 9)))
        return -1;
    return 0;
}

static int bootstrap_verify_crng(int64_t end)
{
    const struct timespec interval = {.tv_nsec = 20 * 1000 * 1000};
    unsigned char discard[32];
    for (;;) {
        int64_t now = volume_now();
        if (now < 0 || now >= end)
            return volume_failure(ETIMEDOUT);
        ssize_t count = syscall(SYS_getrandom, discard, sizeof(discard), GRND_NONBLOCK);
        if (count == sizeof(discard))
            break;
        if (count < 0 && errno != EAGAIN && errno != EINTR)
            return -1;
        nanosleep(&interval, NULL);
    }
    int fd = open("/dev/urandom", O_RDONLY | O_NONBLOCK | O_NOFOLLOW | O_CLOEXEC);
    if (fd < 0)
        return -1;
    ssize_t count = read(fd, discard, sizeof(discard));
    int error = errno;
    close(fd);
    if (count != sizeof(discard))
        return volume_failure(count < 0 ? error : EIO);
    return 0;
}

static int bootstrap_link_binder(void)
{
    struct stat binder;
    if (symlink("/binderlab/binder", "/dev/binder") || stat("/dev/binder", &binder))
        return -1;
    if (!S_ISCHR(binder.st_mode) || binder.st_uid != 1000 || binder.st_gid != 1000 ||
        (binder.st_mode & 07777) != 0660)
        return volume_failure(EINVAL);
    return bootstrap_xattr("/dev/binder", "u:object_r:binder_device:s0");
}

static int bootstrap_labeled_dir(const char *path, const char *label, mode_t mode)
{
    if (bootstrap_create_context(label))
        return -1;
    int error = mkdir(path, mode) ? errno : 0;
    if (bootstrap_create_context(NULL) && !error)
        error = errno;
    return error ? volume_failure(error) : bootstrap_xattr(path, label);
}

static int bootstrap_prepare(const struct volume_bundle *bundle)
{
    char root[VOLUME_PATH_MAX];
    if (bootstrap_verify_disk_inventory() || handoff_prepare_layout(bundle, root, 1) || chroot(root) || chdir("/") ||
        bootstrap_empty_dirs() || bootstrap_mount_views() || bootstrap_validate_selector() ||
        bootstrap_install_assets() || bootstrap_binder_mount() ||
        mount("selinuxfs", "/sys/fs/selinux", "selinuxfs", MS_NOSUID | MS_NODEV | MS_NOEXEC, NULL) ||
        bootstrap_enforcing(0))
        return -1;
    return 0;
}

/* Called only by the future VM19-style helper after entering init under the pinned enforcing policy. */
static int bootstrap_prepare_labeled_devices(int64_t end)
{
    const char expected[] = "u:r:init:s0";
    char context[80];
    if (getpid() <= 1 || getppid() != 1 || getuid() || geteuid())
        return volume_failure(EPERM);
    int fd = open("/proc/self/attr/current", O_RDONLY | O_NOFOLLOW | O_CLOEXEC);
    if (fd < 0)
        return volume_failure(EPERM);
    ssize_t length = read(fd, context, sizeof(context));
    close(fd);
    if ((length != sizeof(expected) - 1 &&
         (length != sizeof(expected) || (context[length - 1] != '\0' && context[length - 1] != '\n'))) ||
        memcmp(context, expected, sizeof(expected) - 1) || bootstrap_enforcing(1))
        return volume_failure(EPERM);
    if (bootstrap_private_dev(1) || bootstrap_link_binder() ||
        bootstrap_labeled_dir("/dev/socket", "u:object_r:socket_device:s0", 0755) ||
        bootstrap_labeled_dir("/dev/__properties__", "u:object_r:tmpfs:s0", 0711) ||
        bootstrap_labeled_dir("/dev/pts", "u:object_r:device:s0", 0755) ||
        mount("devpts", "/dev/pts", "devpts", MS_NOSUID | MS_NOEXEC, "gid=5,mode=0620,ptmxmode=0666") ||
        bootstrap_char("/dev/ptmx", "u:object_r:ptmx_device:s0", 0666, makedev(5, 2)) || bootstrap_verify_crng(end))
        return -1;
    return 0;
}

/* This offline artifact deliberately has no call site capable of executing donor init. */
static int bootstrap_android_stub(void)
{
    return volume_failure(ENOSYS);
}

#endif
