/* SPDX-License-Identifier: GPL-2.0-only */
/* Inserted before br_cadence_copied in the private diagnostic build. */
#include <linux/fs.h>
#include <linux/mm.h>
#include "phase_record.h"

static_assert(BR_PHASE_MAX == BR_CADENCE_CAP);
static_assert(BR_PHASE_OFFSET + sizeof(struct br_phase_report) <= PAGE_SIZE);
static_assert(BR_PHASE_OFFSET >= 4 + BR_PHASE_MAX * 21);

struct br_phase_update {
	u64 first_ns;
	u64 last_ns;
	u64 total_ns;
	unsigned int clips;
	bool invalid;
};
static struct br_phase_report br_phases;

/* The observer only needs a bounded sum, including multi-rectangle updates. */
static void br_phase_clip(struct br_phase_update *update, u64 start, u64 end, int result)
{
	if (!update->clips)
		update->first_ns = start;
	if (result || !start || start < update->last_ns || end <= start ||
	    update->clips == 255 || end - start >= (1ULL << 48) - update->total_ns) {
		update->invalid = true;
		return;
	}
	update->last_ns = end;
	update->total_ns += end - start;
	update->clips++;
}

/* Called under the same spinlock as #18's completion timestamp. A zero
 * clip count is a gap, never evidence for a zero-cost copy. */
static void br_phase_publish(const struct br_phase_update *update, unsigned int index,
			     u64 completion)
{
	br_phases.magic = BR_PHASE_MAGIC;
	br_phases.count = index + 1;
	if (!update->invalid && update->clips && update->first_ns >= br_phases.last_completion &&
	    completion >= update->last_ns) {
		br_phases.low[index] = (u32)update->total_ns;
		br_phases.high[index] = (u16)(update->total_ns >> 32);
		br_phases.clips[index] = update->clips;
	}
	br_phases.last_completion = completion;
}
