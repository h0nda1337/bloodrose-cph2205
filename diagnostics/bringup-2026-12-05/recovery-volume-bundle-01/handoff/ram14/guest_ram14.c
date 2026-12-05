/* SPDX-License-Identifier: BSD-2-Clause */
/* Only for the sealed, diskless QEMU Android RAM experiment. */
#define main baseline_smoke_main
#include "../smoke14/guest.c"
#undef main

#include "../transition/transition.h"
#include "namespace_root.h"
#include <sched.h>

#ifdef BR_RAM14_PROFILE_GUEST_PALETTE
static const char runtime_token[] = "bloodrose.vm=motorola-ram14-guest-palette";
static const char runtime_compose[] = "androidboot.bloodrose.compose=guest";
enum { RUNTIME_WIDTH = 1080, RUNTIME_HEIGHT = 2400, RUNTIME_STRIDE = 4352 };
#else
static const char runtime_token[] = "bloodrose.vm=motorola-ram14-runtime";
static const char runtime_compose[] = "androidboot.bloodrose.compose=client";
enum { RUNTIME_WIDTH = 720, RUNTIME_HEIGHT = 1612, RUNTIME_STRIDE = 2880 };
#endif
static const char runtime_hardware[] = "androidboot.hardware=bloodrose_virt";
static const char runtime_kmsg_label[] = "u:object_r:kmsg_device:s0";
static const char runtime_dri_phase[] = "--bloodrose-prepare-simpledrm";
static const char runtime_ueventd_domain[] = "u:r:ueventd:s0";

#ifndef BR_RAM14_EXPECTED_MEMORY_MIB
#define BR_RAM14_EXPECTED_MEMORY_MIB 6144
#endif

struct android_ram_context {
    struct volume_bundle *batch;
    struct br_self_pin self;
#ifdef BR_RAM14_ROOTFS_BACKING
    struct stat backing[VOLUME_COUNT];
#endif
};

static void runtime_log(const char *stage, int error)
{
    char line[208];
    int length = snprintf(line, sizeof(line), "<3>BR_RAM14 stage=%s errno=%d\n", stage, error);
    if (length <= 0 || (size_t)length >= sizeof(line))
        return;
    if (write(STDERR_FILENO, line, (size_t)length) != length)
        (void)write(STDOUT_FILENO, line + 3, (size_t)length - 3);
}

static void runtime_helper_log(const char *stage, int code)
{
    int kmsg = open("/dev/kmsg", O_WRONLY | O_CLOEXEC | O_NOFOLLOW);
    if (kmsg < 0) {
        runtime_log(stage, code);
        return;
    }
    char line[160];
    int size = snprintf(line, sizeof(line), "<3>BR_RAM14 stage=%s errno=%d\n", stage, code);
    if (size > 0 && (size_t)size < sizeof(line))
        (void)write(kmsg, line, (size_t)size);
    close(kmsg);
}

static _Noreturn void runtime_poweroff(const char *stage, int error)
{
    runtime_log(stage, error);
    reboot(RB_POWER_OFF);
    _exit(120);
}

static int runtime_guest_identity(void)
{
    static const char board[] = "linux,dummy-virt";
    char compatible[64], command[4096], *again = NULL;
    int fd = open("/sys/firmware/devicetree/base/compatible", O_RDONLY | O_CLOEXEC | O_NOFOLLOW);
    if (fd < 0)
        return -1;
    ssize_t bytes = read(fd, compatible, sizeof(compatible));
    close(fd);
    if (bytes != sizeof(board) || memcmp(compatible, board, sizeof(board)) ||
        bootstrap_read_small("/proc/cmdline", command, sizeof(command), 0))
        return volume_failure(EPERM);
    unsigned phase = 0, hardware = 0, enforcing = 0, composer = 0;
    for (char *token = strtok_r(command, " \t\r\n", &again); token; token = strtok_r(NULL, " \t\r\n", &again)) {
        if (!strncmp(token, "bloodrose.vm=", sizeof("bloodrose.vm=") - 1)) {
            if (strcmp(token, runtime_token))
                return volume_failure(EPERM);
            ++phase;
        } else if (!strncmp(token, "androidboot.hardware=", sizeof("androidboot.hardware=") - 1)) {
            if (strcmp(token, runtime_hardware))
                return volume_failure(EPERM);
            ++hardware;
        } else if (!strncmp(token, "enforcing=", sizeof("enforcing=") - 1)) {
            if (strcmp(token, "enforcing=1"))
                return volume_failure(EPERM);
            ++enforcing;
        } else if (!strncmp(token, "androidboot.bloodrose.compose=", sizeof("androidboot.bloodrose.compose=") - 1)) {
            if (strcmp(token, runtime_compose))
                return volume_failure(EPERM);
            ++composer;
        }
    }
    return phase == 1 && hardware == 1 && enforcing == 1 && composer == 1 ? 0 : volume_failure(EPERM);
}

