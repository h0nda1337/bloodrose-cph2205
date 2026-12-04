// SPDX-License-Identifier: GPL-2.0-only
#undef NDEBUG
#include <assert.h>
#include <linux/errno.h>
#include <stdio.h>
#include <string.h>

#include "ft3518_frame.h"

/* Synthetic byte vectors based on Oplus fts_get_touch_points, not hardware captures. */
static const __u8 down[FT3518_PREFIX_BYTES] = {
	0x12, 0x01, 0x03, 0x29, 0x76, 0xd9, 0xcb, 0x35,
	0xff, 0xff, 0xff, 0xff, 0xff, 0xff, 0xff,
};
static const __u8 move[FT3518_PREFIX_BYTES] = {
	0x12, 0x01, 0x84, 0x37, 0x79, 0x5f, 0xff, 0xff,
	0xff, 0xff, 0xff, 0xff, 0xff, 0xff, 0xff,
};
static const __u8 up[FT3518_PREFIX_BYTES] = {
	0x12, 0x00, 0x4f, 0xff, 0x7f, 0xff, 0xf0, 0x10,
	0xff, 0xff, 0xff, 0xff, 0xff, 0xff, 0xff,
};
static const __u8 mixed_records[] = {
	0x0f, 0x02,
	0x80, 0x01, 0x20, 0x02, 0x53, 0x1e,
	0x40, 0x02, 0x70, 0x03, 0x21, 0x00,
	0x01, 0x02, 0x91, 0x02, 0xa4, 0x27,
};

#define SLOT(i) ((__u16)(1U << (i)))

static unsigned int cases;

static void reject_unchanged(const __u8 *data, size_t len, __u16 previous, int expected)
{
	struct ft3518_frame out, before;

	memset(&before, 0xa5, sizeof(before));
	memcpy(&out, &before, sizeof(out));
	assert(ft3518_decode_x4(data, len, previous, &out) == expected);
	assert(memcmp(&before, &out, sizeof(out)) == 0);
	cases++;
}

static void verify_slot_cycle(void)
{
	struct ft3518_frame out;
	__u8 padded[FT3518_FRAME_BYTES];

	assert(ft3518_decode_x4(down, sizeof(down), SLOT(3), &out) == FT3518_FRAME_TOUCH);
	assert(out.present == SLOT(7) && out.active == SLOT(7));
	assert(out.pressed == SLOT(7) && out.released == SLOT(3));
	assert(out.reported_count == 1 && out.irq_type == 0x12);
	assert(out.slots[7].event == FT3518_DOWN && out.slots[7].x == 3239 && out.slots[7].y == 7012);
	assert(out.slots[7].pressure == 11 && out.slots[7].major == 0x35);
	cases++;

	assert(ft3518_decode_x4(move, sizeof(move), out.active, &out) == FT3518_FRAME_TOUCH);
	assert(out.present == SLOT(7) && out.active == SLOT(7) && !out.pressed && !out.released);
	assert(out.slots[7].event == FT3518_CONTACT && out.slots[7].x == 4319 && out.slots[7].y == 9599);
	assert(out.slots[7].pressure == 15 && out.slots[7].major == 255);
	cases++;

	assert(ft3518_decode_x4(up, sizeof(up), out.active, &out) == FT3518_FRAME_TOUCH);
	assert(out.present == SLOT(7) && !out.active && !out.pressed && out.released == SLOT(7));
	assert(out.slots[7].event == FT3518_UP && out.slots[7].x == 16383 && out.slots[7].y == 16383);
	cases++;

	memset(padded, 0xff, sizeof(padded));
	memcpy(padded, down, sizeof(down));
	assert(ft3518_decode_x4(padded, sizeof(padded), 0, &out) == FT3518_FRAME_TOUCH);
	assert(out.pressed == SLOT(7) && out.active == SLOT(7) && out.slots[7].x == 3239);
	cases++;

	memcpy(padded, mixed_records, FT3518_PREFIX_BYTES - 1);
	padded[8] = 0x80;
	padded[14] = 0xff;
	assert(ft3518_decode_x4(padded, FT3518_PREFIX_BYTES, SLOT(2), &out) == FT3518_FRAME_TOUCH);
	assert(out.present == (SLOT(2) | SLOT(7)) && out.active == (SLOT(2) | SLOT(7)));
	assert(out.pressed == SLOT(7) && !out.released);
	cases++;
}

