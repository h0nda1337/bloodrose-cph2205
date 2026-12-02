/* SPDX-License-Identifier: BSD-2-Clause
 * Copyright (c) 2026 h0nda1337
 *
 * Bounded, RAM-only Android BPF compatibility probe, intended as a fixed child
 * of the recovery capture PID1. At its initial prototype date this source had
 * not been run on a device. Historical diagnostic binaries later loaded the
 * ARRAY and SCHED_ACT tests without attaching a program. This public source
 * copy has not been executed again on the phone.
 *
 * Kernel UAPI subset (attribute layouts, commands, program/map types):
 * https://android.googlesource.com/kernel/common/+/refs/heads/deprecated/android-4.19-stable/include/uapi/linux/bpf.h
 * ARRAY[1] write sentinel used by Android14 bpfloader:
 * https://android.googlesource.com/platform/system/bpf/+/android-14.0.0_r1/bpfloader/BpfLoader.cpp
 *
 * No attach, pin, test-run, mount, sysctl write, sockets, or device-node access.
 * The two-instruction SCHED_ACT program is loaded and closed, never attached
 * or executed. All successful BPF FDs are closed before exit.
 */
#define _GNU_SOURCE
#include <errno.h>
#include <inttypes.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <sys/resource.h>
#include <sys/syscall.h>
#include <sys/utsname.h>
#include <unistd.h>

/* A local UAPI subset avoids requiring a kernel-header sysroot to cross-build. */
enum {
    BR_BPF_MAP_CREATE = 0,
    BR_BPF_MAP_LOOKUP_ELEM = 1,
    BR_BPF_MAP_UPDATE_ELEM = 2,
    BR_BPF_PROG_LOAD = 5,
    BR_BPF_MAP_TYPE_ARRAY = 2,
    BR_BPF_PROG_TYPE_SCHED_ACT = 4,
    BR_BPF_ANY = 0,
    BR_TC_ACT_OK = 0
};

struct br_map_create {
    uint32_t map_type, key_size, value_size, max_entries, map_flags;
};
struct br_map_elem {
    uint32_t map_fd, padding;
    uint64_t key, value, flags;
};
struct br_prog_load {
    uint32_t prog_type, insn_cnt;
    uint64_t insns, license;
    uint32_t log_level, log_size;
    uint64_t log_buf;
    uint32_t kern_version, prog_flags;
    char prog_name[16];
    uint32_t prog_ifindex, expected_attach_type;
};
union br_attr {
    uint64_t alignment;
    unsigned char zero_tail[128];
    struct br_map_create map_create;
    struct br_map_elem map_elem;
    struct br_prog_load prog_load;
};
struct br_insn {
    uint8_t code, dst_src;
    int16_t off;
    int32_t imm;
};

_Static_assert(sizeof(struct br_insn) == 8, "BPF instruction ABI");
_Static_assert(sizeof(struct br_map_create) == 20, "BPF map-create ABI");
_Static_assert(sizeof(struct br_map_elem) == 32, "BPF map-element ABI");
_Static_assert(offsetof(struct br_map_elem, key) == 8, "BPF aligned key pointer");
_Static_assert(sizeof(struct br_prog_load) == 72, "BPF program-load ABI");
_Static_assert(offsetof(struct br_prog_load, log_buf) == 32, "BPF log pointer ABI");
_Static_assert(offsetof(struct br_prog_load, expected_attach_type) == 68,
               "BPF expected-attach ABI");

static int call_bpf(unsigned int command, const union br_attr *attr, size_t size) {
    return (int)syscall(SYS_bpf, command, attr, size);
}

static void result(const char *step, int rc, int saved_errno) {
    printf("BR_BPF %s rc=%d errno=%d message=%s\n", step, rc, saved_errno,
           saved_errno ? strerror(saved_errno) : "OK");
    if (!saved_errno) return;
    switch (saved_errno) {
    case EPERM:
    case EACCES:
        puts("BR_BPF note=permission/capability/LSM-or-memlock; not proof of unsupported BPF");
        break;
    case ENOSYS:
        puts("BR_BPF note=BPF-syscall-unavailable-or-filtered; check execution context");
        break;
    case EINVAL:
        puts("BR_BPF note=invalid-attribute/type/instruction-or-unregistered-type; inspect verifier log; not a unique diagnosis");
        break;
    case ENOMEM:
    case ENOSPC:
    case E2BIG:
        puts("BR_BPF note=resource/size-or-log-limit; not proof of missing kernel feature");
        break;
    default:
        puts("BR_BPF note=unclassified; preserve errno and verifier log before proposing kernel changes");
        break;
    }
}

static void context_line(const char *path) {
    FILE *file = fopen(path, "re");
    if (!file) {
        printf("BR_BPF context path=%s unavailable_errno=%d\n", path, errno);
        return;
    }
    char line[256];
    if (fgets(line, sizeof(line), file)) {
        line[strcspn(line, "\r\n")] = '\0';
        printf("BR_BPF context path=%s value=%s\n", path, line);
    }
    fclose(file);
}