static int read_dt_address(const char *path, uint64_t *address);

static int runtime_framebuffer(void)
{
    /* The framebuffer must not alias the initial ramdisk or its early boot range. */
    const char path[] = "/sys/firmware/devicetree/base/chosen/framebuffer@180000000/reg";
    enum { CAPACITY = (RUNTIME_HEIGHT * RUNTIME_STRIDE + 4095) & ~4095 };
    const unsigned char expected[] = {0, 0, 0, 1, 0x80, 0, 0, 0, 0, 0, 0, 0,
                                      (CAPACITY >> 24) & 0xff, (CAPACITY >> 16) & 0xff,
                                      (CAPACITY >> 8) & 0xff, CAPACITY & 0xff};
    unsigned char bytes[sizeof(expected) + 1];
    int fd = open(path, O_RDONLY | O_CLOEXEC | O_NOFOLLOW);
    if (fd < 0)
        return -1;
    ssize_t count = read(fd, bytes, sizeof(bytes));
    close(fd);
    uint64_t width, height, stride;
    if (count != sizeof(expected) || memcmp(bytes, expected, sizeof(expected)) ||
        read_dt_address("/sys/firmware/devicetree/base/chosen/framebuffer@180000000/width", &width) ||
        read_dt_address("/sys/firmware/devicetree/base/chosen/framebuffer@180000000/height", &height) ||
        read_dt_address("/sys/firmware/devicetree/base/chosen/framebuffer@180000000/stride", &stride) ||
        width != RUNTIME_WIDTH || height != RUNTIME_HEIGHT || stride != RUNTIME_STRIDE)
        return volume_failure(EINVAL);
    return 0;
}

static int read_dt_address(const char *path, uint64_t *address)
{
    unsigned char bytes[9];
    int fd = open(path, O_RDONLY | O_CLOEXEC | O_NOFOLLOW);
    if (fd < 0)
        return -1;
    ssize_t count = read(fd, bytes, sizeof(bytes));
    close(fd);
    if (count != 4 && count != 8)
        return volume_failure(EINVAL);
    *address = 0;
    for (ssize_t i = 0; i < count; ++i)
        *address = (*address << 8) | bytes[i];
    return 0;
}

static int runtime_actual_initrd(uint64_t *start, uint64_t *end)
{
    if (read_dt_address("/sys/firmware/devicetree/base/chosen/linux,initrd-start", start) ||
        read_dt_address("/sys/firmware/devicetree/base/chosen/linux,initrd-end", end))
        return -1;
    if (*start < UINT64_C(0x40000000) || *end <= *start || *end > UINT64_C(0x180000000) ||
        *end - *start < VOLUME_BUNDLE_BYTES)
        return volume_failure(ERANGE);
    return 0;
}

static int runtime_memory(void)
{
    unsigned char bytes[17];
    int fd = open("/sys/firmware/devicetree/base/memory@40000000/reg", O_RDONLY | O_CLOEXEC | O_NOFOLLOW);
    if (fd < 0)
        return -1;
    ssize_t count = read(fd, bytes, sizeof(bytes));
    close(fd);
    if (count != 16)
        return volume_failure(EINVAL);
    uint64_t base = 0, size = 0;
    for (size_t i = 0; i < 8; ++i) {
        base = (base << 8) | bytes[i];
        size = (size << 8) | bytes[8 + i];
    }
    return base == UINT64_C(0x40000000) && size == (uint64_t)BR_RAM14_EXPECTED_MEMORY_MIB * 1024 * 1024 ? 0 :
           volume_failure(EPERM);
}

