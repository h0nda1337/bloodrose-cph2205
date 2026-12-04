/* Included only in the diskless virt guest build. */
#include <grp.h>
#include <linux/fs.h>
#include <linux/loop.h>
#include <signal.h>
#include <sys/ioctl.h>
#include <sys/sysmacros.h>
#include <sys/wait.h>
#include <time.h>

static void check_call(int rc, const char *stage)
{
    if (rc < 0)
        stop(stage, errno, false);
}

static bool path_label(const char *path, const char *label)
{
    char value[96] = {0};
    ssize_t size = getxattr(path, label_key, value, sizeof(value) - 1);
    if (size < 0)
        return false;
    if (size > 0 && !strcmp(value, label))
        return true;
    errno = EINVAL;
    return false;
}

static void mount_private_erofs(const char *image, const char *device, unsigned partition, const char *target,
                                unsigned int maximum_mib)
{
    int store = open(image, O_RDONLY | O_CLOEXEC | O_NOFOLLOW);
    int block = open(device, O_RDWR | O_CLOEXEC | O_NOFOLLOW);
    struct stat disk, memory;
    if (store < 0 || block < 0 || fstat(store, &disk) || fstat(block, &memory) ||
        !S_ISREG(disk.st_mode) || disk.st_uid != 0 || (disk.st_mode & 0777) != 0400 || disk.st_size <= 0 ||
        disk.st_size > (off_t)maximum_mib * 1024 * 1024 || (disk.st_size & 4095) || !S_ISBLK(memory.st_mode) ||
        major(memory.st_rdev) != 7 || minor(memory.st_rdev) != partition)
        stop("private-loop-input", EINVAL, false);
    struct loop_config request = {.fd = (uint32_t)store, .block_size = 4096};
    request.info.lo_flags = LO_FLAGS_READ_ONLY | LO_FLAGS_AUTOCLEAR;
    check_call(ioctl(block, LOOP_CONFIGURE, &request), "private-loop-configure");
    check_call(mount(device, target, "erofs", MS_RDONLY | MS_NODEV, NULL), "mount-private-erofs");
    check_call(close(block), "close-loop-fd");
    check_call(close(store), "close-erofs-source-fd");
}

static void mount_vm_donor_volume(const char *block_dev, const char *device, const char *target, uint64_t expected)
{
    static const struct timespec interval = {.tv_nsec = 25000000};
    char dev_numbers[32], serial_id[32], tail;
    ssize_t length = -1;
    for (unsigned count = 0; count < 240; count++) {
        length = read_text(block_dev, dev_numbers, sizeof(dev_numbers));
        if (length > 0)
            break;
        nanosleep(&interval, NULL);
    }

    unsigned major_id, minor_id;
    if (length <= 0 || sscanf(dev_numbers, "%u:%u %c", &major_id, &minor_id, &tail) != 2)
        stop("vm-donor-block-numbers", EINVAL, false);
    length = read_text("/sys/class/nvme/nvme0/serial", serial_id, sizeof(serial_id));
    if (length <= 0)
        stop("vm-donor-block-serial", errno, false);
    while (length > 0 && strchr(" \r\n", serial_id[length - 1]))
        serial_id[--length] = '\0';
    if (strcmp(serial_id, "BloodRoseSystem"))
        stop("vm-donor-block-identity", EINVAL, false);

    check_call(mknod(device, S_IFBLK | 0400, makedev(major_id, minor_id)), "vm-donor-block-node");
    int fd = open(device, O_RDONLY | O_CLOEXEC | O_NOFOLLOW);
    check_call(fd, "vm-donor-block-open");
    int read_only = 0;
    uint64_t bytes = 0;
    check_call(ioctl(fd, BLKGETSIZE64, &bytes), "vm-donor-block-size");
    if (bytes != expected)
        stop("vm-donor-block-geometry", EINVAL, false);
    int protect = 1;
    check_call(ioctl(fd, BLKROSET, &protect), "vm-donor-block-set-read-only");
    check_call(ioctl(fd, BLKROGET, &read_only), "vm-donor-block-read-only");
    if (read_only != 1)
        stop("vm-donor-block-read-only", EINVAL, false);
    check_call(close(fd), "vm-donor-block-close");

    check_call(mount(device, target, "erofs", MS_RDONLY | MS_NODEV, NULL), "vm-donor-erofs-mount");
    struct statvfs flags;
    if (statvfs(target, &flags) || !(flags.f_flag & ST_RDONLY))
        stop("vm-donor-volume-read-only", EINVAL, false);
    log_stage(!strcmp(target, "/system_ext") ? "vm-donor-system-ext-nvme-read-only" :
                                              "vm-donor-volume-nvme-read-only", 0);
}

