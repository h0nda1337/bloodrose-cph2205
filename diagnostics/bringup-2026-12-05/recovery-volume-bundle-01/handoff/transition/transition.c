/* SPDX-License-Identifier: BSD-2-Clause */
#define _GNU_SOURCE
#include <dirent.h>
#include <errno.h>
#include <fcntl.h>
#include <inttypes.h>
#include <poll.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <sys/mount.h>
#include <sys/prctl.h>
#include <sys/stat.h>
#include <sys/sysmacros.h>
#include <sys/wait.h>
#include <time.h>
#include <unistd.h>

#include "../../ram_volumes.h"
#include "../bootstrap.h"
#include "transition.h"

static const char preparer_argument[] = "--bloodrose-simpledrm-preparer";
static const char init_exec_label[] = "u:object_r:init_exec:s0";
static const char rootfs_label[] = "u:object_r:rootfs:s0";
static const char linker_label[] = "u:object_r:linkerconfig_file:s0";

const char *const br_second_stage_argv[] = {"/system/bin/init", "second_stage", NULL};
const char *const br_second_stage_env[] = {"ANDROID_ROOT=/system", "ANDROID_DATA=/data", NULL};

static int verified_executable_mount(int fd)
{
    struct statfs fs;
    struct statvfs mode;
    if (fstatfs(fd, &fs) || fstatvfs(fd, &mode) || (fs.f_type != TMPFS_MAGIC && fs.f_type != RAMFS_MAGIC) ||
        (mode.f_flag & (ST_RDONLY | ST_NOSUID | ST_NOEXEC)))
        return volume_failure(EPERM);
    return 0;
}

static int executable_metadata(int fd, struct stat *info)
{
    if (fstat(fd, info) || !S_ISREG(info->st_mode) || info->st_uid || info->st_gid || info->st_nlink != 1 ||
        (info->st_mode & 07777) != 0755 || info->st_size <= 0)
        return volume_failure(EINVAL);
    return verified_executable_mount(fd);
}

static int hash_file(int fd, uint64_t size, const char *expected)
{
    struct hash256 hash;
    char digest[65];
    unsigned char data[4096];
    hash_init(&hash);
    for (uint64_t offset = 0; offset < size;) {
        size_t request = size - offset < sizeof(data) ? (size_t)(size - offset) : sizeof(data);
        ssize_t count = pread(fd, data, request, (off_t)offset);
        if (count < 0 && errno == EINTR)
            continue;
        if (count <= 0)
            return count ? -1 : volume_failure(EIO);
        hash_update(&hash, data, (size_t)count);
        offset += (size_t)count;
    }
    hash_final(&hash, digest);
    return strcmp(digest, expected) ? volume_failure(EBADMSG) : 0;
}

static int hash_executable(int fd, const struct br_self_pin *pin)
{
    struct stat info;
    if (!pin || pin->bytes > 4U * 1024 * 1024 || strnlen(pin->sha256, sizeof(pin->sha256)) != 64 ||
        executable_metadata(fd, &info) || (uint64_t)info.st_size != pin->bytes)
        return volume_failure(EBADMSG);
    return hash_file(fd, pin->bytes, pin->sha256);
}

static int same_inode(const struct stat *first, const struct stat *second)
{
    return first->st_dev == second->st_dev && first->st_ino == second->st_ino;
}

static int verified_self_at(int fd, const char *path, int check_running)
{
    struct stat by_fd, by_path, running;
    if (executable_metadata(fd, &by_fd) || lstat(path, &by_path) || !S_ISREG(by_path.st_mode) ||
        !same_inode(&by_fd, &by_path))
        return volume_failure(EINVAL);
    if (check_running && (stat("/proc/self/exe", &running) || !same_inode(&by_fd, &running)))
        return volume_failure(EINVAL);
    return 0;
}

