/* SPDX-License-Identifier: BSD-2-Clause */
/* Private CPH2205 recovery. Check the verified DDK, then use its Vulkan HAL. */
#include <sys/mman.h>
#include <sys/wait.h>
#include <sys/klog.h>

#define TRACE_PATH "/sys/module/pvrsrvkm/parameters/bloodrose"
#define NODE "/dev/dri/renderD128"
#define RENDER "/sys/class/drm/renderD128"
#define SYNC "/sys/class/misc/pvr_sync/dev"

static int send_bytes(int fd, const char *p, size_t size);

#include <drm/drm.h>
_Static_assert(sizeof(struct drm_version) == 64, "DRM version for LP64");
struct br_result {
    int err, opened, version, major, minor, patch, valid, child_signal;
};

static int file_pin(const char *name, off_t length, const char *digest)
{
    int fd = open(name, O_RDONLY | O_NOFOLLOW | O_CLOEXEC);
    if (fd < 0)
        return -1;
    int ok = verify_file(fd, length, digest);
    close(fd);
    return ok;
}

static int check_node(const char *path, unsigned maj, unsigned min)
{
    struct stat st;
    return !lstat(path, &st) && S_ISCHR(st.st_mode) && st.st_rdev == makedev(maj, min);
}

static int read_devid(const char *path, unsigned maj, int want, unsigned *number)
{
    char raw[48], back[48];
    unsigned a, b;
    if (bootstrap_read_small(path, raw, sizeof(raw), 0) ||
        sscanf(raw, "%u:%u", &a, &b) != 2 || a != maj || b > 255 ||
        (want >= 0 && b != (unsigned)want))
        return -1;
    int n = snprintf(back, sizeof(back), "%u:%u\n", a, b);
    if (n < 1 || (size_t)n >= sizeof(back) || strcmp(back, raw))
        return -1;
    *number = b;
    return 0;
}

static int link_tail(const char *path, const char *ending)
{
    char target[256];
    ssize_t length = readlink(path, target, sizeof(target));
    size_t suffix = strlen(ending);
    return length > 0 && (size_t)length < sizeof(target) && (size_t)length >= suffix &&
           !memcmp(target + length - suffix, ending, suffix);
}

static int devices(void)
{
    unsigned minor_id = 0;
    struct stat st;
    if (!link_tail(RENDER "/device/driver", "/bus/platform/drivers/pvrsrvkm") ||
        !link_tail(RENDER "/device/of_node", "/soc/mfg_lorne@13000000") ||
        read_devid(RENDER "/dev", 226, 128, &minor_id))
        return 0;
    if ((mkdir("/dev/dri", 0755) && errno != EEXIST) ||
        lstat("/dev/dri", &st) || !S_ISDIR(st.st_mode) ||
        device_node(RENDER "/dev", NODE) || !check_node(NODE, 226, 128))
        return 0;
    if (read_devid(SYNC, 10, -1, &minor_id) || device_node(SYNC, "/dev/pvr_sync") ||
        !check_node("/dev/pvr_sync", 10, minor_id))
        return 1;
    return 2;
}

static void drm_test(struct br_result *r)
{
    char name[24] = {0};
    struct drm_version v = {.name_len = sizeof(name)-1, .name = name};
    int fd = open(NODE, O_RDWR | O_NOFOLLOW | O_CLOEXEC);
    if (fd < 0) {
        r->err = errno;
        return;
    }
    r->opened = 1;
    if (ioctl(fd, DRM_IOCTL_VERSION, &v))
        r->err = errno;
    else {
        r->version = 1;
        r->major = v.version_major; r->minor = v.version_minor; r->patch = v.version_patchlevel;
        r->valid = v.name_len == 3 && !strcmp(name, "pvr") &&
                   r->major == 1 && r->minor == 13 && r->patch == 5776728;
    }
    if (close(fd) && !r->err)
        r->err = errno;
}

