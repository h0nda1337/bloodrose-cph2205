/* SPDX-License-Identifier: GPL-2.0-only */
#ifndef BLOODROSE_FT3518_INPUT_H
#define BLOODROSE_FT3518_INPUT_H

#include "../cph2205-ft3518-frame-01/ft3518_frame.h"

struct input_dev;

struct ft3518_input {
	struct input_dev *dev;
	__u16 active;
};

/* Use a zero-initialized state and an allocated, unregistered input device. */
int ft3518_input_setup(struct ft3518_input *state, struct input_dev *dev);

/* The caller serializes report/release operations for this input device. */
int ft3518_input_report(struct ft3518_input *state, const __u8 *report, size_t length);
void ft3518_input_release_all(struct ft3518_input *state);

#endif
