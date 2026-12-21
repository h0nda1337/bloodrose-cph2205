/* SPDX-License-Identifier: BSD-2-Clause OR GPL-2.0-only */
#ifndef BLOODROSE_PHASE_RECORD_H
#define BLOODROSE_PHASE_RECORD_H
#include <linux/types.h>

/* The #18 decimal snapshot is at most 2692 bytes. A second, explicit
 * pread fits in the same 4 KiB attribute. All fields are little endian. */
#if __BYTE_ORDER__ != __ORDER_LITTLE_ENDIAN__
#error The BloodRose diagnostic requires a little-endian target
#endif
#define BR_PHASE_OFFSET 3072
#define BR_PHASE_MAX 128
#define BR_PHASE_MAGIC 0x31504242U
struct br_phase_report {
	__u32 magic;
	__u32 count;
	__u64 last_completion;
	__u32 low[BR_PHASE_MAX];
	__u16 high[BR_PHASE_MAX];
	__u8 clips[BR_PHASE_MAX];
};
#endif
