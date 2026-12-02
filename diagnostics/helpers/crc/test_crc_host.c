#include "bloodrose_private_identity.h"
// SPDX-License-Identifier: BSD-2-Clause
/* Host-only syscall simulation. No real device open, mknod or ioctl exists here. */
#define main audited_crc_main
#define open fake_open
#define read fake_read
#define close fake_close
#define geteuid fake_geteuid
#define getppid fake_getppid
#define uname fake_uname
#define clock_gettime fake_clock_gettime
#define statfs(...) fake_statfs(__VA_ARGS__)
#define fstat fake_fstat
#define opendir fake_opendir
#define readdir fake_readdir
#define closedir fake_closedir
#define realpath fake_realpath
#define lstat fake_lstat
#define mknod fake_mknod
#define unlink fake_unlink
#define ioctl fake_ioctl
#ifndef HELPER_SOURCE
#define HELPER_SOURCE "i2c_crc.c"
#endif
#include HELPER_SOURCE
#undef main
#undef open
#undef read
#undef close
#undef geteuid
#undef getppid
#undef uname
#undef clock_gettime
#undef statfs
#undef fstat
#undef opendir
#undef readdir
#undef closedir
#undef realpath
#undef lstat
#undef mknod
#undef unlink
#undef ioctl
#include <assert.h>
#include <stdarg.h>

static const char *scenario;
static int clock_calls, opens, funcs_calls, rdwr_calls, unlink_calls, entries;
static const char *opened_path;
static char file_data[4096];
static size_t file_size;
static struct dirent entry;

static int is_case(const char *name) { return !strcmp(scenario, name); }

static const char canonical[] = "BLOODROSE_HOST_PREFLIGHT_V1\nmodel=CPH2205\n"
    "serial=" BLOODROSE_EXPECTED_SERIAL "\nnormal_boot_completed=1\nbattery_percent=80\n"
    "observed_utc=2026-11-30T09:00:00Z\n";

static void fixture(void)
{
    const char *text = canonical;
    if (is_case("wrong-serial"))
        text = "BLOODROSE_HOST_PREFLIGHT_V1\nmodel=CPH2205\nserial=OTHER\n"
            "normal_boot_completed=1\nbattery_percent=80\nobserved_utc=2026-11-30T09:00:00Z\n";
    if (is_case("duplicate-preflight"))
        text = "BLOODROSE_HOST_PREFLIGHT_V1\nmodel=CPH2205\nserial=" BLOODROSE_EXPECTED_SERIAL "\n"
            "normal_boot_completed=1\nbattery_percent=80\nobserved_utc=2026-11-30T09:00:00Z\n"
            "normal_boot_completed=0\n";
    if (is_case("reordered-preflight"))
        text = "BLOODROSE_HOST_PREFLIGHT_V1\nserial=" BLOODROSE_EXPECTED_SERIAL "\nmodel=CPH2205\n"
            "normal_boot_completed=1\nbattery_percent=80\nobserved_utc=2026-11-30T09:00:00Z\n";
    file_size = strlen(text);
    memcpy(file_data, text, file_size);
}

int fake_open(const char *path, int flags, ...)
{
    (void)flags;
    if (!strcmp(path, DEV_NODE)) { ++opens; return 91; }
    opened_path = path;
    return 90;
}

ssize_t fake_read(int fd, void *buffer, size_t capacity)
{
    static const char compatible[] = "mediatek,mt6779-i2c";
    static const uint32_t reg[] = {0, 0x11016000, 0, 0x1000, 0, 0x11000500, 0, 0x80};
    unsigned char raw[128];
    const void *data = raw;
    size_t size = 0;
    assert(fd == 90);
    if (!strcmp(opened_path, "/host-preflight.txt")) { data = file_data; size = file_size; }
    else if (strstr(opened_path, "/compatible")) { data = compatible; size = sizeof(compatible); }
    else if (strstr(opened_path, "/reg")) {
        for (size_t i = 0; i < sizeof(reg) / sizeof(*reg); ++i)
            for (unsigned j = 0; j < 4; ++j) raw[i * 4 + j] = (unsigned char)(reg[i] >> (24 - j * 8));
        size = sizeof(reg);
    } else if (strstr(opened_path, "/clock-frequency")) {
        uint32_t frequency = (is_case("wrong-speed") || (is_case("guard-changed") && rdwr_calls)) ? 400000 : 100000;
        for (unsigned j = 0; j < 4; ++j) raw[j] = (unsigned char)(frequency >> (24 - j * 8));
        size = 4;
    } else if (strstr(opened_path, "/status")) {
        data = is_case("enabled-child") ? "okay\0" : "disabled\0";
        size = is_case("enabled-child") ? 5 : 9;
    } else if (strstr(opened_path, "/dev")) {
        const char *text = strstr(opened_path, "i2c-6") ? "89:6\n" : "89:5\n";
        if (is_case("wrong-minor")) text = "89:7\n";
        data = text; size = strlen(text);
    } else { assert(!"Unexpected mocked read path"); }
    if (size > capacity) size = capacity;
    memcpy(buffer, data, size);
    return (ssize_t)size;
}

