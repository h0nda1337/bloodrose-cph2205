/* SPDX-License-Identifier: GPL-2.0-only */
#ifndef BR_LORNE_TRACE_H
#define BR_LORNE_TRACE_H
/* Numeric progress only. No firmware data, addresses or user input. */
enum br_mark {
	BR_PRE, BR_DMA, BR_IRQ, BR_FW, BR_SH, BR_BOARD, BR_CHECK,
	BR_CREATED, BR_SYNC, BR_LOAD, BR_REGISTER, BR_START, BR_STARTED,
	BR_INITIALISE, BR_FIRST_ERROR, BR_POWER_ERR, BR_POWER_STEP,
	BR_POWER_FAULT, BR_POWER_UNCERTAIN, BR_COUNT_MARKS
};
void br_trace(enum br_mark mark, int val);
#endif