static void print_context(void) {
    struct utsname uts;
    if (uname(&uts) == 0)
        printf("BR_BPF kernel=%s machine=%s\n", uts.release, uts.machine);
    printf("BR_BPF uid=%lu euid=%lu\n", (unsigned long)getuid(),
           (unsigned long)geteuid());
    struct rlimit limit;
    if (getrlimit(RLIMIT_MEMLOCK, &limit) == 0)
        printf("BR_BPF memlock_soft=%" PRIu64 " memlock_hard=%" PRIu64 "\n",
               (uint64_t)limit.rlim_cur, (uint64_t)limit.rlim_max);
    FILE *file = fopen("/proc/self/status", "re");
    if (file) {
        char line[256];
        while (fgets(line, sizeof(line), file)) {
            if (!strncmp(line, "CapEff:", 7) || !strncmp(line, "CapPrm:", 7))
                printf("BR_BPF %s", line);
        }
        fclose(file);
    }
    context_line("/proc/sys/kernel/unprivileged_bpf_disabled");
    context_line("/proc/sys/net/core/bpf_jit_enable");
    context_line("/sys/fs/selinux/enforce");
}

static int probe_array(void) {
    union br_attr attr = {0};
    uint32_t key = 1, value = 1, observed = UINT32_MAX;
    attr.map_create = (struct br_map_create){
        .map_type = BR_BPF_MAP_TYPE_ARRAY, .key_size = 4, .value_size = 4,
        .max_entries = 2, .map_flags = 0
    };
    errno = 0;
    int fd = call_bpf(BR_BPF_MAP_CREATE, &attr, sizeof(attr.map_create));
    int error = fd < 0 ? errno : 0;
    result("array_create", fd, error);
    if (fd < 0) return 1;

    memset(&attr, 0, sizeof(attr));
    attr.map_elem = (struct br_map_elem){
        .map_fd = (uint32_t)fd, .key = (uint64_t)(uintptr_t)&key,
        .value = (uint64_t)(uintptr_t)&value, .flags = BR_BPF_ANY
    };
    errno = 0;
    int rc = call_bpf(BR_BPF_MAP_UPDATE_ELEM, &attr, sizeof(attr.map_elem));
    error = rc < 0 ? errno : 0;
    result("array_update_key1_value1", rc, error);
    int failed = rc < 0;

    attr.map_elem.value = (uint64_t)(uintptr_t)&observed;
    errno = 0;
    rc = call_bpf(BR_BPF_MAP_LOOKUP_ELEM, &attr, sizeof(attr.map_elem));
    error = rc < 0 ? errno : 0;
    result("array_lookup_key1", rc, error);
    if (rc < 0) failed = 1;
    printf("BR_BPF array_readback=%" PRIu32 " expected=1 match=%d\n",
           observed, rc == 0 && observed == value);
    if (rc == 0 && observed != value) failed = 1;
    errno = 0;
    rc = close(fd);
    result("array_close", rc, rc < 0 ? errno : 0);
    return failed;
}

static int probe_unattached_sched_act(void) {
    const struct br_insn insns[2] = {
        /* BPF_ALU64 | BPF_MOV | BPF_K: r0 = TC_ACT_OK. */
        {.code = 0xb7, .dst_src = 0, .off = 0, .imm = BR_TC_ACT_OK},
        /* BPF_JMP | BPF_EXIT. No helper calls or memory/context access. */
        {.code = 0x95, .dst_src = 0, .off = 0, .imm = 0}
    };
    const char license[] = "GPL";
    char verifier_log[4096] = {0};
    union br_attr attr = {0};
    attr.prog_load = (struct br_prog_load){
        .prog_type = BR_BPF_PROG_TYPE_SCHED_ACT, .insn_cnt = 2,
        .insns = (uint64_t)(uintptr_t)insns,
        .license = (uint64_t)(uintptr_t)license,
        .log_level = 1, .log_size = sizeof(verifier_log),
        .log_buf = (uint64_t)(uintptr_t)verifier_log,
        .kern_version = 0, .prog_flags = 0,
        .prog_ifindex = 0, .expected_attach_type = 0
    };
    memcpy(attr.prog_load.prog_name, "br_sched_probe", sizeof("br_sched_probe"));
    errno = 0;
    int fd = call_bpf(BR_BPF_PROG_LOAD, &attr, sizeof(attr.prog_load));
    int error = fd < 0 ? errno : 0;
    result("sched_act_load_unattached", fd, error);
    verifier_log[sizeof(verifier_log) - 1] = '\0';
    size_t log_len = strnlen(verifier_log, sizeof(verifier_log));
    printf("BR_BPF verifier_log_bytes=%zu limit=4095\nBR_BPF verifier_log_begin\n", log_len);
    if (log_len) fwrite(verifier_log, 1, log_len, stdout);
    if (log_len && verifier_log[log_len - 1] != '\n') putchar('\n');
    puts("BR_BPF verifier_log_end");
    if (fd < 0) return 1;
    errno = 0;
    int rc = close(fd);
    result("sched_act_close", rc, rc < 0 ? errno : 0);
    return 0;
}

int main(void) {
    setvbuf(stdout, NULL, _IONBF, 0);
    alarm(5);
    puts("BR_BPF probe_version=1 no_attach=1 no_pin=1 no_program_execution=1");
    print_context();
    int array_failed = probe_array();
    int sched_failed = probe_unattached_sched_act();
    int status = array_failed | (sched_failed << 1);
    printf("BR_BPF summary array_pass=%d sched_act_load_pass=%d exit_mask=%d\n",
           !array_failed, !sched_failed, status);
    alarm(0);
    return status;
}
