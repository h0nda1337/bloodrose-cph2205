// SPDX-License-Identifier: MIT
/* Share the KMS inventory, pattern and atomic commit code with the LK probe. */
#define main lk_panel_probe_main
#include "../kernel-reference/simpledrm-panel-probe-01/simpledrm_panel_probe.c"
#undef main

#include <sys/mount.h>
#include <sys/reboot.h>
#include <sys/utsname.h>

static bool qemu_panel_guest(void)
{
    static const char board[] = "linux,dummy-virt";
    char compatible[sizeof(board) + 1], command[2048], *cursor = NULL;
    struct utsname kernel;
    if (getpid() != 1 || geteuid() != 0 || uname(&kernel) != 0 ||
        strcmp(kernel.machine, "aarch64") || strncmp(kernel.version, "#12 ", 4))
        return false;
    int fd = open("/sys/firmware/devicetree/base/compatible", O_RDONLY | O_CLOEXEC | O_NOFOLLOW);
    if (fd < 0)
        return false;
    ssize_t size = read(fd, compatible, sizeof(compatible));
    close(fd);
    if (size != (ssize_t)sizeof(board) || memcmp(compatible, board, sizeof(board)) ||
        !read_text("/proc/cmdline", command, sizeof(command)))
        return false;
    unsigned int matches = 0;
    for (char *word = strtok_r(command, " \t\n", &cursor); word; word = strtok_r(NULL, " \t\n", &cursor)) {
        if (!strcmp(word, "bloodrose.vm=simpledrm-panel"))
            matches++;
        if (!strncmp(word, "cph2205.lkfb=", sizeof("cph2205.lkfb=") - 1))
            return false;
    }
    return matches == 1;
}

static bool find_qemu_card(unsigned int *card)
{
    static const char node[] = "/sys/firmware/devicetree/base/chosen/framebuffer@78000000";
    unsigned int cards = 0, matches = 0;
    for (unsigned int index = 0; index < PRIMARY_LIMIT; index++) {
        char link[96], target[PATH_MAX], number[32], expected[32];
        snprintf(link, sizeof(link), "/sys/class/drm/card%u/dev", index);
        if (!read_text(link, number, sizeof(number)))
            continue;
        cards++;
        snprintf(expected, sizeof(expected), "%u:%u\n", DRM_MAJOR_NUMBER, index);
        if (strcmp(number, expected))
            continue;
        snprintf(link, sizeof(link), "/sys/class/drm/card%u/device/of_node", index);
        if (realpath(link, target) && !strcmp(target, node)) {
            *card = index;
            matches++;
        }
    }
    return check(cards == 1 && matches == 1, "unique-qemu-simple-framebuffer");
}

static bool preview_import(int sink, int source, const struct route *route, struct buffer *producer,
                           struct buffer *display, int *shared, uint32_t *imported, bool *attempted)
{
    if (!call(sink, DRM_IOCTL_SET_MASTER, NULL, "acquire-qemu-drm-master") ||
        !make_buffer(source, producer))
        return false;

    struct drm_prime_handle transfer = {.handle = producer->dumb.handle,
                                       .flags = DRM_CLOEXEC | DRM_RDWR, .fd = -1};
    if (!call(source, DRM_IOCTL_PRIME_HANDLE_TO_FD, &transfer, "prime-export") ||
        !check(transfer.fd >= 0, "prime-export-fd"))
        return false;
    *shared = transfer.fd;
    transfer.handle = 0;
    transfer.flags = 0;
    if (!call(sink, DRM_IOCTL_PRIME_FD_TO_HANDLE, &transfer, "prime-import-other-client") ||
        !check(transfer.handle != 0, "prime-imported-handle"))
        return false;
    *imported = transfer.handle;

    struct drm_mode_fb_cmd2 fb = {
        .width = WIDTH, .height = HEIGHT, .pixel_format = DRM_FORMAT_XRGB8888,
        .handles = {*imported}, .pitches = {producer->dumb.pitch},
        .flags = DRM_MODE_FB_MODIFIERS, .modifier = {DRM_FORMAT_MOD_LINEAR},
    };
    if (!call(sink, DRM_IOCTL_MODE_ADDFB2, &fb, "add-imported-linear-fb"))
        return false;
    display->fb = fb.fb_id;
    struct drm_mode_create_blob blob = {.data = address(&route->mode), .length = sizeof(route->mode)};
    if (!check(display->fb != 0, "imported-fb-id") ||
        !call(sink, DRM_IOCTL_MODE_CREATEPROPBLOB, &blob, "create-mode"))
        return false;
    display->mode = blob.blob_id;
    if (!check(display->mode != 0, "mode-blob-id") ||
        !atomic_update(sink, route, display, true, true) || !state_is(sink, route, 0, 0))
        return false;
    *attempted = true;
    if (!atomic_update(sink, route, display, true, false) ||
        !state_is(sink, route, display->fb, display->mode))
        return false;
    printf("{\"phase\":\"vm-display-ready\",\"independent_prime_client\":true,\"width\":%d,\"height\":%d}\n",
           WIDTH, HEIGHT);
    struct timespec remaining = {.tv_sec = DISPLAY_SECONDS};
    while (nanosleep(&remaining, &remaining) != 0) {
        if (errno != EINTR)
            return fail("vm-display-window", errno);
    }
    return true;
}

int main(void)
{
    setvbuf(stdout, NULL, _IOLBF, 0);
    if (getpid() != 1 || geteuid() != 0 ||
        mount("proc", "/proc", "proc", MS_NOSUID | MS_NODEV | MS_NOEXEC, NULL) != 0 ||
        mount("sysfs", "/sys", "sysfs", MS_NOSUID | MS_NODEV | MS_NOEXEC, NULL) != 0 ||
        !qemu_panel_guest()) {
        fail("vm-identity", EINVAL);
        return 1;
    }
    if (mount("tmpfs", "/dev", "tmpfs", MS_NOSUID | MS_NOEXEC, "size=4m,mode=0755") != 0) {
        fail("vm-dev", errno);
        reboot(RB_POWER_OFF);
        return 1;
    }

    unsigned int card = 0;
    int sink = -1, source = -1, shared = -1;
    uint32_t imported = 0;
    struct route route = {0};
    struct buffer producer = {.map = MAP_FAILED}, display = {.map = MAP_FAILED};
    bool attempted = false;
    bool passed = find_qemu_card(&card) && (sink = open_private_node(card)) >= 0 &&
                  inventory(sink, &route) && (source = open_private_node(card)) >= 0 &&
                  preview_import(sink, source, &route, &producer, &display, &shared, &imported, &attempted);
    bool released = true;
    if (sink >= 0) {
        released = cleanup(sink, &route, &display, attempted);
        if (imported) {
            struct drm_gem_close close_import = {.handle = imported};
            released = call(sink, DRM_IOCTL_GEM_CLOSE, &close_import, "close-imported-gem") && released;
        }
        released = (close(sink) == 0) && released;
    }
    if (shared >= 0)
        released = (close(shared) == 0) && released;
    if (source >= 0) {
        released = cleanup(source, &route, &producer, false) && released;
        released = (close(source) == 0) && released;
    }
    printf("{\"phase\":\"vm-final\",\"passed\":%s,\"cleanup_passed\":%s}\n",
           passed ? "true" : "false", released ? "true" : "false");
    reboot(RB_POWER_OFF);
    return passed && released ? 0 : 1;
}