int br_bind_running_init(const char *staged_root, const struct br_self_pin *verified_manifest)
{
    char source[64], target[VOLUME_PATH_MAX], running_path[VOLUME_PATH_MAX];
    struct statfs root_fs;
    if (!staged_root || getpid() != 1 || getppid() != 0 || geteuid() ||
        statfs(staged_root, &root_fs) || root_fs.f_type != TMPFS_MAGIC || volume_join(target, staged_root, "init"))
        return volume_failure(EPERM);
    /* The magic link can still refer to the parent's mount object after clone.
     * Reopen its pathname in the new mount namespace and check the inode. */
    ssize_t length = readlink("/proc/self/exe", running_path, sizeof(running_path));
    if (length <= 0 || (size_t)length >= sizeof(running_path) || running_path[0] != '/')
        return volume_failure(EINVAL);
    running_path[length] = '\0';
    int running = open(running_path, O_RDONLY | O_NOFOLLOW | O_CLOEXEC);
    if (running < 0)
        return -1;
    int bound = 0;
    int target_fd = -1;
    int created = 0;
    int error = 0;
    if (verified_self_at(running, running_path, 1) || hash_executable(running, verified_manifest)) {
        error = errno;
        goto done;
    }
    target_fd = open(target, O_WRONLY | O_CREAT | O_EXCL | O_CLOEXEC | O_NOFOLLOW, 0700);
    if (target_fd < 0) {
        error = errno;
        goto done;
    }
    created = 1;
    int closed = close(target_fd);
    target_fd = -1;
    if (closed) {
        error = errno;
        goto done;
    }
    snprintf(source, sizeof(source), "/proc/self/fd/%d", running);
    if (mount(source, target, NULL, MS_BIND, NULL)) {
        error = errno;
        goto done;
    }
    bound = 1;
    target_fd = open(target, O_RDONLY | O_CLOEXEC | O_NOFOLLOW);
    if (target_fd < 0 || verified_self_at(target_fd, target, 1))
        error = errno;

done:
    if (target_fd >= 0)
        close(target_fd);
    close(running);
    if (error && bound)
        umount2(target, MNT_DETACH);
    if (error && created)
        unlink(target);
    return error ? volume_failure(error) : 0;
}

int br_policy_payload_read(int fd, unsigned char *data, size_t size)
{
    struct stat file;
    struct hash256 hash;
    char digest[65];
    if (!data || size != BR_SIMPLEDRM_POLICY_BYTES || fstat(fd, &file) || !S_ISREG(file.st_mode) ||
        file.st_uid || file.st_gid || file.st_nlink != 1 || (file.st_mode & 07777) != 0400 ||
        file.st_size != BR_SIMPLEDRM_POLICY_BYTES)
        return volume_failure(EINVAL);
    for (size_t offset = 0; offset < size;) {
        ssize_t count = pread(fd, data + offset, size - offset, (off_t)offset);
        if (count < 0 && errno == EINTR)
            continue;
        if (count <= 0)
            return count ? -1 : volume_failure(EIO);
        offset += (size_t)count;
    }
    hash_init(&hash);
    hash_update(&hash, data, size);
    hash_final(&hash, digest);
    return strcmp(digest, BR_SIMPLEDRM_POLICY_SHA) ? volume_failure(EBADMSG) : 0;
}

static int context_is(const char *wanted)
{
    char value[96];
    int fd = open("/proc/self/attr/current", O_RDONLY | O_CLOEXEC | O_NOFOLLOW);
    if (fd < 0)
        return -1;
    ssize_t bytes = read(fd, value, sizeof(value));
    close(fd);
    size_t length = strlen(wanted);
    if (bytes != (ssize_t)length && (bytes != (ssize_t)length + 1 ||
                                    (value[length] != '\0' && value[length] != '\n')))
        return volume_failure(EPERM);
    return memcmp(value, wanted, length) ? volume_failure(EPERM) : 0;
}

static int no_previous_policy(void)
{
    if (bootstrap_enforcing(0))
        return -1;
    int fd = open("/sys/fs/selinux/policy", O_RDONLY | O_CLOEXEC | O_NOFOLLOW);
    if (fd >= 0) {
        close(fd);
        return volume_failure(EBUSY);
    }
    return errno == EINVAL ? 0 : -1;
}

static int exact_label_fd(int fd, const char *label)
{
    char value[96];
    size_t length = strlen(label);
    ssize_t bytes = fgetxattr(fd, "security.selinux", value, sizeof(value));
    if (bytes != (ssize_t)length + 1 || memcmp(value, label, length + 1))
        return volume_failure(EPERM);
    return 0;
}

