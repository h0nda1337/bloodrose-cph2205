#define _GNU_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <sys/mount.h>
#include <sys/reboot.h>
#include <sys/stat.h>
#include <sys/statvfs.h>
#include <sys/syscall.h>
#include <sys/utsname.h>
#include <sys/xattr.h>
#include <unistd.h>

enum { POLICY_BYTES = 1222836 };
static const char init_label[] = "u:object_r:init_exec:s0";
static const char kmsg_label[] = "u:object_r:kmsg_device:s0";
static const char label_key[] = "security.selinux";
static const char current_context[] = "/proc/self/attr/current";
static int serial = -1;
#ifdef BLOODROSE_VM_MANAGER
static bool manager_trial;
static bool ping_trial;
static bool android_init_trial;
static bool android_services_trial;
static bool android_apex_trial;
static bool android_normal_apex_trial;
static bool android_full_system_trial;
static bool android_odsign_trial;
static bool android_runtime_tools_trial;
#endif

struct selinux_status {
    uint32_t version, sequence, enforcing, policyload, deny_unknown;
};

static void log_stage(const char *stage, int error)
{
    char message[192];
    int written = snprintf(message, sizeof(message), "BLOODROSE_VM stage=%s errno=%d\n", stage, error);
    if (written <= 0 || (size_t)written >= sizeof(message))
        return;
    if (serial >= 0)
        (void)write(serial, message, (size_t)written);
    int kmsg = open("/dev/kmsg", O_WRONLY | O_CLOEXEC | O_NOFOLLOW);
    if (kmsg >= 0) {
        (void)write(kmsg, message, (size_t)written);
        close(kmsg);
    }
}

static _Noreturn void stop(const char *stage, int error, bool success)
{
    log_stage(stage, error);
    reboot(success ? RB_POWER_OFF : RB_AUTOBOOT);
    _exit(121);
}

static ssize_t read_text(const char *path, char *text, size_t capacity)
{
    int fd = open(path, O_RDONLY | O_CLOEXEC | O_NOFOLLOW);
    if (fd < 0)
        return -1;
    ssize_t bytes = read(fd, text, capacity - 1);
    int error = errno;
    close(fd);
    errno = error;
    if (bytes >= 0)
        text[bytes] = '\0';
    return bytes;
}

static bool read_exact_text(const char *path, const char *expected)
{
    char text[128];
    if (read_text(path, text, sizeof(text)) < 0)
        return false;
    text[strcspn(text, "\r\n")] = '\0';
    return !strcmp(text, expected);
}

static bool expected_guest(bool *load, bool *negative)
{
    static const char fsverity_profile[] = "bloodrose.vm=android-full-fsverity";
    struct utsname system;
    char device[256], command[4096], *state = NULL;
    if (getpid() != 1 || getuid() || geteuid() || uname(&system) != 0 || strcmp(system.machine, "aarch64") ||
        strncmp(system.release, "6.6.89-cph2205-lab-", sizeof("6.6.89-cph2205-lab-") - 1) ||
        (strncmp(system.version, "#10 ", 4) && strncmp(system.version, "#11 ", 4) &&
         strncmp(system.version, "#12 ", 4)) ||
        read_text("/sys/firmware/devicetree/base/compatible", device, sizeof(device)) <= 0 ||
        strcmp(device, "linux,dummy-virt") || read_text("/proc/cmdline", command, sizeof(command)) <= 0)
        return false;
    unsigned matches = 0, enforcing = 0;
    bool fsverity_kernel = !strncmp(system.version, "#12 ", 4);
    for (char *arg = strtok_r(command, " \n", &state); arg; arg = strtok_r(NULL, " \n", &state)) {
        if (!strcmp(arg, "enforcing=1"))
            enforcing++;
        else if (!strncmp(arg, "enforcing=", 10) || !strncmp(arg, "cph2205.recovery=", 17))
            return false;
        bool fsverity_trial = !strcmp(arg, fsverity_profile);
        if (!strncmp(arg, "bloodrose.vm=", sizeof("bloodrose.vm=") - 1) && fsverity_kernel != fsverity_trial)
            return false;
        if (!strcmp(arg, "bloodrose.vm=baseline")) {
            *load = false;
            matches++;
        } else if (!strcmp(arg, "bloodrose.vm=transition") || !strcmp(arg, "bloodrose.vm=missing-policy")) {
            *load = true;
            *negative = !strcmp(arg, "bloodrose.vm=missing-policy");
            matches++;
#ifdef BLOODROSE_VM_MANAGER
        } else if ((!strcmp(arg, "bloodrose.vm=manager") || !strcmp(arg, "bloodrose.vm=manager-ping")) &&
                   !strncmp(system.version, "#11 ", 4)) {
            manager_trial = true;
            ping_trial = !strcmp(arg, "bloodrose.vm=manager-ping");
            *load = true;
            matches++;
        } else if ((!strcmp(arg, "bloodrose.vm=android-init") || !strcmp(arg, "bloodrose.vm=android-services") ||
                    !strcmp(arg, "bloodrose.vm=android-apex") || !strcmp(arg, "bloodrose.vm=android-normal-apex") ||
                    !strcmp(arg, "bloodrose.vm=android-full-art") || !strcmp(arg, "bloodrose.vm=android-full-odsign") ||
                    !strcmp(arg, "bloodrose.vm=android-full-runtime-tools") || fsverity_trial) &&
                   (!strncmp(system.version, "#11 ", 4) || fsverity_trial)) {
            android_init_trial = true;
            android_services_trial = !strcmp(arg, "bloodrose.vm=android-services");
            android_runtime_tools_trial = !strcmp(arg, "bloodrose.vm=android-full-runtime-tools");
            android_odsign_trial = android_runtime_tools_trial || fsverity_trial ||
                                   !strcmp(arg, "bloodrose.vm=android-full-odsign");
            android_full_system_trial = android_odsign_trial || !strcmp(arg, "bloodrose.vm=android-full-art");
            android_normal_apex_trial = android_full_system_trial || !strcmp(arg, "bloodrose.vm=android-normal-apex");
            android_apex_trial = android_normal_apex_trial || !strcmp(arg, "bloodrose.vm=android-apex");
            *load = true;
            matches++;
#endif
        }
    }
    return matches == 1 && enforcing == 1;
}

