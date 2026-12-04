/* SPDX-License-Identifier: GPL-2.0-only */
#ifndef BLOODROSE_FT3518_FRAME_H
#define BLOODROSE_FT3518_FRAME_H

#include <linux/types.h>
#ifndef __KERNEL__
#include <stddef.h>
#endif

#define FT3518_SLOT_COUNT 10U
#define FT3518_SLOT_MASK ((1U << FT3518_SLOT_COUNT) - 1U)
#define FT3518_PREFIX_BYTES 15U
#define FT3518_FRAME_BYTES 62U
#define FT3518_X4_WIDTH 4320U
#define FT3518_X4_HEIGHT 9600U

enum ft3518_frame_result {
	FT3518_FRAME_TOUCH = 0,
	FT3518_FRAME_IDLE,
	FT3518_FRAME_RESET,
};

enum ft3518_wire_event {
	FT3518_DOWN = 0,
	FT3518_UP = 1,
	FT3518_CONTACT = 2,
};

struct ft3518_point {
	__u16 x;
	__u16 y;
	__u8 event;
	__u8 pressure;
	__u8 major;
};

struct ft3518_frame {
	struct ft3518_point slots[FT3518_SLOT_COUNT];
	__u16 present;
	__u16 active;
	__u16 pressed;
	__u16 released;
	__u8 irq_type;
	__u8 reported_count;
};

/*
 * Decode one assembled FT3518 normal-touch report for the CPH2205 x4 profile.
 * Slot data is valid only for bits in present; position is meaningful for active.
 * The caller updates its active mask only on FT3518_FRAME_TOUCH. Idle, reset and
 * negative errno returns leave *out untouched. Supply the actual valid length.
 */
int ft3518_decode_x4(const __u8 *report, size_t length, __u16 previous_active,
		     struct ft3518_frame *out);

#endif
