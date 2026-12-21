/* SPDX-License-Identifier: BSD-2-Clause */
/* Included only in the #16 outer init, after the LK card selector. */

static int br16_attribute(void)
{
    dev_t card;
    char platform[PATH_MAX];
    struct statfs fs;
    struct stat node;
    if (physical_lk_card(&card) || !realpath("/sys/class/drm/card0/device", platform) || !lk_platform_device(platform))
        return volume_failure(ENODEV);
    int dir = open(platform, O_DIRECTORY | O_RDONLY | O_CLOEXEC | O_NOFOLLOW);
    if (dir < 0)
        return -1;
    int fd = openat(dir, "bloodrose_display_handoff", O_RDWR | O_CLOEXEC | O_NOFOLLOW);
    int error = errno;
    close(dir);
    if (fd < 0)
        return volume_failure(error);
    if (fstatfs(fd, &fs) || fs.f_type != SYSFS_MAGIC || fstat(fd, &node) ||
        !S_ISREG(node.st_mode) || (node.st_mode & 07777) != 0600 || node.st_uid || node.st_gid) {
        close(fd);
        return volume_failure(EPERM);
    }
    return fd;
}

/* #26: best-effort registration snapshot before Android coldboot. */
static int br26_child(int parent, const char *prefix)
{
    DIR *entries = fdopendir(parent);
    int child = -1;
    if (!entries) {
        close(parent);
        return -1;
    }
    size_t n = strlen(prefix);
    for (unsigned i = 0; i < 48; ++i) {
        struct dirent *entry = readdir(entries);
        if (!entry)
            break;
        const char *name = entry->d_name;
        if (!strncmp(name, prefix, n) && name[n] &&
            strspn(name + n, "0123456789") == strlen(name + n)) {
            child = openat(parent, name, O_DIRECTORY | O_RDONLY | O_NONBLOCK | O_CLOEXEC | O_NOFOLLOW);
            break;
        }
    }
    closedir(entries);
    return child;
}

static const char *br26_ft3518(void)
{
    static const char bus[] = "/sys/bus/i2c/devices/i2c-0";
    static const char client[] = "/sys/bus/i2c/devices/0-0038";
    static const char target[] = "/sys/bus/i2c/drivers/bloodrose-ft3518-touch";
    struct stat info, driver;
    char name[32];
    if (stat(bus, &info))
        return errno == ENOENT ? "no-adapter" : "unknown";
    if (stat(client, &info))
        return errno == ENOENT ? "no-client" : "unknown";
    if (stat("/sys/bus/i2c/devices/0-0038/driver", &driver))
        return errno == ENOENT ? "unbound" : "unknown";
    if (stat(target, &info) || !S_ISDIR(info.st_mode) || info.st_dev != driver.st_dev ||
        info.st_ino != driver.st_ino)
        return "unknown";
    int root = open("/sys/bus/i2c/devices/0-0038/input",
                    O_DIRECTORY | O_RDONLY | O_NONBLOCK | O_CLOEXEC | O_NOFOLLOW);
    if (root < 0)
        return "unknown";
    int input = br26_child(root, "input");
    if (input < 0)
        return "unknown";
    int fd = openat(input, "name", O_RDONLY | O_NONBLOCK | O_CLOEXEC | O_NOFOLLOW);
    ssize_t n = fd < 0 ? -1 : read(fd, name, sizeof(name));
    if (fd >= 0)
        close(fd);
    if (n != sizeof("touchpanel\n") - 1 || memcmp(name, "touchpanel\n", sizeof("touchpanel\n") - 1)) {
        close(input);
        return "unknown";
    }
    int event = br26_child(input, "event");
    if (event < 0)
        return "unknown";
    int valid = !fstatat(event, "dev", &info, AT_SYMLINK_NOFOLLOW) && S_ISREG(info.st_mode);
    close(event);
    return valid ? "registered" : "unknown";
}

