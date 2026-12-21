/* The XML and its directory inherit the labels of the immutable EROFS overlay.
 * Mount only the configuration directory inside the newly staged RAM root. */
static int br_bind_radio(const struct volume_bundle *batch, const char *root)
{
    static const struct handoff_binding cfg = {3, "etc/sysconfig", "vendor/etc/sysconfig", 0, 0};
    char path[VOLUME_PATH_MAX];
    struct stat st;
    if (batch->mounted != VOLUME_COUNT || strcmp(volume_pins[3].name, "graphics") ||
        volume_join(path, root, cfg.destination) || mkdir(path, 0755) ||
        handoff_bind(root, batch->entries[cfg.index].mountpoint, &cfg, 0) ||
        lstat(path, &st) || !S_ISDIR(st.st_mode) || st.st_uid || st.st_gid ||
        (st.st_mode & 07777) != 0755)
        return volume_failure(EINVAL);
    return 0;
}

static int br_radio_erofs(void)
{
    struct stat st;
    struct statfs fs;
    struct statvfs opts;
    const unsigned long flags = ST_RDONLY | ST_NODEV | ST_NOEXEC | ST_NOSUID;
    char xml[sizeof(br_radio_config)];
    if (statfs(br_radio_dir, &fs) || fs.f_type != EROFS_SUPER_MAGIC_V1 ||
        statfs(br_radio_file, &fs) || fs.f_type != EROFS_SUPER_MAGIC_V1 ||
        statvfs(br_radio_file, &opts) || (opts.f_flag & flags) != flags ||
        lstat(br_radio_file, &st) || !S_ISREG(st.st_mode) || st.st_uid || st.st_gid ||
        (st.st_mode & 07777) != 0444 || st.st_size != (off_t)(sizeof(xml)-1) ||
        bootstrap_read_small(br_radio_file, xml, sizeof(xml), 0) || memcmp(xml, br_radio_config, sizeof(xml)))
        return volume_failure(EINVAL);
    return 0;
}