#ifdef BR_RAM14_ROOTFS_BACKING
static int runtime_rootfs_capacity(void)
{
    struct statvfs info;
    char report[192];
    if (statvfs("/", &info) || !info.f_frsize)
        return volume_failure(EIO);
    uint64_t total = (uint64_t)info.f_blocks * info.f_frsize;
    uint64_t available = (uint64_t)info.f_bavail * info.f_frsize;
    uint64_t needed = VOLUME_BUNDLE_BYTES + UINT64_C(32) * 1024 * 1024;
    int length = snprintf(report, sizeof(report), "<3>BR_RAM14 rootfs_total=%" PRIu64 " rootfs_available=%" PRIu64
                          " rootfs_backing_required=%" PRIu64 "\n", total, available, needed);
    if (length <= 0 || (size_t)length >= sizeof(report) || write(STDERR_FILENO, report, (size_t)length) != length)
        return volume_failure(EIO);
    return available >= needed ? 0 : volume_failure(ENOSPC);
}
#endif

static int runtime_read_pin(struct br_self_pin *pin)
{
    char row[120], formatted[120];
    if (bootstrap_read_small("/fixtures/self.pin", row, sizeof(row), 0) ||
        sscanf(row, "%" SCNu64 " %64[0-9a-f]", &pin->bytes, pin->sha256) != 2 ||
        strlen(pin->sha256) != 64 || !pin->bytes || pin->bytes > 4 * 1024 * 1024)
        return volume_failure(EINVAL);
    snprintf(formatted, sizeof(formatted), "%" PRIu64 " %s\n", pin->bytes, pin->sha256);
    return strcmp(row, formatted) ? volume_failure(EINVAL) : 0;
}

static int runtime_copy_policy(const char *root)
{
    char path[VOLUME_PATH_MAX];
    const size_t size = BR_SIMPLEDRM_POLICY_BYTES;
    unsigned char *data = malloc(size);
    if (!data)
        return -1;
    int error = 0, output = -1;
    int source = open("/fixtures/policy.bin", O_RDONLY | O_CLOEXEC | O_NOFOLLOW);
    if (source < 0 || br_policy_payload_read(source, data, size) || volume_join(path, root, "policy.bin")) {
        error = errno;
    } else {
        output = open(path, O_WRONLY | O_CREAT | O_EXCL | O_CLOEXEC | O_NOFOLLOW, 0400);
        if (output < 0 || bootstrap_write_all(output, data, size))
            error = errno;
    }
    if (output >= 0 && close(output) && !error)
        error = errno;
    if (source >= 0 && close(source) && !error)
        error = errno;
    free(data);
    return error ? volume_failure(error) : 0;
}

static int runtime_verify_namespace_paths(void)
{
    struct stat cgroups, donor, after;
    if (bootstrap_check_asset(&bootstrap_assets[0]) || stat("/etc/cgroups.json", &cgroups) ||
        stat("/system/etc/cgroups.json", &donor) || !S_ISREG(cgroups.st_mode) ||
        cgroups.st_ino != donor.st_ino || cgroups.st_dev != donor.st_dev || cgroups.st_size <= 0)
        return volume_failure(EINVAL);
    int bootstrap = open("/proc/self/ns/mnt", O_RDONLY | O_CLOEXEC);
    if (bootstrap < 0)
        return -1;
    int status = unshare(CLONE_NEWNS) || setns(bootstrap, CLONE_NEWNS) ||
                 bootstrap_check_asset(&bootstrap_assets[0]) || stat("/etc/cgroups.json", &after) ||
                 after.st_ino != cgroups.st_ino || after.st_dev != cgroups.st_dev || after.st_size != cgroups.st_size;
    int error = errno;
    close(bootstrap);
    return status ? volume_failure(error ? error : EIO) : 0;
}

static int runtime_mount_etc(void)
{
    struct statfs fs;
    struct statvfs flags;
    unsigned long mode = MS_RDONLY | MS_NODEV | MS_NOSUID | MS_NOEXEC;
    unsigned long required = ST_RDONLY | ST_NODEV | ST_NOSUID | ST_NOEXEC;
    if (mount("/system/etc", "/etc", NULL, MS_BIND, NULL) ||
        mount(NULL, "/etc", NULL, MS_BIND | MS_REMOUNT | mode, NULL) || statfs("/etc", &fs) ||
        statvfs("/etc", &flags) || fs.f_type != EROFS_SUPER_MAGIC_V1 || (flags.f_flag & required) != required)
        return volume_failure(EINVAL);
    return 0;
}