static bool status_page(bool loaded)
{
    struct selinux_status status;
    int fd = open("/sys/fs/selinux/status", O_RDONLY | O_CLOEXEC | O_NOFOLLOW);
    if (fd < 0)
        return false;
    ssize_t got = read(fd, &status, sizeof(status));
    close(fd);
    return got == sizeof(status) && status.version == 1 && !(status.sequence & 1) && status.enforcing == 1 &&
           status.deny_unknown <= 1 && (loaded ? status.policyload > 0 : status.policyload == 0);
}

static bool exact_inode(int fd)
{
    struct stat on_fd, by_path, root;
    struct statvfs flags;
    return !fstat(fd, &on_fd) && !lstat("/init", &by_path) && !stat("/", &root) && !fstatvfs(fd, &flags) &&
           S_ISREG(on_fd.st_mode) && on_fd.st_uid == 0 && on_fd.st_gid == 0 && on_fd.st_nlink == 1 &&
           (on_fd.st_mode & 07777) == 0755 && on_fd.st_dev == root.st_dev &&
           on_fd.st_dev == by_path.st_dev && on_fd.st_ino == by_path.st_ino && !(flags.f_flag & (ST_NOSUID | ST_NOEXEC));
}

static bool exact_label(int fd, const char *wanted)
{
    char observed[96] = {0};
    ssize_t size = fgetxattr(fd, label_key, observed, sizeof(observed) - 1);
    return size > 0 && !strcmp(observed, wanted);
}

#ifdef BLOODROSE_VM_MANAGER
#include "guest_manager.h"
#endif

static _Noreturn void handoff(void)
{
    int image = open("/init", O_RDONLY | O_CLOEXEC | O_NOFOLLOW);
    if (image < 0 || !exact_inode(image))
        stop("init-inode", errno, false);
    int input = open("/policy.bin", O_RDONLY | O_CLOEXEC | O_NOFOLLOW);
    struct stat metadata;
    if (input < 0 || fstat(input, &metadata) || !S_ISREG(metadata.st_mode) || metadata.st_size != POLICY_BYTES)
        stop("policy-input", input < 0 ? errno : EINVAL, false);
    void *policy = mmap(NULL, POLICY_BYTES, PROT_READ, MAP_PRIVATE, input, 0);
    if (policy == MAP_FAILED || close(input))
        stop("map-policy", errno, false);
    /* Cache policy data before the initial policy starts checking mapped files. */
    volatile uint8_t resident = 0;
    const uint8_t *bytes = policy;
    for (size_t offset = 0; offset < POLICY_BYTES; offset += 4096)
        resident ^= bytes[offset];
    (void)resident;
    if (setxattr("/dev/kmsg", label_key, kmsg_label, sizeof(kmsg_label), 0)) {
        if (errno != EOPNOTSUPP)
            stop("prepare-kmsg-label", errno, false);
        log_stage("kmsg-label-unsupported", errno);
    }
    int load = open("/sys/fs/selinux/load", O_WRONLY | O_CLOEXEC | O_NOFOLLOW);
    if (load < 0)
        stop("open-load", errno, false);
    log_stage("before-policy-load", 0);
    ssize_t committed = write(load, policy, POLICY_BYTES);
    int error = errno;
    close(load);
    munmap(policy, POLICY_BYTES);
    if (committed != POLICY_BYTES)
        stop("policy-load", committed < 0 ? error : EIO, false);
    if (!read_exact_text(current_context, "u:r:kernel:s0"))
        stop("kernel-postload-context", EINVAL, false);
    if (!status_page(true))
        stop("kernel-postload-status", EINVAL, false);
    if (!exact_inode(image) || !exact_label(image, "u:object_r:rootfs:s0"))
        stop("kernel-postload-init-inode", EINVAL, false);
    log_stage("policy-loaded-kernel", 0);
    if (fsetxattr(image, label_key, init_label, sizeof(init_label), 0) || !exact_label(image, init_label) || !exact_inode(image))
        stop("init-exec-label", errno, false);
#ifdef BLOODROSE_VM_MANAGER
    if (android_init_trial)
        handoff_android_init(image);
    const char *phase = "--phase2-virt";
    if (manager_trial)
        phase = ping_trial ? "--phase2-manager-ping-virt" : "--phase2-manager-virt";
#else
    const char *phase = "--phase2-virt";
#endif
    char *const arguments[] = {"/init", (char *)phase, NULL};
    char *const environment[] = {NULL};
    syscall(SYS_execveat, image, "", arguments, environment, AT_EMPTY_PATH);
    stop("execveat-phase2", errno, false);
}