int fake_close(int fd) { assert(fd == 90 || fd == 91); return 0; }
uid_t fake_geteuid(void) { return is_case("nonroot") ? 1000 : 0; }
pid_t fake_getppid(void) { return is_case("wrong-parent") ? 2 : 1; }
int fake_uname(struct utsname *value)
{
    memset(value, 0, sizeof(*value));
    strcpy(value->release, is_case("wrong-kernel") ? "4.19.191+" :
        "6.6.89-cph2205-lab-gebbf6177d5ae-dirty");
    return 0;
}
int fake_clock_gettime(clockid_t id, struct timespec *value)
{
    assert(id == CLOCK_MONOTONIC);
    int call = clock_calls++;
    if ((is_case("before-clock-fail") && call == 2) ||
        (is_case("after-clock-fail") && call == 3)) { errno = EIO; return -1; }
    value->tv_sec = 1; value->tv_nsec = call * 1000000;
    if (is_case("expired-entry")) value->tv_sec = 45;
    if (is_case("late-transfer") && call == 2) value->tv_sec = 45;
    if (is_case("after-deadline") && call == 3) value->tv_sec = 45;
    if (is_case("backwards-clock") && call == 3) value->tv_sec = 0;
    return 0;
}
int fake_statfs(const char *path, struct statfs *value)
{
    memset(value, 0, sizeof(*value));
    value->f_type = !strcmp(path, "/dev") ? TMPFS_MAGIC : SYSFS_MAGIC;
    if (is_case("wrong-filesystem")) value->f_type = 0;
    return 0;
}
int fake_fstat(int fd, struct stat *value)
{
    assert(fd == 90);
    memset(value, 0, sizeof(*value));
    value->st_mode = S_IFREG | 0600;
    value->st_size = (off_t)file_size;
    return 0;
}
DIR *fake_opendir(const char *path)
{
    assert(!strcmp(path, ADAPTER_CLASS));
    entries = 0; return is_case("missing-adapter") ? NULL : (DIR *)&entry;
}
struct dirent *fake_readdir(DIR *directory)
{
    assert(directory == (DIR *)&entry);
    if (entries++ == 0) { strcpy(entry.d_name, "i2c-5"); return &entry; }
    if (is_case("duplicate-adapter") && entries == 2) {
        strcpy(entry.d_name, "i2c-6"); return &entry;
    }
    return NULL;
}
int fake_closedir(DIR *directory) { assert(directory == (DIR *)&entry); return 0; }
char *fake_realpath(const char *path, char *resolved)
{
    assert(strstr(path, "/of_node"));
    strcpy(resolved, is_case("wrong-of-node") ? "/sys/wrong" : DT_BUS);
    return resolved;
}
int fake_lstat(const char *path, struct stat *value)
{
    if (!strcmp(path, DEV_NODE)) {
        memset(value, 0, sizeof(*value));
        value->st_mode = is_case("wrong-created-node") ? S_IFREG : S_IFCHR;
        value->st_rdev = makedev(89, 5);
        return 0;
    }
    assert(strstr(path, "-0034") || strstr(path, "-0064"));
    if ((is_case("claimed-address") && strstr(path, "-0034")) ||
        (is_case("claimed64") && strstr(path, "-0064")) ||
        (is_case("claimed-late64") && rdwr_calls && strstr(path, "-0064"))) return 0;
    errno = is_case("address-metadata-denied") ? EACCES : ENOENT;
    return -1;
}
int fake_mknod(const char *path, mode_t mode, dev_t device)
{
    assert(!strcmp(path, DEV_NODE)); assert(mode == (S_IFCHR | 0600));
    assert(major(device) == 89 && minor(device) == 5);
    if (is_case("mknod-fail")) { errno = EEXIST; return -1; }
    return 0;
}
int fake_unlink(const char *path) { assert(!strcmp(path, DEV_NODE)); ++unlink_calls; return 0; }