static int install_locked_policy(struct br_transition_result *result)
{
    const size_t size = BR_SIMPLEDRM_POLICY_BYTES;
    unsigned char *payload = malloc(size);
    if (!payload)
        return -1;
    struct statfs fs;
    struct stat info, root;
    int error = 0, load = -1;
    int source = open("/policy.bin", O_RDONLY | O_CLOEXEC | O_NOFOLLOW);
    if (source < 0 || fstatfs(source, &fs) || (fs.f_type != TMPFS_MAGIC && fs.f_type != RAMFS_MAGIC) ||
        fstat(source, &info) || stat("/", &root) || info.st_dev != root.st_dev ||
        br_policy_payload_read(source, payload, size)) {
        error = errno ? errno : EINVAL;
        goto done;
    }
    load = open("/sys/fs/selinux/load", O_WRONLY | O_CLOEXEC | O_NOFOLLOW);
    if (load < 0 || fstatfs(load, &fs) || (unsigned long)fs.f_type != SELINUX_MAGIC ||
        fstat(load, &info) || !S_ISREG(info.st_mode) || info.st_uid || no_previous_policy()) {
        error = errno ? errno : EINVAL;
        goto done;
    }
    result->policy_write_attempted = 1;
    ssize_t committed = write(load, payload, size);
    if (committed != (ssize_t)size)
        error = committed < 0 ? errno : EIO;

done:
    if (source >= 0)
        close(source);
    if (load >= 0)
        close(load);
    free(payload);
    return error ? volume_failure(error) : 0;
}

static int linkconfig(void)
{
    static const unsigned char content[] =
        "dir.manager = /system/bin/\n\n[manager]\n"
        "namespace.default.isolated = true\n"
        "namespace.default.search.paths = /system/lib64/bootstrap:/system/lib64\n"
        "namespace.default.permitted.paths = /system\n";
    const char *path = "/linkerconfig/ld.config.txt";
    if (mount("tmpfs", "/linkerconfig", "tmpfs", MS_NOSUID | MS_NODEV | MS_NOEXEC,
              "mode=0755,size=512k,noswap,rootcontext=u:object_r:linkerconfig_file:s0") ||
        bootstrap_create_context(linker_label))
        return -1;
    int fd = open(path, O_WRONLY | O_CREAT | O_EXCL | O_CLOEXEC | O_NOFOLLOW, 0644);
    int error = fd < 0 ? errno : 0;
    if (bootstrap_create_context(NULL) && !error)
        error = errno;
    if (!error && (bootstrap_write_all(fd, content, sizeof(content) - 1) || exact_label_fd(fd, linker_label)))
        error = errno;
    if (fd >= 0 && close(fd) && !error)
        error = errno;
    return error ? volume_failure(error) : 0;
}

int br_run_preparer_dispatch(int argc, char *const argv[])
{
    if (argc != 2 || strcmp(argv[0], "/init") || strcmp(argv[1], preparer_argument) ||
        getpid() <= 1 || getppid() != 1 || getuid() || geteuid() ||
        context_is("u:r:init:s0") || bootstrap_enforcing(1))
        return volume_failure(EPERM);
    int64_t now = volume_now();
    if (now < 0 || bootstrap_prepare_labeled_devices(now + 3500) ||
        mount("tmpfs", "/data", "tmpfs", MS_NOSUID | MS_NODEV,
              "mode=0771,uid=1000,gid=1000,size=192m,noswap,rootcontext=u:object_r:system_data_root_file:s0") ||
        mount("tmpfs", "/metadata", "tmpfs", MS_NOSUID | MS_NODEV | MS_NOEXEC,
              "mode=0770,uid=0,gid=1000,size=16m,noswap,rootcontext=u:object_r:metadata_file:s0") || linkconfig())
        return -1;
    return 0;
}

static int wait_for_preparer(pid_t pid, int64_t deadline)
{
    const struct timespec interval = {.tv_nsec = 25 * 1000 * 1000};
    for (;;) {
        int64_t now = volume_now();
        if (now < 0 || now >= deadline)
            return volume_failure(ETIMEDOUT);
        int status;
        pid_t observed = waitpid(pid, &status, WNOHANG);
        if (observed == pid)
            return WIFEXITED(status) && WEXITSTATUS(status) == 0 ? 0 : volume_failure(EIO);
        if (observed < 0 && errno != EINTR)
            return -1;
        nanosleep(&interval, NULL);
    }
}