static void verify_full_packet(void)
{
	struct ft3518_frame out;
	__u8 full[FT3518_FRAME_BYTES];

	memset(full, 0xff, sizeof(full));
	memcpy(full, mixed_records, sizeof(mixed_records));
	assert(ft3518_decode_x4(full, sizeof(full), SLOT(2) | SLOT(5) | SLOT(7), &out) == FT3518_FRAME_TOUCH);
	assert(out.present == (SLOT(2) | SLOT(7) | SLOT(9)) && out.active == (SLOT(2) | SLOT(9)));
	assert(out.pressed == SLOT(9) && out.released == (SLOT(5) | SLOT(7)));
	assert(out.slots[2].event == FT3518_CONTACT && out.slots[2].x == 5 && out.slots[2].y == 9);
	assert(out.slots[9].event == FT3518_DOWN && out.slots[9].x == 1034 && out.slots[9].y == 1034);
	cases++;

	/* Header count is preserved independently of the active mask. */
	full[1] = 1;
	full[22] = 0xb0; /* Stock considers any ID >= 10 a terminator. */
	full[26] = 0xc0;
	full[28] = 0x00; /* Reserved event on a valid slot after the terminator is ignored. */
	assert(ft3518_decode_x4(full, sizeof(full), 0, &out) == FT3518_FRAME_TOUCH);
	assert(out.reported_count == 1 && out.active == (SLOT(2) | SLOT(9)));
	cases++;

	memset(full, 0, sizeof(full));
	full[1] = FT3518_SLOT_COUNT;
	for (unsigned int slot = 0; slot < FT3518_SLOT_COUNT; slot++)
		full[4 + 6 * slot] = (__u8)(16U * slot);
	assert(ft3518_decode_x4(full, sizeof(full), 0, &out) == FT3518_FRAME_TOUCH);
	assert(out.present == FT3518_SLOT_MASK && out.active == FT3518_SLOT_MASK);
	assert(out.pressed == FT3518_SLOT_MASK && !out.released);
	cases++;
}

static void verify_fail_closed(void)
{
	__u8 report[FT3518_FRAME_BYTES + 1];

	assert(ft3518_decode_x4(down, sizeof(down), 0, NULL) == -EINVAL);
	cases++;
	reject_unchanged(NULL, sizeof(down), 0, -EINVAL);
	reject_unchanged(down, sizeof(down), SLOT(10), -EINVAL);
	reject_unchanged(down, 0, 0, -EMSGSIZE);
	reject_unchanged(down, sizeof(down) - 1, 0, -EMSGSIZE);
	reject_unchanged(down, (size_t)-1, 0, -EMSGSIZE);

	memset(report, 0xff, sizeof(report));
	memcpy(report, mixed_records, sizeof(mixed_records));
	reject_unchanged(report, FT3518_PREFIX_BYTES, SLOT(2), -EMSGSIZE);
	reject_unchanged(report, FT3518_FRAME_BYTES - 1, SLOT(2), -EMSGSIZE);
	reject_unchanged(report, sizeof(report), SLOT(2), -EMSGSIZE);
	report[16] = 0x21; /* Repeat slot 2 late in the packet. */
	reject_unchanged(report, FT3518_FRAME_BYTES, SLOT(2), -EPROTO);
	report[16] = 0x91;
	report[14] = 0xc1;
	reject_unchanged(report, FT3518_FRAME_BYTES, SLOT(2), -EPROTO);

	memset(report, 0xff, sizeof(report));
	memcpy(report, down, sizeof(down));
	report[61] = 0;
	reject_unchanged(report, FT3518_FRAME_BYTES, SLOT(2), -EPROTO);
	report[1] = 0;
	reject_unchanged(report, FT3518_PREFIX_BYTES, SLOT(2), -EPROTO);
	report[1] = 11;
	reject_unchanged(report, FT3518_PREFIX_BYTES, SLOT(2), -EPROTO);
	report[1] = 1;
	report[4] = 0xf6;
	reject_unchanged(report, FT3518_PREFIX_BYTES, SLOT(2), -EPROTO);

	memcpy(report, move, sizeof(move));
	report[3] = 0x38;
	report[6] = 0x30;
	reject_unchanged(report, FT3518_PREFIX_BYTES, SLOT(7), -ERANGE);
	memcpy(report, move, sizeof(move));
	report[5] = 0x60;
	report[6] = 0xc0;
	reject_unchanged(report, FT3518_PREFIX_BYTES, SLOT(7), -ERANGE);

	memset(report, 0xff, sizeof(report));
	report[1] = 0;
	reject_unchanged(report, FT3518_PREFIX_BYTES, SLOT(7), FT3518_FRAME_IDLE);
	report[1] = 0xff;
	reject_unchanged(report, FT3518_FRAME_BYTES, SLOT(7), FT3518_FRAME_RESET);
}

int main(void)
{
	verify_slot_cycle();
	verify_full_packet();
	verify_fail_closed();
	printf("{\"result\":\"passed\",\"fixtures\":%u,\"hardware_operations\":false}\n", cases);
	return 0;
}