static int br16_result(int fd, char *line, size_t capacity, const char **stage)
{
    static const char command[] = "takeover\n";
    char state[2048];
    *stage = "command";
    ssize_t size = write(fd, command, sizeof(command) - 1);
    if (size < 0)
        return -1;
    if (size != sizeof(command) - 1)
        return volume_failure(EIO);
    *stage = "readback";
    /* A new offset-zero show() is required even on the same sysfs fd. */
    if (lseek(fd, 0, SEEK_SET) != 0)
        return -1;
    size = read(fd, state, sizeof(state));
    if (size < 0)
        return -1;
    if (size < 10 || size > 2047 || state[size - 1] != '\n' || strncmp(state, "outcome=", 8))
        return volume_failure(EPROTO);
    for (ssize_t i = 0; i < size - 1; ++i)
        if ((unsigned char)state[i] < 32 || (unsigned char)state[i] > 126)
            return volume_failure(EPROTO);
    state[size - 1] = 0;
    int count = snprintf(line, capacity, "BRDISPLAY/2 STATE %s ft3518=%s\n", state, br26_ft3518());
    return count > 0 && (size_t)count < capacity ? 0 : volume_failure(EOVERFLOW);
}

/* The tty is nonblocking. All retries share one absolute deadline. */
static int br16_line(int tty, const char *line, int send_line, unsigned timeout_ms)
{
    int64_t now = monotonic_ms();
    if (now < 0)
        return -1;
    const int64_t end = now + timeout_ms;
    size_t pos = 0, length = strlen(line);
    while (pos < length && (now = monotonic_ms()) >= 0 && now < end) {
        short event = send_line ? POLLOUT : POLLIN;
        struct pollfd item = {tty, event, 0};
        int ready = poll(&item, 1, (int)(end - now));
        if (ready < 0 && errno == EINTR)
            continue;
        if (ready <= 0 || (item.revents & (POLLERR | POLLNVAL)) || !(item.revents & event))
            return volume_failure(ready == 0 ? ETIMEDOUT : EIO);
        char byte;
        ssize_t bytes = send_line ? write(tty, line + pos, length - pos) : read(tty, &byte, 1);
        if (bytes < 0 && (errno == EINTR || errno == EAGAIN))
            continue;
        if (bytes <= 0 || (!send_line && byte != line[pos]))
            return volume_failure(EPROTO);
        pos += (size_t)bytes;
    }
    return pos == length ? 0 : volume_failure(ETIMEDOUT);
}

static void br_handoff16_report(int tty)
{
    /* A synchronous sysfs store may wait for device MMIO. This independent
     * pre-policy deadline also covers the case where PID 1 cannot return
     * from the store. No log or serial fd is needed to request normal reboot. */
    pid_t guard = fork();
    if (guard == 0) {
        (void)syscall(SYS_close_range, 0U, ~0U, 0U);
        struct timespec left = {.tv_sec = 40};
        while (nanosleep(&left, &left) && errno == EINTR) {}
        (void)reboot(RB_AUTOBOOT);
        _exit(1);
    }
    int fork_errno = errno;
    int announce = br16_line(tty, "BRDISPLAY/2 BEGIN kernel=31\n", 1, 350);
    if (!announce)
        (void)br16_line(tty, "BRDISPLAY/2 READY\n", 0, 1500);
    char result[2112];
    const char *stage = "watchdog";
    int error = guard < 0 ? fork_errno : 0;
    if (guard > 0) {
        stage = "attribute";
        int fd = br16_attribute();
        if (fd < 0)
            error = errno;
        else {
            if (br16_result(fd, result, sizeof(result), &stage))
                error = errno;
            close(fd);
        }
    }
    if (error)
        snprintf(result, sizeof(result), "BRDISPLAY/2 ERROR stage=%s errno=%d\n", stage, error);
    if (!announce && !br16_line(tty, result, 1, 500) &&
        !br16_line(tty, "BRDISPLAY/2 ACK\n", 0, 2000))
        (void)br16_line(tty, "BRDISPLAY/2 CONTINUE\n", 1, 250);
    if (guard > 0) {
        kill(guard, SIGKILL);
        while (waitpid(guard, NULL, 0) < 0 && errno == EINTR) {}
    }
}
