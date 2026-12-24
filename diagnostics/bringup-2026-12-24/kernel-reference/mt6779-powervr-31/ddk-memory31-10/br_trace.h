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
enum br_op {
	BR_OP_PMR,
	BR_OP_LOCKED,
	BR_OP_MAP,
	BR_OP_RESERVE,
	BR_OP_PAGES,
	BR_OP_IMPORT,
	BR_OP_EXPORT,
	BR_OP_CONTEXT,
	BR_OP_TA3D,
	BR_OP_TQ,
	BR_OP_XRSV,
	BR_OP_XMAP,
	BR_OP_RSV2,
	BR_OP_MAP2,
	BR_OP_COUNT
};
void br_complete_op(enum br_op op, int result);
void br_service(unsigned int group, unsigned int command, unsigned int status, int transient);
void br_cpu_result(int status);
void br_dispatch(unsigned int group, unsigned int command,
		 unsigned int input, unsigned int output, int status);
#endif