static void mount_vm_donor_system(void)
{
    mount_vm_donor_volume("/sys/class/block/nvme0n1/dev", "/dev/system-donor", "/system-disk", 940756992);
    struct stat system;
    if (lstat("/system-disk/system", &system) || !S_ISDIR(system.st_mode))
        stop("vm-donor-system-directory", EINVAL, false);
    check_call(mount("/system-disk/system", "/system", NULL, MS_BIND, NULL), "vm-donor-system-bind");
    check_call(umount2("/system-disk", MNT_DETACH), "vm-donor-system-detach-parent");
    struct statvfs flags;
    if (statvfs("/system", &flags) || !(flags.f_flag & ST_RDONLY))
        stop("vm-donor-system-read-only", EINVAL, false);
    log_stage("vm-donor-system-nvme-read-only", 0);
}

static void prepare_binder_mount(void)
{
    check_call(mount("binder", "/binderlab", "binder", MS_NOSUID | MS_NOEXEC, "max=3"), "mount-private-binderfs");
    struct stat binder;
    if (lstat("/binderlab/binder", &binder) || !S_ISCHR(binder.st_mode))
        stop("binderfs-native-device", EINVAL, false);
    check_call(chown("/binderlab/binder", 1000, 1000), "binder-dac-owner");
    check_call(chmod("/binderlab/binder", 0660), "binder-dac-mode");
}

static void prepare_manager_mounts(void)
{
    mount_private_erofs("/system-sm.erofs", "/dev/loop0", 0, "/system", 64);
    if (ping_trial)
        mount_private_erofs("/client-sm.erofs", "/dev/loop1", 1, "/guest-tools", 4);
    prepare_binder_mount();
    log_stage("guest-manager-resources-mounted", 0);
}

static int write_label_attribute(const char *attribute, const char *label)
{
    int fd = open(attribute, O_WRONLY | O_CLOEXEC | O_NOFOLLOW);
    if (fd < 0)
        return -1;
    size_t bytes = label ? strlen(label) + 1 : 0;
    ssize_t got = write(fd, label ? label : "", bytes);
    int error = got < 0 ? errno : ((size_t)got == bytes ? 0 : EIO);
    if (close(fd) && !error)
        error = errno;
    errno = error;
    return error ? -1 : 0;
}

static void create_char(const char *path, const char *label, mode_t mode, unsigned major_id, unsigned minor_id)
{
    const char *attribute = "/proc/self/attr/fscreate";
    check_call(write_label_attribute(attribute, "u:object_r:tmpfs:s0"), "set-fscreate-character-device");
    int created = mknod(path, S_IFCHR | mode, makedev(major_id, minor_id));
    int error = errno;
    check_call(write_label_attribute(attribute, NULL), "clear-fscreate-character-device");
    if (created || !path_label(path, "u:object_r:tmpfs:s0"))
        stop("create-labeled-character-device", created ? error : EINVAL, false);
    check_call(setxattr(path, label_key, label, strlen(label) + 1, 0), "relabel-character-device");
    if (!path_label(path, label))
        stop("character-device-label-readback", EINVAL, false);
}

