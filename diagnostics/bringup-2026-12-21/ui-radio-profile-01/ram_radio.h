/* Use the Motorola package scan configuration for just the Unisoc modem extension.
 * RAM guest only. The original system_ext APK, Android telephony and all SELinux
 * rules are untouched. Fail closed if the profile or mounted package differs. */
static const char br_radio_dir[] = "/vendor/etc/sysconfig";
static const char br_radio_file[] = "/vendor/etc/sysconfig/bloodrose-radio.xml";
static const char br_radio_label[] = "u:object_r:vendor_configs_file:s0";
static const char br_radio_config[] =
    "<config>\n"
    "    <scan-in-config config=\"ro.boot.init_rc\" value=\"/bloodrose/init.rc\">\n"
    "        <disallowed-scan-path name=\"/system_ext/priv-app/radio_interactor_service\"/>\n"
    "    </scan-in-config>\n"
    "</config>\n";

static int br_ram_radio_profile(void)
{
    static const char apk[] = "/system_ext/priv-app/radio_interactor_service/radio_interactor_service.apk";
    static const char expected[] = "953f20ed046f4d04d49a11fd44926c3bd38cecd23f7a39715cac8bebb2eea0d6";
    const unsigned long mode = MS_BIND | MS_RDONLY | MS_NOSUID | MS_NODEV | MS_NOEXEC;
    const unsigned long check = ST_NOSUID | ST_NODEV | ST_NOEXEC | ST_RDONLY;
    struct stat node;
    struct statfs fs;
    struct statvfs options;
    if (getpid() != 1 || statfs("/vendor/etc", &fs) || fs.f_type != TMPFS_MAGIC ||
        statfs(apk, &fs) || fs.f_type != EROFS_SUPER_MAGIC_V1 ||
        statvfs(apk, &options) || !(options.f_flag & ST_RDONLY))
        return volume_failure(EINVAL);
    int fd = open(apk, O_RDONLY | O_NOFOLLOW | O_CLOEXEC);
    if (fd < 0)
        return -1;
    if (fstat(fd, &node) || !S_ISREG(node.st_mode) || node.st_uid || node.st_gid ||
        (node.st_mode & 07777) != 0644 || node.st_size != 577950) {
        close(fd);
        return volume_failure(EINVAL);
    }
    unsigned char bytes[4096];
    char digest[65];
    struct hash256 sum;
    hash_init(&sum);
    off_t size = 0;
    ssize_t count;
    while ((count = read(fd, bytes, sizeof(bytes))) > 0) {
        size += count;
        if (size > node.st_size)
            break;
        hash_update(&sum, bytes, (size_t)count);
    }
    hash_final(&sum, digest);
    if (close(fd) || count != 0 || size != node.st_size || strcmp(digest, expected))
        return volume_failure(EIO);
    if (mkdir(br_radio_dir, 0755) ||
        setxattr(br_radio_dir, "security.selinux", br_radio_label, sizeof(br_radio_label), 0))
        return -1;
    fd = open(br_radio_file, O_WRONLY | O_CREAT | O_EXCL | O_CLOEXEC | O_NOFOLLOW, 0444);
    if (fd < 0)
        return -1;
    int error = bootstrap_write_all(fd, (const unsigned char *)br_radio_config, sizeof(br_radio_config)-1) ? errno : 0;
    if (close(fd) || error)
        return volume_failure(error ? error : errno);
    char xml[sizeof(br_radio_config)];
    if (setxattr(br_radio_file, "security.selinux", br_radio_label, sizeof(br_radio_label), 0) ||
        mount(br_radio_dir, br_radio_dir, NULL, MS_BIND, NULL) ||
        mount(NULL, br_radio_dir, NULL, MS_REMOUNT | mode, NULL) ||
        statvfs(br_radio_file, &options) || (options.f_flag & check) != check ||
        bootstrap_read_small(br_radio_file, xml, sizeof(xml), 0) ||
        memcmp(xml, br_radio_config, sizeof(xml)))
        return volume_failure(EINVAL);
    return 0;
}

static int br_ram_radio_check(void)
{
    return bootstrap_xattr(br_radio_dir, br_radio_label) || bootstrap_xattr(br_radio_file, br_radio_label);
}

