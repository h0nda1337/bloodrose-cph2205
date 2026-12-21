// SPDX-License-Identifier: GPL-2.0-only
/* First powered test. No DDK, firmware upload, DMA, IRQ, OPP or PLL writes. */
#include <linux/kobject.h>
#include <linux/sysfs.h>
#include "lorne_board.h"

static char record[1024];
static ssize_t id_show(struct kobject *k, struct kobj_attribute *attr, char *buf)
{
	return sysfs_emit(buf, "%s", record);
}
static struct kobj_attribute attr_id = __ATTR(bloodrose_gpu_id, 0400, id_show, NULL);

static int __init br_id_init(void)
{
	struct device_node *gpu = of_find_node_by_path("/soc/mfg_lorne@13000000");
	struct br_board board = { 0 };
	struct br_island *b = &board.power;
	void __iomem *regs = NULL;
	u64 id = 0;
	int acquire = -ENODEV, on = -ECANCELED, probe = -ECANCELED;
	int off = -ECANCELED, idle = -ECANCELED;
	unsigned int start = 0, live = 0, end = 0, end2 = 0;

	if (!gpu || !of_device_is_compatible(gpu, "mediatek,lorne") || !br_unowned(gpu))
		goto report;
	regs = br_map_checked(gpu, 0, 0x13000000, 0x80000);
	if (!regs)
		goto report;
	acquire = br_board_get(&board);
	if (acquire)
		goto report;
	start = br_read(b, BR_STATUS) & (BR_MASK | BR_SPARE);
	on = br_island_on(b);
	if (!on) {
		live = br_read(b, BR_STATUS) & (BR_MASK | BR_SPARE);
		probe = br_read_id(&board, regs, &id);
		off = br_island_off(b);
	}
	end = br_read(b, BR_STATUS) & (BR_MASK | BR_SPARE);
	end2 = br_read(b, BR_STATUS2) & (BR_MASK | BR_SPARE);
	idle = br_quiescent(b);
report:
	scnprintf(record, sizeof(record),
		"format=2\nacquire=%d\non=%d\nprobe=%d\noff=%d\nidle=%d\n"
		"start=%u\nlive=%u\nend=%u\nend2=%u\nbvnc=%016llx\n"
		"active=%u\npeak=%u\nstep=%u\nfault=%u\nlast=%u\npolls=%u\nuncertain=%u\n",
		acquire, on, probe, off, idle, start, live, end, end2, id,
		b->active, b->peak, b->step, b->fault, b->last, b->polls, b->uncertain);
	if (!acquire)
		br_board_put(&board);
	if (regs)
		iounmap(regs);
	of_node_put(gpu);
	return sysfs_create_file(kernel_kobj, &attr_id.attr);
}
static void __exit br_id_exit(void)
{
	sysfs_remove_file(kernel_kobj, &attr_id.attr);
}
module_init(br_id_init);
module_exit(br_id_exit);
MODULE_DESCRIPTION("CPH2205 MFG power round trip and read-only Rogue product ID");
MODULE_LICENSE("GPL");
