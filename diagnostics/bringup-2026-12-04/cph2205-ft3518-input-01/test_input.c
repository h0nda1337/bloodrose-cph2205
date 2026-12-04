// SPDX-License-Identifier: GPL-2.0-only
#undef NDEBUG
#include <assert.h>
#include <linux/errno.h>
#include <linux/input.h>
#include <linux/input/mt.h>
#include <stdio.h>
#include <string.h>

#include "ft3518_input.h"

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
static const __u8 mixed[] = {
	0x0f, 0x02,
	0x80, 0x01, 0x20, 0x02, 0x53, 0x1e,
	0x40, 0x02, 0x70, 0x03, 0x21, 0x00,
	0x01, 0x02, 0x91, 0x02, 0xa4, 0x27,
};

void input_alloc_absinfo(struct input_dev *dev)
{
	if (!dev->fail_absinfo)
		dev->absinfo = dev->axes;
}

void input_set_abs_params(struct input_dev *dev, unsigned int axis, int min, int max, int fuzz, int flat)
{
	assert(dev->absinfo && axis < ABS_CNT && min == 0 && fuzz == 0 && flat == 0);
	dev->axes[axis].minimum = min;
	dev->axes[axis].maximum = max;
}

int input_mt_init_slots(struct input_dev *dev, unsigned int num_slots, unsigned int flags)
{
	assert(!dev->mt && num_slots == 10 && flags == INPUT_MT_DIRECT);
	assert(dev->axes[ABS_MT_POSITION_X].maximum == 4319);
	assert(dev->axes[ABS_MT_POSITION_Y].maximum == 9599);
	assert(dev->axes[ABS_MT_TOUCH_MAJOR].maximum == 255);
	if (dev->fail_slots)
		return -ENOMEM;
	dev->slots_info = (struct input_mt){ .num_slots = num_slots, .flags = flags };
	dev->mt = &dev->slots_info;
	dev->axes[ABS_MT_SLOT].maximum = (int)num_slots - 1;
	dev->axes[ABS_MT_TRACKING_ID].maximum = 65535;
	for (unsigned int i = 0; i < num_slots; i++)
		dev->tracking[i] = -1;
	return 0;
}

void input_mt_slot(struct input_dev *dev, int slot)
{
	assert(dev->mt && !dev->frame_ready && slot >= 0 && (unsigned int)slot < dev->mt->num_slots);
	dev->slot = (unsigned int)slot;
	dev->slot_prepared = true;
	dev->events++;
}

bool input_mt_report_slot_state(struct input_dev *dev, unsigned int tool_type, bool active)
{
	assert(dev->slot_prepared && tool_type == MT_TOOL_FINGER && !dev->frame_ready);
	if (!active)
		dev->tracking[dev->slot] = -1;
	else if (dev->tracking[dev->slot] < 0)
		dev->tracking[dev->slot] = (int)dev->next_id++;
	dev->events++;
	return active;
}

void input_report_abs(struct input_dev *dev, unsigned int axis, int value)
{
	assert(dev->slot_prepared && dev->tracking[dev->slot] >= 0 && !dev->frame_ready);
	assert(value >= 0 && value <= dev->axes[axis].maximum);
	switch (axis) {
	case ABS_MT_POSITION_X: dev->x[dev->slot] = value; break;
	case ABS_MT_POSITION_Y: dev->y[dev->slot] = value; break;
	case ABS_MT_TOUCH_MAJOR: dev->major[dev->slot] = value; break;
	default: assert(false);
	}
	dev->events++;
}

void input_mt_sync_frame(struct input_dev *dev)
{
	assert(dev->mt && !dev->frame_ready);
	dev->btn_touch = false;
	for (unsigned int i = 0; i < dev->mt->num_slots; i++)
		dev->btn_touch |= dev->tracking[i] >= 0;
	dev->slot_prepared = false;
	dev->frame_ready = true;
	dev->events++;
}

void input_sync(struct input_dev *dev)
{
	assert(dev->frame_ready);
	dev->frame_ready = false;
	dev->frames++;
	dev->events++;
}

static void setup_errors(void)
{
	struct input_dev dev = { .fail_absinfo = true };
	struct ft3518_input state = { 0 }, other = { 0 };

	assert(ft3518_input_setup(NULL, &dev) == -EINVAL);
	assert(ft3518_input_setup(&state, NULL) == -EINVAL);
	assert(ft3518_input_report(&state, down, sizeof(down)) == -EINVAL);
	assert(ft3518_input_setup(&state, &dev) == -ENOMEM && !state.dev);
	dev.fail_absinfo = false;
	dev.fail_slots = true;
	assert(ft3518_input_setup(&state, &dev) == -ENOMEM && !state.dev && !dev.mt);
	dev.fail_slots = false;
	assert(ft3518_input_setup(&state, &dev) == 0);
	assert(ft3518_input_setup(&state, &dev) == -EBUSY);
	assert(ft3518_input_setup(&other, &dev) == -EBUSY);
}