static int runtime_prepare_root(struct android_ram_context *context)
{
    char root[VOLUME_PATH_MAX];
    if (handoff_prepare_layout(context->batch, root, 1) || br_bind_running_init(root, &context->self) ||
        runtime_copy_policy(root) || install_namespace_root(root) || bootstrap_empty_dirs() || bootstrap_mount_views() ||
        bootstrap_validate_selector() || runtime_guest_identity() || bootstrap_verify_disk_inventory() ||
        runtime_framebuffer() || runtime_mount_etc() || bootstrap_install_assets() ||
        runtime_verify_namespace_paths() ||
        bootstrap_binder_mount() ||
        mount(NULL, "/sys", NULL, MS_REMOUNT | MS_NOSUID | MS_NODEV | MS_NOEXEC, NULL) ||
        mount("selinuxfs", "/sys/fs/selinux", "selinuxfs", MS_NOSUID | MS_NODEV | MS_NOEXEC, NULL) ||
        bootstrap_enforcing(0))
        return -1;
    return 0;
}

static int runtime_simpledrm_node(void)
{
    static const char card_path[] = "/dev/dri/card0";
    static const char label[] = "u:object_r:dri_device:s0";
    static const char dev_class[] = "/sys/class/drm/card0";
    static const char drm_path[] = "/sys/devices/platform/180000000.framebuffer/drm/card0";
    static const char driver[] = "/sys/bus/platform/drivers/simple-framebuffer";
    const uid_t root = 0;
    const gid_t graphics = 1003;
    const mode_t mode = 0666;
    struct statfs fs;
    struct stat node;
    dev_t number;
    if (statfs("/dev", &fs) || fs.f_type != TMPFS_MAGIC ||
        !volume_same_path(dev_class, drm_path) || !volume_same_path("/sys/class/drm/card0/device/driver", driver) ||
        volume_device("/sys/class/drm/card0/dev", &number) || number != makedev(226, 0) ||
        !lstat("/sys/class/drm/card1", &node) || errno != ENOENT ||
        !lstat("/sys/class/drm/renderD128", &node) || errno != ENOENT)
        return volume_failure(ENODEV);
    if (bootstrap_labeled_dir("/dev/dri", "u:object_r:device:s0", 0755) || bootstrap_create_context(label))
        return -1;
    int error = mknod(card_path, S_IFCHR | mode, number) ? errno : 0;
    if (bootstrap_create_context(NULL) && !error)
        error = errno;
    if (error)
        return volume_failure(error);
    if (chown(card_path, root, graphics) || chmod(card_path, mode) || lstat(card_path, &node) ||
        !S_ISCHR(node.st_mode) || node.st_rdev != number || node.st_uid != root || node.st_gid != graphics ||
        (node.st_mode & 07777) != mode || bootstrap_xattr(card_path, label))
        return volume_failure(EINVAL);
    runtime_helper_log("prepared-simpledrm-card0-dri-device-root-graphics-0666", 0);
    return 0;
}

static int runtime_dri_helper(void)
{
    char actual[80];
    int attr = open("/proc/self/attr/current", O_RDONLY | O_CLOEXEC | O_NOFOLLOW);
    if (attr < 0) {
        runtime_helper_log("dri-ueventd-context-open-failed", errno);
        return 105;
    }
    ssize_t bytes = read(attr, actual, sizeof(actual));
    close(attr);
    const size_t length = sizeof(runtime_ueventd_domain) - 1;
    if (getpid() <= 2 || getppid() <= 1 || getuid() || geteuid() ||
        (bytes != (ssize_t)length && (bytes != (ssize_t)length + 1 ||
                                      (actual[length] != '\0' && actual[length] != '\n'))) ||
        memcmp(actual, runtime_ueventd_domain, length) || bootstrap_enforcing(1)) {
        runtime_helper_log("dri-ueventd-context-verification-failed", EPERM);
        return 105;
    }
    if (!runtime_simpledrm_node())
        return 0;
    runtime_helper_log("prepare-dri-card0-failed", errno);
    return 106;
}

