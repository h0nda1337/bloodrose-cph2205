/* SPDX-License-Identifier: BSD-2-Clause */
#ifndef BLOODROSE_POLICY_TRANSITION_H
#define BLOODROSE_POLICY_TRANSITION_H

#include <stddef.h>
#include <stdint.h>

#define BR_SIMPLEDRM_POLICY_SHA "422f6d1ed289a803c608a037f36e677955133d1c8aea41143a6a69afdf6dc403"
#define BR_SIMPLEDRM_POLICY_BYTES 1223222U

struct br_self_pin {
    uint64_t bytes;
    char sha256[65];
};

struct br_transition_result {
    const char *stage;
    int policy_write_attempted;
    int preparer_verified;
};

extern const char *const br_second_stage_argv[];
extern const char *const br_second_stage_env[];

int br_policy_payload_read(int fd, unsigned char *data, size_t size);
int br_bind_running_init(const char *staged_root, const struct br_self_pin *verified_manifest);
int br_run_preparer_dispatch(int argc, char *const argv[]);
int br_load_policy_and_prepare(const struct br_self_pin *verified_manifest, int64_t deadline,
                               struct br_transition_result *result);

#endif