static int donor_second_stage_is_pinned(void)
{
    static const char expected[] = "3b15692327ce9e30c7556ed3aeea67612dd53938bd27dd4b08c6949e34fdb64e";
    const off_t bytes = 2967456;
    int fd = open(br_second_stage_argv[0], O_RDONLY | O_CLOEXEC | O_NOFOLLOW);
    if (fd < 0)
        return -1;
    struct stat file;
    struct statfs fs;
    struct statvfs mode;
    int verified = !fstat(fd, &file) && S_ISREG(file.st_mode) && file.st_uid == 0 && file.st_gid == 2000 &&
                   file.st_nlink == 1 && file.st_size == bytes && (file.st_mode & 07777) == 0755 && !fstatfs(fd, &fs) &&
                   fs.f_type == EROFS_SUPER_MAGIC_V1 && !fstatvfs(fd, &mode) &&
                   (mode.f_flag & (ST_RDONLY | ST_NODEV | ST_NOEXEC | ST_NOSUID)) == (ST_RDONLY | ST_NODEV) &&
                   !exact_label_fd(fd, init_exec_label) && !hash_file(fd, (uint64_t)bytes, expected);
    close(fd);
    return verified ? 0 : volume_failure(EPERM);
}

int br_load_policy_and_prepare(const struct br_self_pin *verified_manifest, int64_t deadline,
                               struct br_transition_result *result)
{
    if (!result)
        return volume_failure(EINVAL);
    *result = (struct br_transition_result){.stage = "preflight"};
    int64_t now = volume_now();
    if (now < 0 || now >= deadline || getpid() != 1 || getppid() != 0 || getuid() || geteuid() ||
        prctl(PR_GET_NO_NEW_PRIVS, 0, 0, 0, 0) != 0 || context_is("kernel") || no_previous_policy() ||
        bootstrap_validate_selector() || bootstrap_check_asset(&bootstrap_assets[0]))
        return volume_failure(EPERM);
    int self = open("/init", O_RDONLY | O_CLOEXEC | O_NOFOLLOW);
    if (self < 0)
        return -1;
    result->stage = "pinned-self-inode";
    int error = 0;
    if (verified_self_at(self, "/init", 1) || hash_executable(self, verified_manifest)) {
        error = errno;
        goto done;
    }
    result->stage = "policy-load";
    if (install_locked_policy(result)) {
        error = errno;
        goto done;
    }
    result->stage = "loaded-kernel-and-rootfs-label";
    if (context_is("u:r:kernel:s0") || bootstrap_enforcing(1) || verified_self_at(self, "/init", 0) ||
        exact_label_fd(self, rootfs_label)) {
        error = errno;
        goto done;
    }
    result->stage = "relabel-pinned-self";
    if (fsetxattr(self, "security.selinux", init_exec_label, sizeof(init_exec_label), 0) ||
        exact_label_fd(self, init_exec_label) || verified_self_at(self, "/init", 0)) {
        error = errno;
        goto done;
    }
    result->stage = "self-exec-preparer";
    now = volume_now();
    if (now < 0 || now >= deadline) {
        error = ETIMEDOUT;
        goto done;
    }
    pid_t child = fork();
    if (child < 0) {
        error = errno;
        goto done;
    }
    if (!child) {
        char *const args[] = {"/init", (char *)preparer_argument, NULL};
        char *const env[] = {NULL};
        syscall(SYS_execveat, self, "", args, env, AT_EMPTY_PATH);
        _exit(102);
    }
    if (wait_for_preparer(child, deadline)) {
        error = errno;
        goto done;
    }
    result->preparer_verified = 1;
    result->stage = "donor-identity";
    if (donor_second_stage_is_pinned()) {
        error = errno;
        goto done;
    }
    result->stage = "second-stage-disabled";
    bootstrap_android_stub();
    error = ENOSYS;

done:
    close(self);
    return error ? volume_failure(error) : 0;
}