#include "primary_crc8_reference.c"
static unsigned char reference_table[256];

static int indexed_case(const char *prefix, unsigned int index)
{
    char name[64];
    snprintf(name, sizeof(name), "%s-%u", prefix, index);
    return is_case(name);
}

int fake_ioctl(int fd, unsigned long request, ...)
{
    va_list args;
    void *argument;
    assert(fd == 91);
    va_start(args, request); argument = va_arg(args, void *); va_end(args);
    if (request == I2C_FUNCS) {
        ++funcs_calls;
        *(unsigned long *)argument = is_case("no-capability") ? 0 : I2C_FUNC_I2C;
        return 0;
    }
    assert(request == I2C_RDWR);
    unsigned int index = (unsigned int)rdwr_calls++;
    assert(index < 5);
    /* This contract comes from ACK/OPPO protocol, independently of helper table. */
    static const unsigned int addresses[] = {0x34, 0x64, 0x64, 0x64, 0x64};
    static const unsigned int commands[] = {0, 0xc4, 0x09, 0x0b, 0x0f};
    static const unsigned int lengths[] = {1, 5, 2, 2, 2};
    static const unsigned char payloads[5][4] = {
        {0x53}, {0x00, 0x44, 0x20, 0x00}, {0xaa}, {0x44}, {0x2a},
    };
    struct i2c_rdwr_ioctl_data *transfer = argument;
    assert(transfer->nmsgs == 2);
    assert(transfer->msgs[0].addr == addresses[index] && transfer->msgs[1].addr == addresses[index]);
    assert(transfer->msgs[0].flags == 0 && transfer->msgs[1].flags == I2C_M_RD);
    assert(transfer->msgs[0].len == 1 && transfer->msgs[1].len == lengths[index]);
    assert(transfer->msgs[0].buf[0] == commands[index]);
    unsigned int data_length = index == 1 ? 4 : 1;
    memcpy(transfer->msgs[1].buf, payloads[index], data_length);
    if (!index) {
        if (is_case("wrong-family")) transfer->msgs[1].buf[0] = 0x40;
        if (is_case("wrong-identity")) transfer->msgs[1].buf[0] = 0x51;
    } else {
        unsigned char frame[6] = {0xc9, (unsigned char)commands[index]};
        memcpy(frame + 2, payloads[index], data_length);
        transfer->msgs[1].buf[data_length] = reference_crc8(reference_table, frame, 2 + data_length, 0);
        if (indexed_case("bad-crc", index)) transfer->msgs[1].buf[data_length] ^= 1;
    }
    if ((is_case("short-transfer") && !index) || indexed_case("short", index)) return 1;
    if ((is_case("ioctl-error") && !index) || indexed_case("error", index)) { errno = EREMOTEIO; return -1; }
    if (is_case("altered-length-1") && index == 1) --transfer->msgs[1].len;
    if (is_case("success-errno-1") && index == 1) errno = EIO;
    return 2;
}