static void create_labeled_directory(const char *path, const char *label, mode_t mode)
{
    const char *attribute = "/proc/self/attr/fscreate";
    check_call(write_label_attribute(attribute, label), "set-fscreate-android-directory");
    int result = mkdir(path, mode);
    int error = errno;
    check_call(write_label_attribute(attribute, NULL), "clear-fscreate-android-directory");
    if (result || !path_label(path, label))
        stop("create-labeled-android-directory", result ? error : errno, false);
}

static void prepare_basic_devices(bool full_props)
{
    const char *options = full_props ? "mode=0755,size=128m,rootcontext=u:object_r:device:s0" :
                                      "mode=0755,size=2m,rootcontext=u:object_r:device:s0";
    check_call(mount("tmpfs", "/dev", "tmpfs", MS_NOSUID | MS_NOEXEC, options), "mount-private-dev");
    create_char("/dev/kmsg", "u:object_r:kmsg_device:s0", 0600, 1, 11);
    create_char("/dev/null", "u:object_r:null_device:s0", 0666, 1, 3);
    if (full_props)
        create_char("/dev/console", "u:object_r:console_device:s0", 0600, 5, 1);
}

static void link_binder_device(void)
{
    check_call(symlink("/binderlab/binder", "/dev/binder"), "link-private-binder");
    struct stat binder;
    if (stat("/dev/binder", &binder) || !S_ISCHR(binder.st_mode) ||
        binder.st_uid != 1000 || binder.st_gid != 1000 || (binder.st_mode & 0777) != 0660 ||
        !path_label("/dev/binder", "u:object_r:binder_device:s0"))
        stop("private-binder-label-dac", EINVAL, false);
    log_stage("guest-manager-binder-device-verified", 0);
}

static void prepare_manager_devices(void)
{
    prepare_basic_devices(false);
    link_binder_device();
}

static void prepare_manager_linker(void)
{
    static const char configuration[] =
        "dir.manager = /system/bin/\n\n[manager]\n"
        "namespace.default.isolated = true\n"
        "namespace.default.search.paths = /system/lib64/bootstrap:/system/lib64\n"
        "namespace.default.permitted.paths = /system\n";
    check_call(mount("tmpfs", "/linkerconfig", "tmpfs", MS_NOSUID | MS_NODEV | MS_NOEXEC,
                     "mode=0755,size=512k,rootcontext=u:object_r:linkerconfig_file:s0"), "mount-private-linkerconfig");
    const char *config_path = "/linkerconfig/ld.config.txt";
    const char *label = "u:object_r:linkerconfig_file:s0";
    const char *attribute = "/proc/self/attr/fscreate";
    check_call(write_label_attribute(attribute, label), "set-fscreate-linkerconfig");
    int config = open(config_path, O_WRONLY | O_CREAT | O_EXCL | O_CLOEXEC | O_NOFOLLOW, 0644);
    int error = errno;
    check_call(write_label_attribute(attribute, NULL), "clear-fscreate-linkerconfig");
    if (config < 0 || write(config, configuration, sizeof(configuration) - 1) != sizeof(configuration) - 1 ||
        close(config) || !path_label(config_path, label))
        stop("write-guest-linkerconfig", config < 0 ? error : EIO, false);
}

static void redirect_child_streams(void)
{
    int stream = open("/dev/null", O_RDWR | O_CLOEXEC | O_NOFOLLOW);
    if (stream < 0)
        _exit(41);
    for (int descriptor = 0; descriptor < 3; descriptor++) {
        if (stream == descriptor ? fcntl(stream, F_SETFD, 0) < 0 : dup2(stream, descriptor) < 0)
            _exit(42);
    }
    if (stream >= 3 && close(stream))
        _exit(43);
}

static _Noreturn void start_manager_child(void)
{
    redirect_child_streams();
    if (setgroups(0, NULL) || setgid(1000) || setuid(1000))
        _exit(44);
    char *const command[] = {"/system/bin/servicemanager", "/dev/binder", NULL};
    char *const environment[] = {"ANDROID_ROOT=/system", "ANDROID_DATA=/data", NULL};
    execve(command[0], command, environment);
    _exit(45);
}

