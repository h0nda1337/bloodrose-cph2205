/* SPDX-License-Identifier: BSD-2-Clause */
/* The upper limit applies exclusively to the finite diagnostic, never to Android.
 * Keep the original period for counting touches, wait for B if not yet latched.
 * Permission checks and the kernel input record are identical to br_input_send. */
#define BR_SCREEN_REPORT_NS UINT64_C(360000000000)
static int br_screen_sampled(void)
{
    uint32_t before[5], after[5], words[BR_INPUT_WORDS];
    if (brcad.usb < 0 || !br_cpu_permitted(before))
        return 0;
    ssize_t n = pread(brcad.attr, words, sizeof(words), BR_INPUT_OFFSET);
    return br_cpu_permitted(after) && !memcmp(before, after, sizeof(before)) &&
           n == (ssize_t)sizeof(words) && words[0] == BR_INPUT_MAGIC &&
           (words[2] >> 28) == 8;
}

static int br_screen_finish(int final, uint64_t now)
{
    if (final || now < brcad.barrier) return 1;
    uint64_t elapsed = now - brcad.barrier;
    return elapsed >= BR_SCREEN_REPORT_NS ||
           (elapsed >= BR_TCH_AFTER_NS && br_screen_sampled());
}
