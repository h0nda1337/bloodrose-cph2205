// SPDX-License-Identifier: GPL-2.0-only
#include <linux/errno.h>
#include <linux/input.h>
#include <linux/input/mt.h>

#include "ft3518_input.h"

int ft3518_input_setup(struct ft3518_input *state, struct input_dev *dev)
{
	int ret;

	if (!state || !dev)
		return -EINVAL;
	if (state->dev || dev->mt)
		return -EBUSY;

	input_alloc_absinfo(dev);
	if (!dev->absinfo)
		return -ENOMEM;
	input_set_abs_params(dev, ABS_MT_POSITION_X, 0, FT3518_X4_WIDTH - 1, 0, 0);
	input_set_abs_params(dev, ABS_MT_POSITION_Y, 0, FT3518_X4_HEIGHT - 1, 0, 0);
	input_set_abs_params(dev, ABS_MT_TOUCH_MAJOR, 0, 255, 0, 0);

	ret = input_mt_init_slots(dev, FT3518_SLOT_COUNT, INPUT_MT_DIRECT);
	if (ret)
		return ret;
	state->dev = dev;
	state->active = 0;
	return 0;
}

static void ft3518_input_emit(struct ft3518_input *state, const struct ft3518_frame *frame)
{
	struct input_dev *dev = state->dev;

	for (unsigned int slot = 0; slot < FT3518_SLOT_COUNT; slot++) {
		unsigned int bit = 1U << slot;
		const struct ft3518_point *point = &frame->slots[slot];

		if (!(bit & (frame->active | frame->released)))
			continue;
		input_mt_slot(dev, (int)slot);
		if (!(bit & frame->active)) {
			input_mt_report_slot_state(dev, MT_TOOL_FINGER, false);
			continue;
		}
		input_mt_report_slot_state(dev, MT_TOOL_FINGER, true);
		input_report_abs(dev, ABS_MT_POSITION_X, point->x);
		input_report_abs(dev, ABS_MT_POSITION_Y, point->y);
		input_report_abs(dev, ABS_MT_TOUCH_MAJOR, point->major);
	}
	/* On INPUT_MT_DIRECT, the MT core emits aggregate BTN_TOUCH here. */
	input_mt_sync_frame(dev);
	input_sync(dev);
	state->active = frame->active;
}

int ft3518_input_report(struct ft3518_input *state, const __u8 *report, size_t length)
{
	struct ft3518_frame frame;
	int ret;

	if (!state || !state->dev)
		return -EINVAL;
	ret = ft3518_decode_x4(report, length, state->active, &frame);
	if (ret == FT3518_FRAME_TOUCH)
		ft3518_input_emit(state, &frame);
	return ret;
}

void ft3518_input_release_all(struct ft3518_input *state)
{
	struct ft3518_frame release = { 0 };

	if (!state || !state->dev || !state->active)
		return;
	release.released = state->active;
	ft3518_input_emit(state, &release);
}
