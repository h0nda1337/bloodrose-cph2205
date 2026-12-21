/* SPDX-License-Identifier: BSD-2-Clause */
#define BR_INPUT_OFFSET 2784
#define BR_INPUT_WORDS 8
#define BR_INPUT_MAGIC UINT32_C(0x42524931)
_Static_assert(BR_TCH_OFFSET + 64 <= BR_INPUT_OFFSET &&
               BR_INPUT_OFFSET + BR_INPUT_WORDS * 4 <= BR_MOVIE_OFFSET, "Input report sizing");

static void br_input_send(uint64_t deadline)
{
    uint32_t before[5], after[5], words[BR_INPUT_WORDS];
    char line[128] = "BRINPUT/1";
    size_t pos = sizeof("BRINPUT/1") - 1;
    if (brcad.usb < 0 || brcad_now() >= deadline || !br_cpu_permitted(before))
        return;
    ssize_t n = pread(brcad.attr, words, sizeof(words), BR_INPUT_OFFSET);
    if (!br_cpu_permitted(after) || memcmp(before, after, sizeof(before)))
        return;
    if (n != (ssize_t)sizeof(words) || words[0] != BR_INPUT_MAGIC ||
        words[3] > 511 || words[1] & 0x70000000u || words[2] & 0x70000000u ||
        (words[1] && !(words[1] & 0x80000000u)) || (words[2] && !(words[2] & 0x80000000u))) {
        (void)brcad_send_until("BRINPUT/1 unavailable\n", deadline);
        return;
    }
    for (unsigned i = 0; i < BR_INPUT_WORDS; ++i) {
        int nbytes = snprintf(line + pos, sizeof(line) - pos, " %" PRIu32, words[i]);
        if (nbytes <= 0 || pos + (size_t)nbytes + 2 > sizeof(line)) return;
        pos += (size_t)nbytes;
    }
    line[pos++] = '\n';
    line[pos] = 0;
    (void)brcad_send_until(line, deadline);
}