int main(int argc, char **argv)
{
#ifdef BLOODROSE_VM_MANAGER
    if (argc == 2 && !strcmp(argv[1], "--vm-android-preparer"))
        return android_init_preparer(false, false, false, false);
    if (argc == 2 && !strcmp(argv[1], "--vm-android-services-preparer"))
        return android_init_preparer(true, false, false, false);
    if (argc == 2 && !strcmp(argv[1], "--vm-android-apex-preparer"))
        return android_init_preparer(false, true, false, false);
    if (argc == 2 && !strcmp(argv[1], "--vm-android-normal-apex-preparer"))
        return android_init_preparer(true, true, true, false);
    if (argc == 2 && !strcmp(argv[1], "--vm-android-full-art-preparer"))
        return android_init_preparer(true, true, true, true);
#endif
    if (getpid() != 1 || getuid() || geteuid())
        return 125;
    bool phase2 = argc == 2 && !strcmp(argv[1], "--phase2-virt");
#ifdef BLOODROSE_VM_MANAGER
    manager_trial = argc == 2 && !strcmp(argv[1], "--phase2-manager-virt");
    ping_trial = argc == 2 && !strcmp(argv[1], "--phase2-manager-ping-virt");
    manager_trial |= ping_trial;
    phase2 |= manager_trial;
#endif
    if (phase2) {
        if (!read_exact_text(current_context, "u:r:init:s0"))
            stop("phase2-context", EINVAL, false);
        if (!status_page(true))
            stop("phase2-status", EINVAL, false);
#ifdef BLOODROSE_VM_MANAGER
        if (manager_trial)
            guest_start_manager();
#endif
        /* The virtual-board gate ran before exec. Postload DT sysfs access is policy-controlled. */
        (void)setxattr("/dev/kmsg", label_key, kmsg_label, sizeof(kmsg_label), 0);
        stop("phase2-init-enforcing", 0, true);
    }
    bool load = false, negative = false;
    serial = open("/dev/ttyAMA0", O_WRONLY | O_NOCTTY | O_CLOEXEC | O_NOFOLLOW);
    if (mount("proc", "/proc", "proc", MS_NOSUID | MS_NODEV | MS_NOEXEC, NULL) ||
        mount("sysfs", "/sys", "sysfs", MS_NOSUID | MS_NODEV | MS_NOEXEC, NULL))
        stop("mount-proc-sys", errno, false);
    if (argc != 1 || !expected_guest(&load, &negative))
        stop("guest-identity", EPERM, false);
    if (mount("selinuxfs", "/sys/fs/selinux", "selinuxfs", MS_NOSUID | MS_NODEV | MS_NOEXEC, NULL))
        stop("mount-selinuxfs", errno, false);
    if (!read_exact_text(current_context, "kernel"))
        stop("pre-policy-context", EINVAL, false);
    if (!read_exact_text("/sys/fs/selinux/enforce", "1") || !status_page(false))
        stop("pre-policy-status", EINVAL, false);
    int previous = open("/sys/fs/selinux/policy", O_RDONLY | O_CLOEXEC | O_NOFOLLOW);
    if (previous >= 0 || errno != EINVAL)
        stop("pre-existing-policy", previous >= 0 ? EBUSY : errno, false);
    log_stage("baseline-enforcing-empty-policy", 0);
    if (!load)
        stop("baseline-complete", 0, true);
#ifdef BLOODROSE_VM_MANAGER
    if (manager_trial)
        prepare_manager_mounts();
    if (android_full_system_trial) {
        mount_vm_donor_system();
        if (android_odsign_trial)
            mount_vm_donor_volume("/sys/class/block/nvme0n2/dev", "/dev/system-ext-donor",
                                  "/system_ext", 427909120);
        if (android_runtime_tools_trial)
            mount_private_erofs("/client-sm.erofs", "/dev/loop1", 1, "/guest-tools", 4);
    } else if (android_init_trial) {
        unsigned int system_limit = android_apex_trial ? 192 : 64;
        mount_private_erofs("/system-sm.erofs", "/dev/loop0", 0, "/system", system_limit);
    }
    if (android_services_trial || android_normal_apex_trial)
        prepare_binder_mount();
#endif
    handoff();
}
