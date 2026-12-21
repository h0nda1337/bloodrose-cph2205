/* SPDX-License-Identifier: GPL-2.0-only */
#include <linux/cpumask.h>
#include <linux/sched/stat.h>
#include <linux/smp.h>

static_assert(NR_CPUS <= 32 && BITS_PER_LONG >= 32);
static_assert(BR_CPU_MAX == BR_CADENCE_CAP && BR_CPU_OFFSET == PAGE_SIZE);
static_assert(sizeof(struct br_cpu_row) == 24);
static_assert(sizeof(struct br_cpu_report) == 3088);
static struct br_cpu_report br_cpu;

/* Outside br_cadence_lock and outside the timed pixel path. nr_running()
 * sums the online run queues. Its result is an instantaneous estimate,
 * not an atomic cross-CPU snapshot or a worker count for any process. */
static void br_cpu_sample(struct br_cpu_row *row)
{
	u64 end;
	unsigned int cpu, limit;
	u32 before, after;

	cpu = get_cpu();
	row->start_ns = ktime_get_ns();
	limit = nr_cpu_ids;
	before = (u32)READ_ONCE(cpumask_bits(cpu_online_mask)[0]);
	row->runnable = nr_running();
	after = (u32)READ_ONCE(cpumask_bits(cpu_online_mask)[0]);
	end = ktime_get_ns();
	put_cpu();

	row->online = before;
	row->core = (__u8)cpu;
	if (before != after)
		row->issues |= BR_CPU_HOTPLUG;
	if (!limit || limit > NR_CPUS || cpu >= limit ||
	    !(before & (1U << cpu)) || ((u64)before >> limit))
		row->issues |= BR_CPU_TOPOLOGY;
	if (!row->runnable)
		row->issues |= BR_CPU_EMPTY;
	if (!row->start_ns || end <= row->start_ns || end - row->start_ns > 0xffffffffULL)
		row->issues |= BR_CPU_CLOCK;
	else
		row->span_ns = (__u32)(end - row->start_ns);
}

/* Caller holds the cadence lock and has checked both owner and capacity. */
static void br_cpu_publish(struct br_cpu_row *row, unsigned int index, u64 completion)
{
	if (row->start_ns < br_cpu.last_completion || row->start_ns > completion ||
	    row->span_ns > completion - row->start_ns)
		row->issues |= BR_CPU_OVERLAP;
	br_cpu.rows[index] = *row;
	br_cpu.magic = BR_CPU_MAGIC;
	br_cpu.count = index + 1;
	br_cpu.last_completion = completion;
}
