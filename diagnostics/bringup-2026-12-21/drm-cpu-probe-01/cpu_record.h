/* SPDX-License-Identifier: BSD-2-Clause OR GPL-2.0-only */
#ifndef BLOODROSE_CPU_RECORD_H
#define BLOODROSE_CPU_RECORD_H
#include <linux/types.h>

/* Little endian. One whole snapshot on the second 4 KiB page. */
#define BR_CPU_MAGIC  0x31504342U
#define BR_CPU_OFFSET 4096
#define BR_CPU_MAX    128
#define BR_CPU_HOTPLUG  1U
#define BR_CPU_TOPOLOGY 2U
#define BR_CPU_EMPTY    4U
#define BR_CPU_CLOCK    8U
#define BR_CPU_OVERLAP 16U

struct br_cpu_row {
	__u64 start_ns;
	__u32 online;
	__u32 runnable;
	__u32 span_ns;
	__u8 core;
	__u8 issues;
	__u16 reserved;
};

struct br_cpu_report {
	__u32 magic;
	__u32 count;
	__u64 last_completion;
	struct br_cpu_row rows[BR_CPU_MAX];
};
#endif
