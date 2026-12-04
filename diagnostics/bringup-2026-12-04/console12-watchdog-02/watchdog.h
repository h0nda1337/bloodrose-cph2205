/* SPDX-License-Identifier: BSD-2-Clause */
#ifndef BR_CONSOLE12_WATCHDOG_H
#define BR_CONSOLE12_WATCHDOG_H
#include <stdint.h>
#include <sys/types.h>
enum br_wd_reason {BR_WD_DEADLINE=1,BR_WD_CHILD_SETUP=2,BR_WD_FD_CLOSE=3,BR_WD_CLOCK_FAILURE=4};
enum {BR_WD_CALLBACK_RETURNED=121,BR_WD_RESTART_RETURNED=122};
typedef void (*br_wd_terminal)(void *context,enum br_wd_reason,int error);
struct br_wd_config {
    uint64_t absolute_deadline_ns,ready_deadline_ns;
    unsigned char nonce[16];
    int reviewed_direct_boot; /* External exact-image/PID1/initial-namespace proof, NOT inferred here. */
    br_wd_terminal terminal;void *context;
};
struct br_wd_handle {pid_t pid;uint64_t absolute_deadline_ns;unsigned char nonce[16];int ready_confirmed;};
struct br_wd_ready {
    uint64_t magic;uint32_t version,bytes,child,parent;
    uint64_t absolute_deadline_ns;unsigned char nonce[16];uint64_t flags;
};
/* All functions return 0 or positive errno. No cancel/rearm API exists.
 * One arm attempt per process; config values copied before fork (opaque callback context is caller-owned).
 * On failure after fork, handle.pid remains owned/live until deadline/reap.
 * Caller must not load policy on failure and must not retry in the same boot.
 * Callback runs only in the child, must be fork-safe and production nonreturning.
 */
int br_wd_arm(const struct br_wd_config *,struct br_wd_handle *);
int br_wd_health(const struct br_wd_handle *); /* Pre-policy only; does not reap. */
uint64_t br_wd_now_ns(void);
void br_wd_normal_restart(void *,enum br_wd_reason,int); /* Optional fixed production callback; NEVER used by local tests. */
#endif