static int runtime_preparer(int argc, char **argv)
{
    if (argc == 2 && !strcmp(argv[0], "/init") && !strcmp(argv[1], runtime_dri_phase))
        return runtime_dri_helper();
    if (br_run_preparer_dispatch(argc, argv)) {
        runtime_helper_log("baseline-init-preparer-failed", errno);
        return 100;
    }
    runtime_helper_log("baseline-init-preparer-complete", 0);
    pid_t worker = fork();
    if (worker < 0) {
        runtime_helper_log("dri-ueventd-helper-fork-failed", errno);
        return 107;
    }
    if (!worker) {
        int attr = open("/proc/self/attr/exec", O_WRONLY | O_CLOEXEC | O_NOFOLLOW);
        if (attr < 0 || write(attr, runtime_ueventd_domain, sizeof(runtime_ueventd_domain)) != sizeof(runtime_ueventd_domain) ||
            close(attr)) {
            runtime_helper_log("dri-ueventd-setexec-failed", errno);
            _exit(108);
        }
        char *const child_args[] = {"/init", (char *)runtime_dri_phase, NULL};
        char *const child_env[] = {NULL};
        execve("/init", child_args, child_env);
        runtime_helper_log("dri-ueventd-helper-exec-failed", errno);
        _exit(109);
    }
    const struct timespec delay = {.tv_nsec = 20 * 1000 * 1000};
    for (unsigned tries = 0; tries < 175; ++tries) {
        int code;
        pid_t finished = waitpid(worker, &code, WNOHANG);
        if (finished == worker) {
            if (WIFEXITED(code) && WEXITSTATUS(code) == 0)
                return 0;
            runtime_helper_log("dri-ueventd-helper-wait-status", code);
            return 110;
        }
        if (finished < 0 && errno != EINTR)
            return 111;
        nanosleep(&delay, NULL);
    }
    kill(worker, SIGKILL);
    return 112;
}

#ifdef BR_RAM14_ROOTFS_BACKING
struct backing_observation {
    int fd;
    off_t offset;
    unsigned char sample[64];
};

static int open_backing_readers(const struct android_ram_context *context, struct backing_observation readers[VOLUME_COUNT])
{
    for (size_t i = 0; i < VOLUME_COUNT; ++i) {
        char path[80];
        struct stat info;
        snprintf(path, sizeof(path), "/proc/1/fd/%d", context->batch->entries[i].image);
        int fd = open(path, O_RDONLY | O_CLOEXEC);
        if (fd < 0 || fstat(fd, &info) || !S_ISREG(info.st_mode) || info.st_uid || info.st_gid || info.st_nlink ||
            info.st_dev != context->backing[i].st_dev || info.st_ino != context->backing[i].st_ino ||
            (uint64_t)info.st_size != volume_pins[i].size)
            return volume_failure(EINVAL);
        readers[i].fd = fd;
        readers[i].offset = i == 0 ? UINT64_C(675392) * 512 : (off_t)volume_pins[i].size - 4096;
        if (pread(fd, readers[i].sample, sizeof(readers[i].sample), readers[i].offset) != sizeof(readers[i].sample))
            return volume_failure(EIO);
    }
    return 0;
}

static int prepolicy_real_donor_read(void)
{
    static const char expected[] = "3b15692327ce9e30c7556ed3aeea67612dd53938bd27dd4b08c6949e34fdb64e";
    unsigned char bytes[65536];
    struct hash256 sum;
    uint64_t size = 0;
    char digest[65];
    int fd = open(br_second_stage_argv[0], O_RDONLY | O_CLOEXEC | O_NOFOLLOW);
    if (fd < 0)
        return -1;
    hash_init(&sum);
    ssize_t count;
    while ((count = read(fd, bytes, sizeof(bytes))) > 0) {
        size += (size_t)count;
        if (size > 2967456)
            break;
        hash_update(&sum, bytes, (size_t)count);
    }
    close(fd);
    hash_final(&sum, digest);
    return count == 0 && size == 2967456 && !strcmp(digest, expected) ? 0 : volume_failure(EIO);
}