static int domain_observation(pid_t manager)
{
    char path[96], context[96];
    snprintf(path, sizeof(path), "/proc/%ld/attr/current", (long)manager);
    if (read_text(path, context, sizeof(context)) < 0)
        return errno == EACCES ? -1 : 0;
    return !strcmp(context, "u:r:servicemanager:s0");
}

static bool exited(pid_t child, int *status)
{
    pid_t waited = waitpid(child, status, WNOHANG);
    if (waited < 0 && errno != EINTR)
        stop("wait-for-manager", errno, false);
    return waited == child;
}

static void wait_for_ping(pid_t manager)
{
    const char *program = "/guest-tools/binder-ping";
    if (!path_label(program, "u:object_r:shell_exec:s0"))
        stop("guest-client-file-label", EINVAL, false);
    pid_t client = fork();
    if (client < 0)
        stop("fork-binder-client", errno, false);
    if (!client) {
        redirect_child_streams();
        if (write_label_attribute("/proc/self/attr/exec", "u:r:shell:s0") || setgroups(0, NULL) ||
            setgid(1000) || setuid(2000))
            _exit(46);
        char *const command[] = {(char *)program, NULL};
        char *const environment[] = {NULL};
        execve(program, command, environment);
        _exit(47);
    }
    struct timespec delay = {.tv_nsec = 25000000};
    for (unsigned attempt = 0; attempt < 160; attempt++) {
        int status;
        if (exited(manager, &status))
            stop("manager-died-during-ping", status, false);
        if (exited(client, &status)) {
            if (!WIFEXITED(status) || WEXITSTATUS(status))
                stop("binder-client-rejected", WIFEXITED(status) ? WEXITSTATUS(status) : 128 + WTERMSIG(status), false);
            log_stage("guest-real-manager-ping-verified", 0);
            return;
        }
        nanosleep(&delay, NULL);
    }
    (void)kill(client, SIGKILL);
    stop("binder-client-timeout", ETIMEDOUT, false);
}

static _Noreturn void guest_start_manager(void)
{
    prepare_manager_devices();
    prepare_manager_linker();
    if (!path_label("/system/bin/servicemanager", "u:object_r:servicemanager_exec:s0"))
        stop("guest-manager-executable-label", errno, false);
    /* The pinned EROFS manifest verifies the service_contexts type. Its consumer is servicemanager. */
    if (!path_label("/system/etc/selinux/plat_service_contexts", "u:object_r:service_contexts_file:s0")) {
        int error = errno;
        if (error != EACCES)
            stop("guest-service-contexts-file-label", error, false);
        log_stage("guest-init-service-contexts-access-denied", error);
    }
    pid_t manager = fork();
    if (manager < 0)
        stop("fork-manager", errno, false);
    if (!manager)
        start_manager_child();
    struct timespec delay = {.tv_nsec = 25000000};
    const unsigned max_polls = 200, stable_polls = 20;
    unsigned seen = 0;
    int target_sid_observation = 0;
    for (unsigned attempts = 0; attempts < max_polls; attempts++) {
        int status;
        if (exited(manager, &status))
            stop("manager-exited-before-stable", WIFEXITED(status) ? WEXITSTATUS(status) : 128 + WTERMSIG(status), false);
        int context = domain_observation(manager);
        if (context) {
            target_sid_observation = context;
            if (++seen >= stable_polls)
                break;
        } else {
            seen = 0;
        }
        nanosleep(&delay, NULL);
    }
    if (seen < stable_polls)
        stop("manager-context-or-lifetime-timeout", ETIMEDOUT, false);
    log_stage(target_sid_observation > 0 ? "real-manager-domain-lifetime-verified" :
              "real-manager-lifetime-and-domain-audit-required", 0);
    if (ping_trial)
        wait_for_ping(manager);
    check_call(kill(manager, SIGTERM), "terminate-manager");
    for (unsigned attempts = 0; attempts < 80; attempts++) {
        int status;
        if (exited(manager, &status)) {
            if (!WIFSIGNALED(status) || WTERMSIG(status) != SIGTERM)
                stop("manager-unexpected-exit", status, false);
            check_call(umount2("/binderlab", 0), "unmount-private-binder");
            check_call(umount2("/system", 0), "unmount-guest-system");
            if (ping_trial)
                check_call(umount2("/guest-tools", 0), "unmount-guest-client");
            stop("manager-domain-exit-cleanup", 0, true);
        }
        nanosleep(&delay, NULL);
    }
    stop("manager-cleanup-timeout", ETIMEDOUT, false);
}