static int run_stage(int module_fd, int transport, struct br_result *out)
{
    int status = 0;
    struct br_result *shared = mmap(NULL, sizeof(*shared), PROT_READ | PROT_WRITE,
                                   MAP_ANONYMOUS | MAP_SHARED, -1, 0);
    memset(out, 0, sizeof(*out));
    if (shared == MAP_FAILED)
        return -1;
    pid_t child = fork();
    if (!child) {
        close(transport);
        if (module_fd >= 0) {
            if (syscall(SYS_finit_module, module_fd, "", 0))
                shared->err = errno;
        } else {
            drm_test(shared);
        }
        _exit(0);
    }
    if (child < 0) {
        munmap(shared, sizeof(*shared));
        return -1;
    }
    int64_t end = monotonic_ms() + 23000;
    for (;;) {
        pid_t got = waitpid(child, &status, WNOHANG);
        if (got == child) {
            *out = *shared;
            if (!WIFEXITED(status) || WEXITSTATUS(status)) {
                out->err = ECHILD;
                if (WIFSIGNALED(status))
                    out->child_signal = WTERMSIG(status);
            }
            break;
        }
        if (got < 0 && errno != EINTR) {
            out->err = errno;
            break;
        }
        if (monotonic_ms() >= end || !phase_guard()) {
            kill(child, SIGKILL);
            out->err = ETIMEDOUT;
            break;
        }
        lab_pause(25);
    }
    munmap(shared, sizeof(*shared));
    return 0;
}

static int snapshot(char *buf, size_t size)
{
    if (bootstrap_read_small(TRACE_PATH, buf, size, 0))
        return -1;
    size_t length = strlen(buf);
    if (!length || buf[length - 1] != '\n' ||
        strspn(buf, "abcdefghijklmnopqrstuvwxyz0123456789_-=\n") != length)
        return -1;
    return 0;
}

static int ready(const char *buf)
{
    static const char *const fields[] = {
        "format=3\n", "\npre=1\n", "\ndma=1\n", "\nirq=1\n", "\nfw=1\n",
        "\nsh=1\n", "\nboard=1\n", "\ncheck=1\n", "\ncreated=1\n", "\nsync=1\n",
        "\nloaded=1\n", "\nregistered=1\n", "\nfirst_error=0\n", "\npower_err=0\n",
        "\npower_fault=0\n", "\npower_uncertain=0\n", "\nbvnc=0018003200d001f8\n",
    };
    for (size_t i = 0; i < sizeof(fields)/sizeof(fields[0]); ++i)
        if (!strstr(buf, fields[i]))
            return 0;
    return 1;
}

/* Only return exact predefined diagnostics. Never forward the kernel log. */
static int measure_flags(unsigned *out)
{
    static char raw[262145];
    int n = klogctl(3, raw, sizeof(raw)-1);
    if (n < 0)
        return -1;
    raw[n] = '\0';
    static const char *const tokens[] = {
        "pvrsrvkm: Unknown symbol", "pvrsrvkm: disagrees about version",
        "pvrsrvkm: module verification failed", "PVRSRV_ERROR_OUT_OF_MEMORY",
        "PVRSRV_ERROR_TIMEOUT", "PVRSRV_ERROR_FW", "PVRSRV_ERROR_INIT_FAILURE",
        "PVRSRV_ERROR_INVALID_PARAMS", "PVRSRV_ERROR_FAILED_TO_ALLOC",
        "PVRSRV_ERROR_BVNC_MISMATCH", "PVRSRV_ERROR_BUILD_MISMATCH",
        "PVRSRV_ERROR_DDK_VERSION_MISMATCH", "PVRSRV_ERROR_DDK_BUILD_MISMATCH",
        "PVRSRV_ERROR_INVALID_DEVICE", "PVRSRV_ERROR_DEVICE_POWER_CHANGE_FAILURE",
        "rgx.fw failed", "rgx.sh failed", "RGXPostPowerState: Polling",
        "disabled regulator", "CFI failure", "Unable to handle kernel", "Kernel panic",
        "Soft lockup", "Internal error: Oops", "BUG:", "WARNING: CPU:",
        "Failed to initialise device", "failed to create device node",
        "Unhandled fault", "Out of memory:", "PVRSRV_ERROR_BAD_MAPPING",
    };
    unsigned mask = 0;
    for (unsigned i=0; i<sizeof(tokens)/sizeof(tokens[0]); ++i)
        if (strstr(raw, tokens[i]))
            mask |= 1u << i;
    *out=mask;
    return 0;
}
static int log_flags(void)
{
    unsigned mask=0;
    if (measure_flags(&mask)) return report("klog_errno=%d\n",errno);
    return report("log_flags=%u\n",mask);
}