static int verify_rootfs_backings(struct backing_observation readers[VOLUME_COUNT])
{
    static const char rootfs[] = "u:object_r:rootfs:s0";
    char label[64];
    unsigned char sample[64];
    for (size_t i = 0; i < VOLUME_COUNT; ++i) {
        struct backing_observation *item = &readers[i];
        if (fgetxattr(item->fd, "security.selinux", label, sizeof(label)) != sizeof(rootfs) ||
            memcmp(label, rootfs, sizeof(rootfs)) ||
            pread(item->fd, sample, sizeof(sample), item->offset) != sizeof(sample) ||
            memcmp(sample, item->sample, sizeof(sample)))
            return volume_failure(EIO);
        close(item->fd);
    }
    return 0;
}
#endif

static int runtime_android_pid1(void *argument)
{
    struct android_ram_context *context = argument;
#ifdef BR_RAM14_ROOTFS_BACKING
    struct backing_observation readers[VOLUME_COUNT] = {0};
    if (open_backing_readers(context, readers)) {
        runtime_log("pin-rootfs-backing-readers", errno);
        return 104;
    }
#endif
    if (runtime_prepare_root(context)) {
        runtime_log("runtime-root-preparation", errno);
        return 101;
    }
    runtime_log("nested-root-pinned-rc-and-binderfs", 0);
    runtime_log("namespace-roundtrip-preserved-pinned-rc-and-cgroups", 0);
#ifdef BR_RAM14_ROOTFS_BACKING
    if (prepolicy_real_donor_read()) {
        runtime_log("real-donor-init-prepolicy-read", errno);
        return 105;
    }
    runtime_log("real-donor-init-prepolicy-sha-ok", 0);
#endif
    struct br_transition_result result;
    int status = br_load_policy_and_prepare(&context->self, volume_now() + 20000, &result);
    int transition_error = errno;
#ifdef BR_RAM14_ROOTFS_BACKING
    if (result.preparer_verified) {
        if (verify_rootfs_backings(readers)) {
            runtime_log("rootfs-postpolicy-backing-check", errno);
            return 106;
        }
        runtime_log("five-rootfs-backing-labels-and-postpolicy-reads", 0);
    }
#endif
    if (status >= 0 || !result.policy_write_attempted || !result.preparer_verified ||
        transition_error != ENOSYS || strcmp(result.stage, "second-stage-disabled")) {
        runtime_log(result.stage, transition_error);
        return 102;
    }
    /* A prior local board check ran before global SELinux was loaded.  The
     * checked donor is a read-only EROFS inode in this private mount namespace. */
    runtime_log("motorola-init-second-stage-exec", 0);
    char *const argv[] = {(char *)br_second_stage_argv[0], (char *)br_second_stage_argv[1], NULL};
    char *const env[] = {(char *)br_second_stage_env[0], (char *)br_second_stage_env[1], NULL};
    execve(br_second_stage_argv[0], argv, env);
    runtime_log("motorola-init-exec-failed", errno);
    return 103;
}

static int release_initrd_images(void)
{
    char path[VOLUME_PATH_MAX];
    for (size_t i = 0; i < VOLUME_COUNT; ++i) {
        int length = snprintf(path, sizeof(path), "/fixtures/%s.erofs", volume_pins[i].name);
        if (length <= 0 || (size_t)length >= sizeof(path) || unlink(path))
            return -1;
    }
    return 0;
}

static int stage_runtime_batch(struct volume_bundle *batch)
{
    int fd[2];
    if (socketpair(AF_UNIX, SOCK_STREAM | SOCK_NONBLOCK | SOCK_CLOEXEC, 0, fd))
        return -1;
    pid_t sender = fork();
    if (sender < 0)
        return -1;
    if (!sender) {
        close(fd[0]);
        _exit(fixture_sender(fd[1], batch->end) ? 1 : 0);
    }
    close(fd[1]);
    char finished[] = "DONE\n";
    int status = volume_receive_bundle(fd[0], batch);
    if (!status)
        status = volume_line_send(fd[0], finished, batch);
    int error = errno;
    close(fd[0]);
    const struct timespec interval = {.tv_nsec = 10 * 1000 * 1000};
    for (unsigned tries = 0; tries < 100; ++tries) {
        int code;
        pid_t observed = waitpid(sender, &code, WNOHANG);
        if (observed == sender)
            return status || code ? volume_failure(status ? error : EIO) : release_initrd_images();
        if (observed < 0 && errno != EINTR)
            return -1;
        nanosleep(&interval, NULL);
    }
    return volume_failure(ETIMEDOUT);
}

