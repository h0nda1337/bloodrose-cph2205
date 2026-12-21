/* SPDX-License-Identifier: GPL-2.0-only */
#include <linux/kobject.h>
#include <linux/ktime.h>
#include <linux/spinlock.h>

/* One bounded run of the singleton LK display. Never inspect framebuffer data. */
#define BR_CADENCE_CAP 128
static DEFINE_SPINLOCK(br_cadence_lock);
static struct simpledrm_device *br_cadence_owner;
static u64 br_cadence_ns[BR_CADENCE_CAP];
static unsigned int br_cadence_count;

static void br_cadence_copied(struct simpledrm_device *sdev)
{
	unsigned long flags;

	if (!READ_ONCE(sdev->br_cadence_enabled) || READ_ONCE(br_cadence_count) >= BR_CADENCE_CAP)
		return;
	spin_lock_irqsave(&br_cadence_lock, flags);
	if (sdev == br_cadence_owner && br_cadence_count < BR_CADENCE_CAP) {
		br_cadence_ns[br_cadence_count] = ktime_get_ns();
		WRITE_ONCE(br_cadence_count, br_cadence_count + 1);
	}
	spin_unlock_irqrestore(&br_cadence_lock, flags);
}

static ssize_t br_cadence_show(struct kobject *k, struct kobj_attribute *a, char *out)
{
	u64 snapshot[BR_CADENCE_CAP];
	unsigned long flags;
	unsigned int i, nr;
	ssize_t n;

	/* This metric is for recovery's supervising init, never a guest PID 1. */
	if (task_pid_nr(current) != 1)
		return -EACCES;
	spin_lock_irqsave(&br_cadence_lock, flags);
	nr = br_cadence_count;
	memcpy(snapshot, br_cadence_ns, nr * sizeof(snapshot[0]));
	spin_unlock_irqrestore(&br_cadence_lock, flags);
	n = sysfs_emit(out, "%u", nr);
	for (i = 0; i < nr; i++)
		n += sysfs_emit_at(out, n, " %llu", (unsigned long long)snapshot[i]);
	return n + sysfs_emit_at(out, n, "\n");
}

static struct kobj_attribute br_cadence_attr =
	__ATTR(bloodrose_recovery_cadence, 0400, br_cadence_show, NULL);

static void br_cadence_unregister(void *context)
{
	struct simpledrm_device *sdev = context;
	unsigned long flags;

	WRITE_ONCE(sdev->br_cadence_enabled, false);
	spin_lock_irqsave(&br_cadence_lock, flags);
	br_cadence_owner = NULL;
	spin_unlock_irqrestore(&br_cadence_lock, flags);
	sysfs_remove_file(kernel_kobj, &br_cadence_attr.attr);
}

static void br_cadence_register(struct platform_device *pdev, struct simpledrm_device *sdev)
{
	unsigned long flags;

	if (sysfs_create_file(kernel_kobj, &br_cadence_attr.attr))
		return;
	spin_lock_irqsave(&br_cadence_lock, flags);
	br_cadence_owner = sdev;
	WRITE_ONCE(br_cadence_count, 0);
	spin_unlock_irqrestore(&br_cadence_lock, flags);
	if (devm_add_action_or_reset(&pdev->dev, br_cadence_unregister, sdev))
		dev_warn(&pdev->dev, "Recovery cadence statistic unavailable\n");
}
