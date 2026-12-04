// SPDX-License-Identifier: GPL-2.0-only
/* Report layout derived from the FT3518 driver, Copyright (C) 2018-2020 Oplus. */
#include <linux/errno.h>

#include "ft3518_frame.h"

enum {
	REPORT_HEADER_BYTES = 2,
	CONTACT_BYTES = 6,
	SHORT_MARKER_INDEX = FT3518_PREFIX_BYTES - 1,
	SHORT_RECORDS = (SHORT_MARKER_INDEX - REPORT_HEADER_BYTES) / CONTACT_BYTES,
};

int ft3518_decode_x4(const __u8 *report, size_t length, __u16 previous_active,
		     struct ft3518_frame *out)
{
	struct ft3518_frame next = { 0 };
	unsigned int records = FT3518_SLOT_COUNT;

	if (!report || !out || (previous_active & ~FT3518_SLOT_MASK))
		return -EINVAL;
	if (length != FT3518_PREFIX_BYTES && length != FT3518_FRAME_BYTES)
		return -EMSGSIZE;

	if (report[0] == 0xff && report[2] == 0xff) {
		if (report[1] == 0)
			return FT3518_FRAME_IDLE;
		if (report[1] == 0xff)
			return FT3518_FRAME_RESET;
	}

	if (report[SHORT_MARKER_INDEX] == 0xff) {
		size_t i;

		/* Stock leaves the unread tail of a short report initialized to FF. */
		for (i = FT3518_PREFIX_BYTES; i < length; i++)
			if (report[i] != 0xff)
				return -EPROTO;
		records = SHORT_RECORDS;
	} else if (length != FT3518_FRAME_BYTES) {
		return -EMSGSIZE;
	}

	next.irq_type = report[0];
	next.reported_count = report[1];
	if (next.reported_count > FT3518_SLOT_COUNT)
		return -EPROTO;

	for (unsigned int index = 0; index < records; index++) {
		const __u8 *record = report + REPORT_HEADER_BYTES + CONTACT_BYTES * index;
		unsigned int slot = record[2] >> 4;
		struct ft3518_point *point;
		__u16 bit;

		if (slot >= FT3518_SLOT_COUNT)
			break;
		bit = (__u16)(1U << slot);
		if (next.present & bit)
			return -EPROTO;
		point = &next.slots[slot];
		point->event = record[0] >> 6;
		if (point->event > FT3518_CONTACT)
			return -EPROTO;
		next.present |= bit;

		/* The two coordinate fractions share the high nibble of byte 4. */
		point->x = (__u16)(4U * (((record[0] & 15U) << 8) | record[1]) +
				   (record[4] >> 6));
		point->y = (__u16)(4U * (((record[2] & 15U) << 8) | record[3]) +
				   ((record[4] >> 4) & 3U));
		point->pressure = record[4] & 15U;
		point->major = record[5];
		if (point->event == FT3518_UP)
			continue;
		if (point->x >= FT3518_X4_WIDTH || point->y >= FT3518_X4_HEIGHT)
			return -ERANGE;
		next.active |= bit;
	}

	if (!next.present || (!next.reported_count && next.active))
		return -EPROTO;
	next.pressed = next.active & (__u16)~previous_active;
	next.released = previous_active & (__u16)~next.active;
	*out = next;
	return FT3518_FRAME_TOUCH;
}