int main(int argc, char **argv)
{
    if (argc != 1)
        return runtime_preparer(argc, argv);
    const char release[] = "6.6.89-cph2205-lab-";
    struct utsname system;
    if (getpid() != 1 || getuid() || geteuid() || uname(&system) || strcmp(system.machine, "aarch64") ||
        strncmp(system.release, release, sizeof(release) - 1) || strncmp(system.version, "#14 ", 4))
        return 125;
    unsigned long flags = MS_NOSUID | MS_NODEV | MS_NOEXEC;
    if (mount("proc", "/proc", "proc", flags, NULL) || mount("sysfs", "/sys", "sysfs", flags, NULL) ||
        runtime_guest_identity() || runtime_framebuffer() || runtime_memory()) {
        runtime_log("verified-virtual-target-required", errno);
        for (;;)
            pause();
    }
    signal(SIGPIPE, SIG_IGN);
    if (bootstrap_verify_disk_inventory() || mount("tmpfs", "/tmp", "tmpfs", flags, "size=16m,noswap,mode=0700") ||
        mount("tmpfs", "/dev", "tmpfs", MS_NOSUID | MS_NOEXEC, "size=4m,noswap,mode=0755") ||
        mknod("/dev/kmsg", S_IFCHR | 0600, makedev(1, 11)) ||
        setxattr("/dev/kmsg", "security.selinux", runtime_kmsg_label, sizeof(runtime_kmsg_label), 0))
        runtime_poweroff("virtual-ram-inventory-or-kmsg", errno);
    int kmsg = open("/dev/kmsg", O_WRONLY | O_CLOEXEC | O_NOFOLLOW);
    if (kmsg < 0 || dup2(kmsg, STDERR_FILENO) < 0)
        runtime_poweroff("kmsg-open", errno);
    if (kmsg != STDERR_FILENO)
        close(kmsg);
    runtime_log("verified-ram14-qemu-and-no-disks", 0);
    uint64_t initrd_start, initrd_end;
    if (runtime_actual_initrd(&initrd_start, &initrd_end))
        runtime_poweroff("virtual-initrd-range-not-certified", errno);
    dprintf(STDERR_FILENO, "<3>BR_RAM14 initrd_start=%" PRIx64 " initrd_end=%" PRIx64 " framebuffer=180000000\n",
            initrd_start, initrd_end);
#ifdef BR_RAM14_ROOTFS_BACKING
    if (runtime_rootfs_capacity())
        runtime_poweroff("rootfs-capacity-below-sealed-backing-need", errno);
#endif
    struct volume_bundle batch = {.control = -1, .end = volume_now() + 300000, .guard = guard};
    for (size_t i = 0; i < VOLUME_COUNT; ++i) {
        batch.entries[i].loop = -1;
        batch.entries[i].image = -1;
    }
    struct android_ram_context context = {.batch = &batch};
    if (runtime_read_pin(&context.self) || stage_runtime_batch(&batch)) {
        int error = errno;
        runtime_log(batch.stage ? batch.stage : "runtime-manifest", error);
        volume_cleanup(&batch);
        runtime_poweroff("runtime-ram-batch-rejected", error);
    }
    runtime_log("five-pinned-android-erofs-only-in-ram", 0);
#ifdef BR_RAM14_ROOTFS_BACKING
    for (size_t i = 0; i < VOLUME_COUNT; ++i) {
        if (fstat(batch.entries[i].image, &context.backing[i])) {
            int error = errno;
            volume_cleanup(&batch);
            runtime_poweroff("runtime-rootfs-backing-manifest", error);
        }
    }
#endif
    struct timespec deadline;
    if (clock_gettime(CLOCK_BOOTTIME, &deadline))
        runtime_poweroff("runtime-supervisor-clock", errno);
    deadline.tv_sec += 390;
    struct handoff_report result = supervise_android(&deadline, runtime_android_pid1, &context);
    if (result.reason == HANDOFF_EXPIRED)
        runtime_poweroff("runtime-observation-deadline", result.problem);
    char stage[110];
    snprintf(stage, sizeof(stage), "runtime-exit-reason-%d-reaped-%d-wait-%d", result.reason, result.reaped, result.status);
    runtime_poweroff(stage, result.problem);
}
