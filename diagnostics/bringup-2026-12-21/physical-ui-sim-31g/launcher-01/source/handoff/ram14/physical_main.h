#include "physical_handoff16.h"
#include "rootfs_budget.h"
/* SPDX-License-Identifier: BSD-2-Clause */

int main(int argc, char **argv)
{
    if (argc != 1) {
#ifdef BR_PHYSICAL_HAS_RUNTIME_PREPARER
        return runtime_preparer(argc, argv);
#else
        return br_run_preparer_dispatch(argc, argv) ? 100 : 0;
#endif
    }
    if (getpid() != 1 || getuid() || geteuid())
        return 125;

    const unsigned long flags = MS_NOSUID | MS_NODEV | MS_NOEXEC;
    if (mount("proc", "/proc", "proc", flags, NULL))
        runtime_poweroff("physical-proc-mount", errno);
    if (mount("sysfs", "/sys", "sysfs", flags, NULL))
        runtime_poweroff("physical-sysfs-mount", errno);
    if (runtime_platform_identity())
        runtime_poweroff("physical-target-rejected", errno);
    if (physical_boot_init_alias())
        runtime_poweroff("physical-boot-init-alias", errno);

    lab_deadline = monotonic_ms();
    if (lab_deadline < 0)
        runtime_poweroff("physical-stage-clock", errno);
    lab_deadline += 240000;
    signal(SIGPIPE, SIG_IGN);
    host_preflight_valid = load_host_preflight();
    if (!phase_guard() || bootstrap_verify_disk_inventory())
        runtime_poweroff("physical-preflight-or-disk-inventory", errno ? errno : EPERM);
    if (setup_minimal_dev() || mount("tmpfs", "/tmp", "tmpfs", flags, "size=16m,noswap,mode=0700") ||
        mknod("/dev/kmsg", S_IFCHR | 0600, makedev(1, 11)) ||
        setxattr("/dev/kmsg", "security.selinux", runtime_kmsg_label, sizeof(runtime_kmsg_label), 0))
        runtime_poweroff("physical-ram-filesystems-or-kmsg", errno);
    int kmsg = open("/dev/kmsg", O_WRONLY | O_CLOEXEC | O_NOFOLLOW);
    if (kmsg < 0 || dup2(kmsg, STDERR_FILENO) < 0)
        runtime_poweroff("physical-kmsg-open", errno);
    if (kmsg != STDERR_FILENO)
        close(kmsg);
    if (br_rootfs_budget() || runtime_rootfs_capacity())
        runtime_poweroff("physical-rootfs-capacity", errno);

    struct volume_bundle batch = {.control = -1, .end = lab_deadline, .guard = phase_guard};
    for (size_t i = 0; i < VOLUME_COUNT; ++i) {
        batch.entries[i].loop = -1;
        batch.entries[i].image = -1;
    }
    struct android_ram_context context = {.batch = &batch};
    int transport = -1;
    if (runtime_read_pin(&context.self) || (transport = stage_runtime_batch(&batch)) < 0) {
        int error = errno;
        runtime_log(batch.stage ? batch.stage : "physical-staging", error);
        volume_cleanup(&batch);
        runtime_poweroff("physical-ram-batch-rejected", error);
    }
    for (size_t i = 0; i < VOLUME_COUNT; ++i) {
        if (fstat(batch.entries[i].image, &context.backing[i])) {
            int error = errno;
            close(transport);
            volume_cleanup(&batch);
            runtime_poweroff("physical-rootfs-backing-manifest", error);
        }
    }
    if (!phase_guard() || bootstrap_verify_disk_inventory()) {
        int error = errno ? errno : EPERM;
        close(transport);
        volume_cleanup(&batch);
        runtime_poweroff("physical-post-transfer-guard", error);
    }
    if (physical_signal_staged(transport, &batch)) {
        int error = errno;
        close(transport);
        volume_cleanup(&batch);
        runtime_poweroff("physical-staged-marker", error);
    }
    br_handoff16_report(transport);
    brcad_start(transport);
    runtime_log("physical-manual-observation", 0);
    struct handoff_report result = supervise_android(runtime_android_pid1, &context);
    brcad_tick(1);
    brcad_end(result.reason == HANDOFF_EXITED ? "exited" : "failed");
    close(transport);
    runtime_poweroff("physical-runtime-returned", result.problem);
}
