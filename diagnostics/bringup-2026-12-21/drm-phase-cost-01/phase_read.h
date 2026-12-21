/* SPDX-License-Identifier: GPL-2.0-only */
/* Normal reads retain #18's text and EOF. The optional pread is a whole
 * snapshot; short reads cannot be combined across different updates. */
static ssize_t br_phase_read(struct file *file, struct kobject *kobj, struct bin_attribute *attr,
			     char *dst, loff_t offset, size_t size)
{
	unsigned long flags;
	char *page;
	ssize_t length;

	if (task_pid_nr(current) != 1)
		return -EACCES;
	if (offset == BR_PHASE_OFFSET) {
		if (size < sizeof(br_phases))
			return -EINVAL;
		spin_lock_irqsave(&br_cadence_lock, flags);
		memcpy(dst, &br_phases, sizeof(br_phases));
		spin_unlock_irqrestore(&br_cadence_lock, flags);
		return sizeof(br_phases);
	}
	if (offset > BR_PHASE_OFFSET)
		return 0;
	/* sysfs_emit expects a page-aligned output buffer. */
	page = (char *)__get_free_page(GFP_KERNEL);
	if (!page)
		return -ENOMEM;
	length = br_cadence_show(kobj, NULL, page);
	if (length >= 0)
		length = memory_read_from_buffer(dst, size, &offset, page, length);
	free_page((unsigned long)page);
	return length;
}

static struct bin_attribute br_cadence_attr =
	__BIN_ATTR(bloodrose_recovery_cadence, 0400, br_phase_read, NULL, PAGE_SIZE);
