// SPDX-License-Identifier: GPL-2.0-only
/* Test the exact br_sequence.h built into the PowerVR driver. No kernel IO. */
#include <assert.h>
#include <errno.h>
#include <stdbool.h>
#include <stdio.h>
#include "br_sequence.h"

struct fake {
	int active, up_bad, down_bad, status;
	unsigned up, down, checks;
};
static int activate(void *arg, enum br_stage step)
{
	struct fake *f = arg;
	assert((int)step == f->active);
	assert(f->active < BR_COUNT);
	f->up++;
	if (f->up_bad == (int)step)
		return -EIO;
	f->active++;
	return 0;
}
static int deactivate(void *arg, enum br_stage step)
{
	struct fake *f = arg;
	assert((int)step == f->active - 1);
	assert(f->active > 0);
	f->down++;
	if (f->down_bad == (int)step)
		return -EACCES;
	f->active--;
	return 0;
}
static int check(void *arg)
{
	struct fake *f = arg;
	assert(f->active == BR_COUNT);
	f->checks++;
	return f->status;
}
static struct br_sequence setup(struct fake *f)
{
	*f = (struct fake){.up_bad = -1, .down_bad = -1};
	return (struct br_sequence){
		.ctx = f, .up = activate, .down = deactivate, .ready = check
	};
}
int main(void)
{
	struct fake f;
	struct br_sequence seq = setup(&f);
	int n = 0, retries = 0;

	assert(BR_COUNT == 8 && BR_SRAM == 0 && BR_GPU == 1 && BR_MUX == 2);
	assert(BR_ASYNC == 3 && BR_MFG == 4 && BR_CORE0 == 5 && BR_CORE1 == 6);
	assert(BR_BG3D == 7);
	assert(!br_sequence_stop(&seq) && !f.down);
	for (int i = 0; i < 1000; ++i) {
		assert(!br_sequence_start(&seq));
		assert(!br_sequence_start(&seq));
		assert(seq.active == BR_COUNT && f.active == BR_COUNT);
		assert(!br_sequence_stop(&seq));
		assert(!br_sequence_stop(&seq));
		assert(!f.active && !seq.active);
	}
	assert(f.up == 1000 * BR_COUNT && f.up == f.down && f.checks == 2000);
	for (int step = 0; step <= BR_COUNT; ++step) {
		for (int bad = -1; bad < step; ++bad) {
			seq = setup(&f);
			f.up_bad = step;
			f.down_bad = bad;
			f.status = step == BR_COUNT ? -ERANGE : 0;
			int err = br_sequence_start(&seq);
			assert(err == (bad >= 0 ? -EACCES : f.status ? -ERANGE : -EIO));
			assert(f.active == bad + 1 && (int)seq.active == f.active);
			assert((int)f.down == step - (bad < 0 ? 0 : bad));
			if (f.active) {
				unsigned before = f.up;
				assert(br_sequence_start(&seq) == -EBUSY);
				assert(f.up == before);
				f.down_bad = -1;
				assert(!br_sequence_stop(&seq));
				++retries;
			}
			assert(!f.active && !seq.active);
			f.up_bad = -1;
			f.status = 0;
			assert(!br_sequence_start(&seq));
			assert(!br_sequence_stop(&seq));
			++n;
		}
	}
	for (int bad = 0; bad < BR_COUNT; ++bad) {
		seq = setup(&f);
		assert(!br_sequence_start(&seq));
		f.down_bad = bad;
		assert(br_sequence_stop(&seq) == -EACCES);
		assert((int)seq.active == bad + 1 && (int)seq.active == f.active);
		assert(br_sequence_start(&seq) == -EBUSY);
		f.down_bad = -1;
		assert(!br_sequence_stop(&seq) && !f.active);
		++n;
	}
	seq = setup(&f);
	assert(!br_sequence_start(&seq));
	f.status = -ERANGE;
	assert(br_sequence_start(&seq) == -ERANGE);
	assert(seq.active == BR_COUNT && f.up == BR_COUNT);
	assert(!br_sequence_stop(&seq));
	printf("{\"stages\":%u,\"cycles\":1000,\"failure_cases\":%d,"
	       "\"restart_after_rollback_error\":%d,\"rechecked_rate\":true}\n",
	       (unsigned)BR_COUNT, n, retries);
	return 0;
}