#include "vk_stage.h"

static int read_survey(int transport)
{
    char data[1536];
    struct br_result load = {0}, test = {0};
    int m = open("/fixtures/pvrsrvkm.ko", O_RDONLY | O_NOFOLLOW | O_CLOEXEC);
    if (verify_file(m, MODULE_BYTES, MODULE_SHA) ||
        file_pin("/lib/firmware/rgx.fw", FW_BYTES, FW_SHA) ||
        file_pin("/lib/firmware/rgx.sh", SH_BYTES, SH_SHA) || !phase_guard()) {
        if (m >= 0)
            close(m);
        return -1;
    }
    const char first[] = "BRGPU4:module\n", second[] = "BRGPU4:open\n";
    int rc = send_bytes(transport, first, sizeof(first)-1) ||
             run_stage(m, transport, &load);
    close(m);
    if (rc || report("module_errno=%d\nmodule_signal=%d\n", load.err, load.child_signal))
        return -1;
    if (load.err)
        return log_flags();
    if (snapshot(data, sizeof(data)))
        return report("snapshot_error=1\n") || log_flags();
    int nodes = devices();
    int start = nodes == 2 && ready(data) && phase_guard();
    if (report("nodes=%d\nattempt=%d\n", nodes, start))
        return -1;
    if (start) {
        if (send_bytes(transport, second, sizeof(second)-1) ||
            run_stage(-1, transport, &test))
            return -1;
        /* Allow active power management to finish its first normal idle. */
        lab_pause(600);
        if (snapshot(data, sizeof(data)))
            return report("snapshot_error=2\n") || log_flags();
    }
    struct vk_result vk={0};
    unsigned mask=0;
    int draw=start && test.valid && !test.err && !test.child_signal &&
             after_open(data) && !measure_flags(&mask) && !mask && phase_guard();
    if (draw) {
        const char third[]="BRGPU4:vk\n";
        if (send_bytes(transport,third,sizeof(third)-1)) return -1;
        vk.setup=vk_run(&vk,0);
        lab_pause(800);
        if (snapshot(data,sizeof(data)))
            return report("snapshot_error=3\n") || log_flags();
    }
    struct vk_result zink={0};
    unsigned calls=0,jobs=0,ctx=0;
    int try_zink=draw && after_open(data) && !measure_flags(&mask) && !mask &&
                 zink_gate(&vk,&calls,&jobs,&ctx);
    if (try_zink) {
        const char fourth[]="BRGPU4:zink\n";
        if (send_bytes(transport,fourth,sizeof(fourth)-1)) return -1;
        zink.setup=vk_run(&zink,1);
        lab_pause(1000);
        if (snapshot(data,sizeof(data)))
            return report("snapshot_error=4\n") || log_flags();
    }
    if (vk_report(draw,&vk) || zink_report(try_zink,&zink,calls,jobs,ctx)) return -1;
    if (report("open_errno=%d\nopen_signal=%d\nopened=%d\nversion=%d\n"
               "drm_major=%d\ndrm_minor=%d\ndrm_patch=%d\ndrm_valid=%d\n%s",
               test.err, test.child_signal, test.opened, test.version, test.major,
               test.minor, test.patch, test.valid, data))
        return -1;
    return log_flags();
}
