/* SPDX-License-Identifier: GPL-2.0-only */
#include <linux/cpu.h>
#include <linux/sched/isolation.h>
#include <linux/workqueue.h>

/* This private, bound queue has no dependencies on DRM or commit workers.
 * devm cleanup runs after simpledrm_remove calls drm_dev_unplug and waits
 * for all drm_dev_enter readers, including any in-flight stripe joins.
 */
static void br_release_stripes(void *data)
{
	destroy_workqueue(data);
}

static void br_prepare_stripes(struct platform_device *pdev, struct simpledrm_device *sdev)
{
	struct workqueue_struct *queue;

	if (num_possible_cpus() < 3)
		return;
	queue = alloc_workqueue("br-stripes", WQ_CPU_INTENSIVE | WQ_MEM_RECLAIM, 0);
	if (!queue)
		return;
	if (devm_add_action_or_reset(&pdev->dev, br_release_stripes, queue))
		return;
	smp_store_release(&sdev->br_stripes, queue);
}

/* One writer for each of the disjoint [0,800), [800,1600), [1600,2400)
 * ranges. The caller supplies the start of a range, with the #20 bounds
 * already verified. The exact #20 inner loop is inserted by the renderer.
 */
static noinline void br_write_stripe(const u64 *line, u64 __iomem *out)
{
	const u64 opaque = 0xff000000ff000000ULL;
	unsigned int x, y;

	/* BR_INSERT_LOOP */
	/* arm64 wmb() is dsb(st). Finish this CPU's WC stores before reporting. */
	wmb();
}

struct br_stripe {
	struct work_struct work;
	const u64 *line;
	u64 __iomem *out;
	bool done;
};

static void br_stripe_worker(struct work_struct *work)
{
	struct br_stripe *job = container_of(work, struct br_stripe, work);

	br_write_stripe(job->line, job->out);
	smp_store_release(&job->done, true);
}

static noinline bool br_parallel_copy(struct simpledrm_device *sdev, const u64 *line,
				      u64 __iomem *out)
{
	struct workqueue_struct *queue = smp_load_acquire(&sdev->br_stripes);
	struct br_stripe jobs[2];
	unsigned int cpu, local, targets[2], found = 0, started = 0, i;
	bool ok = false;

	/* Only a blocking userspace commit. No IRQ work, recursive workers,
	 * reclaim paths or waiting for CPU hotplug to finish.
	 */
	if (!queue || !in_task() || !preemptible() || irqs_disabled() ||
	    current->flags & (PF_KTHREAD | PF_MEMALLOC) || !cpus_read_trylock())
		return false;

	migrate_disable();
	local = smp_processor_id();
	for_each_cpu_and(cpu, cpu_active_mask, current->cpus_ptr) {
		if (cpu != local && cpu_online(cpu) && housekeeping_cpu(cpu, HK_TYPE_WQ))
			targets[found++] = cpu;
		if (found == ARRAY_SIZE(targets))
			break;
	}
	if (found != ARRAY_SIZE(targets))
		goto unpin;
	for (i = 0; i < ARRAY_SIZE(jobs); i++) {
		struct br_stripe *job = &jobs[i];
		unsigned int start = (i + 1) * 800;

		INIT_WORK_ONSTACK(&job->work, br_stripe_worker);
		job->line = line + start * (4320 / sizeof(*line));
		job->out = out + start * (4352 / sizeof(*out));
		job->done = false;
		started++;
		if (!queue_work_on(targets[i], queue, &job->work))
			goto unpin;
	}
	br_write_stripe(line, out);
	ok = true;
unpin:
	migrate_enable();
	/* Workers take no locks. Never fall back, publish a timestamp or drop
	 * the GEM mapping until every initialized job is idle. flush_work()
	 * returning false also covers a job which completed before the join.
	 */
	for (i = 0; i < started; i++) {
		flush_work(&jobs[i].work);
		if (!smp_load_acquire(&jobs[i].done))
			ok = false;
		destroy_work_on_stack(&jobs[i].work);
	}
	cpus_read_unlock();
	mb();
	return ok;
}