int main(int argc, char **argv)
{
    assert(argc == 2); scenario = argv[1]; fixture();
    reference_crc8_populate_msb(reference_table, 0x07);
#ifndef LEGACY_REVIEW_FIXTURE
    if (is_case("canonical-parser")) {
        char text[1024];
        size_t count = strlen(canonical);
        assert(canonical_preflight(canonical, count));
        for (size_t size = 0; size < count; ++size)
            assert(!canonical_preflight(canonical, size));
        for (size_t index = 0; index < count; ++index) {
            memcpy(text, canonical, count); text[index] = '\0';
            assert(!canonical_preflight(text, count));
        }
        static const char *bad_battery[] = {"19", "101", "0", "-1", "+20", "020", "", "9999999999"};
        static const char *good_battery[] = {"20", "80", "100"};
        for (size_t i = 0; i < sizeof(bad_battery) / sizeof(*bad_battery); ++i) {
            int size = snprintf(text, sizeof(text), "BLOODROSE_HOST_PREFLIGHT_V1\nmodel=CPH2205\n"
                "serial=" BLOODROSE_EXPECTED_SERIAL "\nnormal_boot_completed=1\nbattery_percent=%s\n"
                "observed_utc=2026-11-30T09:00:00Z\n", bad_battery[i]);
            assert(!canonical_preflight(text, (size_t)size));
        }
        for (size_t i = 0; i < sizeof(good_battery) / sizeof(*good_battery); ++i) {
            int size = snprintf(text, sizeof(text), "BLOODROSE_HOST_PREFLIGHT_V1\nmodel=CPH2205\n"
                "serial=" BLOODROSE_EXPECTED_SERIAL "\nnormal_boot_completed=1\nbattery_percent=%s\n"
                "observed_utc=2026-11-30T09:00:00Z\n", good_battery[i]);
            assert(canonical_preflight(text, (size_t)size));
        }
        memcpy(text, canonical, count); text[count] = '\n';
        assert(!canonical_preflight(text, count + 1));
        memcpy(text, canonical, count); text[count - 2] = '+';
        assert(!canonical_preflight(text, count));
        printf("HOST_SIM_PASS canonical-parser bounded_truncation_nul_battery=true no_real_ioctl=true\n");
        return 0;
    }
#endif
    if (is_case("crc-reference")) {
        static const unsigned char vector[] = "123456789";
        assert(reference_crc8(reference_table, vector, 9, 0) == 0xf4);
        assert(crc8_msb_07(vector, 9) == 0xf4);
        for (unsigned int value = 0; value < 256; ++value) {
            unsigned char byte = (unsigned char)value;
            assert(crc8_msb_07(&byte, 1) == reference_crc8(reference_table, &byte, 1, 0));
            for (unsigned int index = 1; index < 5; ++index) {
                unsigned char frame[6] = {0xc9, fixed_reads[index].command};
                for (unsigned int offset = 0; offset < fixed_reads[index].data_bytes; ++offset)
                    frame[offset + 2] = (unsigned char)(value + offset * 73);
                assert(crc8_msb_07(frame, 2 + fixed_reads[index].data_bytes) ==
                       reference_crc8(reference_table, frame, 2 + fixed_reads[index].data_bytes, 0));
            }
        }
        assert(!rdwr_calls && !opens && !funcs_calls);
        puts("HOST_SIM_PASS crc-reference standardF4_and_primary_table=true no_real_ioctl=true");
        return 0;
    }
    if (is_case("invalid-index")) {
        assert(fixed_read_once(91, 5, 5) == 87);
        assert(!rdwr_calls && !opens && !funcs_calls);
        puts("HOST_SIM_PASS invalid-index no_real_ioctl=true");
        return 0;
    }
    int expected = 0, expected_rdwr = 0;
    if (is_case("success")) expected_rdwr = 5;
    else if (is_case("after-clock-fail") || is_case("backwards-clock") || is_case("after-deadline")) { expected = 85; expected_rdwr = 1; }
    else if (is_case("short-transfer") || is_case("ioctl-error")) { expected = 83; expected_rdwr = 1; }
    else if (is_case("wrong-family") || is_case("wrong-identity")) { expected = 84; expected_rdwr = 1; }
    else if (is_case("before-clock-fail") || is_case("late-transfer")) expected = 85;
    else if (is_case("missing-adapter") || is_case("duplicate-adapter") ||
             is_case("wrong-of-node") || is_case("wrong-minor") || is_case("claimed-address") ||
             is_case("claimed64") || is_case("address-metadata-denied")) expected = 78;
    else if (is_case("claimed-late64")) { expected = 78; expected_rdwr = 1; }
    else if (is_case("guard-changed")) { expected = 77; expected_rdwr = 1; }
    else if (is_case("mknod-fail")) expected = 79;
    else if (is_case("wrong-created-node")) expected = 80;
    else if (is_case("no-capability")) expected = 82;
    else if (is_case("altered-length-1") || is_case("success-errno-1")) { expected = 83; expected_rdwr = 2; }
    else {
        expected = 77;
        for (unsigned int index = 1; index < 5; ++index) {
            if (indexed_case("bad-crc", index)) { expected = 86; expected_rdwr = (int)index + 1; }
            if (indexed_case("short", index) || indexed_case("error", index)) { expected = 83; expected_rdwr = (int)index + 1; }
        }
    }
    int result = audited_crc_main();
    if (result != expected || rdwr_calls != expected_rdwr) {
        fprintf(stderr, "FAIL %s rc=%d expected=%d rdwr=%d expected=%d\n",
                scenario, result, expected, rdwr_calls, expected_rdwr);
        return 1;
    }
    if ((expected == 77 || expected == 78) && !expected_rdwr) assert(!opens && !funcs_calls);
    if (expected_rdwr) assert(unlink_calls == 1);
    puts("HOST_SIM_PASS no_real_ioctl=true");
    return 0;
}
