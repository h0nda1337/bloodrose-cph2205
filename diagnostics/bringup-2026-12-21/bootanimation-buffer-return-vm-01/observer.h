/* Diskless VM only. Register uprobes on the final, read-only guest mounts,
 * before the original Android SELinux policy is loaded. */
static const struct { const char *name; const char *definition; } br_buffer_events[] = {
/* EVENTS */
};

static int br_control_write(const char *path, const char *value, int append)
{
    int fd = open(path, O_WRONLY | O_CLOEXEC | O_NOFOLLOW | (append ? O_APPEND : 0));
    if (fd < 0)
        return errno;
    ssize_t n = write(fd, value, strlen(value));
    int error = n < 0 ? errno : ((size_t)n == strlen(value) ? 0 : EIO);
    close(fd);
    return error;
}

static void br_setup_buffer_trace(void)
{
    const char *trace = "/sys/kernel/tracing";
    if (mount("tracefs", trace, "tracefs", MS_NOSUID | MS_NODEV | MS_NOEXEC, NULL) && errno != EBUSY) {
        dprintf(STDERR_FILENO, "<3>BRBUF mount_errno=%d\n", errno);
        return;
    }
    size_t active = 0;
    for (size_t i = 0; i < sizeof(br_buffer_events)/sizeof(br_buffer_events[0]); ++i) {
        const char *name = br_buffer_events[i].name;
        char path[160];
        int added = br_control_write("/sys/kernel/tracing/uprobe_events", br_buffer_events[i].definition, 1);
        snprintf(path, sizeof(path), "%s/events/brbuf/%s/enable", trace, name);
        int enabled = added ? -1 : br_control_write(path, "1\n", 0);
        dprintf(STDERR_FILENO, "<3>BRBUF configure=%s add_errno=%d enable_errno=%d\n", name, added, enabled);
        active += !added && !enabled;
    }
    dprintf(STDERR_FILENO, "<3>BRBUF armed=%zu total=%zu\n", active,
            sizeof(br_buffer_events)/sizeof(br_buffer_events[0]));
}