static void valid_transitions(void)
{
	struct input_dev dev = { 0 };
	struct ft3518_input state = { 0 };
	__u8 full[FT3518_FRAME_BYTES];

	assert(ft3518_input_setup(&state, &dev) == 0);
	assert(dev.axes[ABS_MT_SLOT].maximum == 9 && dev.axes[ABS_MT_TRACKING_ID].maximum == 65535);
	assert(ft3518_input_report(&state, down, sizeof(down)) == FT3518_FRAME_TOUCH);
	assert(state.active == (1U << 7) && dev.btn_touch && dev.frames == 1);
	int first_tracking = dev.tracking[7];
	assert(first_tracking >= 0 && dev.x[7] == 3239 && dev.y[7] == 7012 && dev.major[7] == 0x35);

	assert(ft3518_input_report(&state, move, sizeof(move)) == FT3518_FRAME_TOUCH);
	assert(dev.tracking[7] == first_tracking && dev.x[7] == 4319 && dev.y[7] == 9599 && dev.frames == 2);

	memset(full, 0xff, sizeof(full));
	memcpy(full, mixed, sizeof(mixed));
	assert(ft3518_input_report(&state, full, sizeof(full)) == FT3518_FRAME_TOUCH);
	assert(dev.tracking[7] == -1 && dev.tracking[2] >= 0 && dev.tracking[9] >= 0 && dev.btn_touch);
	assert(dev.tracking[2] != dev.tracking[9] && state.active == ((1U << 2) | (1U << 9)) && dev.frames == 3);

	assert(ft3518_input_report(&state, down, sizeof(down)) == FT3518_FRAME_TOUCH);
	assert(dev.tracking[2] == -1 && dev.tracking[9] == -1 && dev.tracking[7] > first_tracking);
	assert(dev.btn_touch && dev.frames == 4);
	assert(ft3518_input_report(&state, up, sizeof(up)) == FT3518_FRAME_TOUCH);
	assert(!state.active && dev.tracking[7] == -1 && !dev.btn_touch && dev.frames == 5);
	ft3518_input_release_all(&state);
	assert(dev.frames == 5);
}

static void ignored_and_lifecycle(void)
{
	struct input_dev dev = { 0 }, second_dev = { 0 };
	struct ft3518_input state = { 0 }, second = { 0 };
	__u8 full[FT3518_FRAME_BYTES], control[FT3518_PREFIX_BYTES];

	assert(ft3518_input_setup(&state, &dev) == 0 && ft3518_input_setup(&second, &second_dev) == 0);
	memset(full, 0xff, sizeof(full));
	memcpy(full, mixed, sizeof(mixed));
	assert(ft3518_input_report(&state, full, sizeof(full)) == FT3518_FRAME_TOUCH);
	assert(ft3518_input_report(&second, down, sizeof(down)) == FT3518_FRAME_TOUCH);
	unsigned int events = dev.events;
	assert(ft3518_input_report(&state, full, FT3518_PREFIX_BYTES) == -EMSGSIZE);
	memset(control, 0xff, sizeof(control));
	control[1] = 0;
	assert(ft3518_input_report(&state, control, sizeof(control)) == FT3518_FRAME_IDLE);
	control[1] = 0xff;
	assert(ft3518_input_report(&state, control, sizeof(control)) == FT3518_FRAME_RESET);
	assert(dev.events == events && dev.frames == 1 && dev.btn_touch && state.active == ((1U << 2) | (1U << 9)));
	ft3518_input_release_all(&state);
	assert(!state.active && !dev.btn_touch && dev.frames == 2 && dev.tracking[2] == -1 && dev.tracking[9] == -1);
	assert(second.active == (1U << 7) && second_dev.btn_touch && second_dev.frames == 1);
	ft3518_input_release_all(&state);
	assert(dev.frames == 2);
}

int main(void)
{
	setup_errors();
	valid_transitions();
	ignored_and_lifecycle();
	puts("{\"result\":\"passed\",\"fixture_groups\":3,\"input_backend\":\"mock\",\"hardware_operations\":false}");
	return 0;
}