static void prepare_android_terminal(void)
{
    create_labeled_directory("/dev/pts", "u:object_r:device:s0", 0755);
    check_call(mount("devpts", "/dev/pts", "devpts", MS_NOSUID | MS_NOEXEC,
                     "gid=5,mode=0620,ptmxmode=0666"), "mount-private-devpts");
    create_char("/dev/ptmx", "u:object_r:ptmx_device:s0", 0666, 5, 2);
}

static void prepare_android_ram_storage(void)
{
    check_call(mount("tmpfs", "/data", "tmpfs", MS_NOSUID | MS_NODEV,
                     "mode=0771,uid=1000,gid=1000,size=192m,rootcontext=u:object_r:system_data_root_file:s0"),
               "mount-android-ram-data");
    check_call(mount("tmpfs", "/metadata", "tmpfs", MS_NOSUID | MS_NODEV | MS_NOEXEC,
                     "mode=0770,uid=0,gid=1000,size=16m,rootcontext=u:object_r:metadata_file:s0"),
               "mount-android-ram-metadata");
}

static int android_init_preparer(bool services, bool pty, bool ram_storage, bool full_props)
{
    if (getpid() <= 1 || getppid() != 1 || getuid() || geteuid() ||
        !read_exact_text(current_context, "u:r:init:s0") || !status_page(true))
        return 101;
    prepare_basic_devices(full_props);
    create_labeled_directory("/dev/socket", "u:object_r:socket_device:s0", 0755);
    // Init labels the property files before restoring the directory's final label.
    create_labeled_directory("/dev/__properties__", "u:object_r:tmpfs:s0", 0711);
    if (services)
        link_binder_device();
    if (pty)
        prepare_android_terminal();
    if (ram_storage)
        prepare_android_ram_storage();
    prepare_manager_linker();
    log_stage("real-init-guest-filesystems-prepared", 0);
    return 0;
}

static _Noreturn void handoff_android_init(int image)
{
    const char *const program = "/system/bin/init";
    pid_t helper = fork();
    if (helper < 0)
        stop("fork-android-init-preparer", errno, false);
    if (!helper) {
        char *phase = "--vm-android-preparer";
        if (android_services_trial)
            phase = "--vm-android-services-preparer";
        else if (android_full_system_trial)
            phase = "--vm-android-full-art-preparer";
        else if (android_normal_apex_trial)
            phase = "--vm-android-normal-apex-preparer";
        else if (android_apex_trial)
            phase = "--vm-android-apex-preparer";
        char *const arguments[] = {"/init", phase, NULL};
        char *const environment[] = {NULL};
        syscall(SYS_execveat, image, "", arguments, environment, AT_EMPTY_PATH);
        _exit(102);
    }
    const struct timespec interval = {.tv_nsec = 25000000};
    for (unsigned count = 0; count < 160; count++) {
        int code;
        if (exited(helper, &code)) {
            if (!WIFEXITED(code) || WEXITSTATUS(code))
                stop("android-init-preparer-exit", code, false);
            if (!path_label(program, "u:object_r:init_exec:s0"))
                stop("android-init-executable-label", errno, false);
            char *const command[] = {(char *)program, "second_stage", NULL};
            char *const environment[] = {"ANDROID_ROOT=/system", "ANDROID_DATA=/data", NULL};
            execve(program, command, environment);
            stop("execve-real-android-init", errno, false);
        }
        nanosleep(&interval, NULL);
    }
    stop("android-init-preparer-timeout", ETIMEDOUT, false);
}
