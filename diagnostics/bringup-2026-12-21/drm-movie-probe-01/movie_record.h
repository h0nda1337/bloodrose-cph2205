/* SPDX-License-Identifier: BSD-2-Clause OR GPL-2.0-only */
#ifndef BLOODROSE_MOVIE_RECORD_H
#define BLOODROSE_MOVIE_RECORD_H
#include <linux/types.h>

#define BR_MOVIE_OFFSET 2816
#define BR_MOVIE_MAX 128
#define BR_MOVIE_MAGIC 0x314d5242U
struct br_movie_report {
	__u32 magic;
	__u32 count;
	__u64 last_completion;
	/* 0 unknown, 1..102 sorted content table, 103 all sampled RGB black. */
	__u8 tags[BR_MOVIE_MAX];
};
#endif
