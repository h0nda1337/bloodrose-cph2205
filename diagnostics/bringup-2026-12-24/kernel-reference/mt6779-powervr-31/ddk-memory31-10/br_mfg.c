// SPDX-License-Identifier: GPL-2.0-only
/* BloodRose MT6779. One CPH2205, private kernel #31 recovery, stock handoff.
 * The DDK owns the GPU and asks for the island only while it needs it.
 * Preserve LK's clock, VGPU11 and VSRAM_OTHERS. No GED or DVFS.
 */
#include <linux/device.h>
#include <linux/atomic.h>
#include <linux/firmware.h>
#include <linux/dma-mapping.h>
#include <linux/mutex.h>
#include <linux/moduleparam.h>
#include <linux/sizes.h>
#include "lorne_board.h"
#include "mtk_mfgsys.h"
#include "br_trace.h"
#include "br_fw.h"

struct br_mfg {
	struct device *dev;
	struct mutex lock;
	struct br_board board;
	void __iomem *regs;
	bool cycle_done;
};
static int marks[BR_COUNT_MARKS];
static unsigned int up_count, down_count;
static u64 read_id;

/* Private read-only diagnostics. Counters for the existing DDK calls, no
 * handles, memory contents, addresses, per-thread or process identifiers. */
static atomic_t success[BR_OP_COUNT], first[BR_OP_COUNT];
static const char *const op_names[] = {
	[BR_OP_PMR] = "pmr",
	[BR_OP_LOCKED] = "locked",
	[BR_OP_MAP] = "map",
	[BR_OP_RESERVE] = "reserve",
	[BR_OP_PAGES] = "pages",
	[BR_OP_IMPORT] = "import",
	[BR_OP_EXPORT] = "export",
	[BR_OP_CONTEXT] = "context",
	[BR_OP_TA3D] = "ta3d",
	[BR_OP_TQ] = "tq",
	[BR_OP_XRSV] = "xrsv",
	[BR_OP_XMAP] = "xmap",
	[BR_OP_RSV2] = "rsv2",
	[BR_OP_MAP2] = "map2",
};

void br_complete_op(enum br_op op, int result)
{
	if ((unsigned int)op >= BR_OP_COUNT)
		return;
	if (result)
		atomic_cmpxchg(&first[op], 0, result);
	else
		atomic_inc(&success[op]);
}

/* Only aggregate the outcome of our normal Vulkan workload. Record the
 * first and last rejected calls, never user pointers or the data itself.
 * Read the values only after the graphics worker exits. */
static atomic_t br_calls, br_rejects, br_mm_calls, br_mm_pages;
struct br_failure {
	atomic_t group, command, input, output, status;
};
static struct br_failure br_head, br_tail;
static void br_record_failure(struct br_failure *f, unsigned int group,
			      unsigned int command, unsigned int input,
			      unsigned int output, int status)
{
	atomic_set(&f->group, group);
	atomic_set(&f->command, command);
	atomic_set(&f->input, input);
	atomic_set(&f->output, output);
	atomic_set(&f->status, status);
}

void br_dispatch(unsigned int group, unsigned int command,
		 unsigned int input, unsigned int output, int status)
{
	atomic_inc(&br_calls);
	if (group == 6) {
		atomic_inc(&br_mm_calls);
		if (command == 24)
			atomic_inc(&br_mm_pages);
	}
	if (!status)
		return;
	if (atomic_inc_return(&br_rejects) == 1)
		br_record_failure(&br_head, group, command, input, output, status);
	br_record_failure(&br_tail, group, command, input, output, status);
}

static int br_print_failure(char *buf, int used, const char *tag, struct br_failure *f)
{
	return sysfs_emit_at(buf, used,
		"%s_group=%d\n%s_cmd=%d\n%s_in=%d\n%s_out=%d\n%s_err=%d\n",
		tag, atomic_read(&f->group), tag, atomic_read(&f->command),
		tag, atomic_read(&f->input), tag, atomic_read(&f->output),
		tag, atomic_read(&f->status));
}

/* Pack (operation, DDK status) into independent atomic samples. Only normal
 * calls from the fixed Vulkan test are present in this recovery environment. */
static atomic_t svc_good, svc_retry, svc_fail, svc_first, svc_last;
static atomic_t svc_mem, svc_gpu, svc_okid, svc_cpu, svc_cpuerr;
void br_service(unsigned int group, unsigned int command, unsigned int status, int transient)
{
	unsigned int op = group * 256 + command;
	unsigned int sample;
	if (!status) {
		atomic_inc(&svc_good);
		atomic_set(&svc_okid, op);
		return;
	}
	if (transient) {
		atomic_inc(&svc_retry);
		return;
	}
	sample = op * 4096 + (status < 4096 ? status : 4095);
	atomic_inc(&svc_fail);
	atomic_cmpxchg(&svc_first, 0, sample);
	atomic_set(&svc_last, sample);
	if (group == 6)
		atomic_cmpxchg(&svc_mem, 0, sample);
	if (group >= 128)
		atomic_cmpxchg(&svc_gpu, 0, sample);
}
void br_cpu_result(int status)
{
	if (!status)
		atomic_inc(&svc_cpu);
	else
		atomic_cmpxchg(&svc_cpuerr, 0, status);
}

static int br_memory_get(char *buf, const struct kernel_param *kp)
{
	unsigned int i;
	int used = 0;
	static_assert(ARRAY_SIZE(op_names) == BR_OP_COUNT);
	for (i = 0; i < BR_OP_COUNT; ++i)
		used += sysfs_emit_at(buf, used, "op_%s=%d\nerr_%s=%d\n",
				op_names[i], atomic_read(&success[i]), op_names[i],
				atomic_read(&first[i]));
	used += sysfs_emit_at(buf, used, "br_calls=%d\nbr_rejects=%d\nbr_mm=%d\nbr_pages=%d\n",
		atomic_read(&br_calls), atomic_read(&br_rejects),
		atomic_read(&br_mm_calls), atomic_read(&br_mm_pages));
	used += br_print_failure(buf, used, "head", &br_head);
	used += br_print_failure(buf, used, "tail", &br_tail);
	used += sysfs_emit_at(buf, used, "svc_good=%d\n", atomic_read(&svc_good));
	used += sysfs_emit_at(buf, used, "svc_retry=%d\n", atomic_read(&svc_retry));
	used += sysfs_emit_at(buf, used, "svc_fail=%d\n", atomic_read(&svc_fail));
	used += sysfs_emit_at(buf, used, "svc_first=%d\n", atomic_read(&svc_first));
	used += sysfs_emit_at(buf, used, "svc_last=%d\n", atomic_read(&svc_last));
	used += sysfs_emit_at(buf, used, "svc_mem=%d\n", atomic_read(&svc_mem));
	used += sysfs_emit_at(buf, used, "svc_gpu=%d\n", atomic_read(&svc_gpu));
	used += sysfs_emit_at(buf, used, "svc_okid=%d\n", atomic_read(&svc_okid));
	used += sysfs_emit_at(buf, used, "svc_cpu=%d\n", atomic_read(&svc_cpu));
	used += sysfs_emit_at(buf, used, "svc_cpuerr=%d\n", atomic_read(&svc_cpuerr));
	return used;
}
static const struct kernel_param_ops mem_ops = { .get = br_memory_get };
module_param_cb(br_memory, &mem_ops, NULL, 0400);

/* Record the first failure even if a later cleanup step succeeds. A value
 * of one means the milestone completed, zero means it was not reached. */
void br_trace(enum br_mark mark, int val)
{
	if ((unsigned int)mark >= BR_COUNT_MARKS)
		return;
	if (val < 0)
		cmpxchg(&marks[BR_FIRST_ERROR], 0, val);
	WRITE_ONCE(marks[mark], val);
}
#define MARK(m) READ_ONCE(marks[BR_##m])
static int br_trace_get(char *buf, const struct kernel_param *kp)
{
	return sysfs_emit(buf,
		"format=3\npre=%d\ndma=%d\nirq=%d\nfw=%d\nsh=%d\nboard=%d\ncheck=%d\n"
		"created=%d\nsync=%d\nloaded=%d\nregistered=%d\nfw_start=%d\nfw_started=%d\n"
		"initialise=%d\nfirst_error=%d\npower_err=%d\npower_step=%d\n"
		"power_fault=%d\npower_uncertain=%d\nup=%u\ndown=%u\nbvnc=%016llx\n",
		MARK(PRE), MARK(DMA), MARK(IRQ), MARK(FW), MARK(SH), MARK(BOARD),
		MARK(CHECK), MARK(CREATED), MARK(SYNC), MARK(LOAD), MARK(REGISTER),
		MARK(START), MARK(STARTED), MARK(INITIALISE), MARK(FIRST_ERROR),
		MARK(POWER_ERR), MARK(POWER_STEP), MARK(POWER_FAULT),
		MARK(POWER_UNCERTAIN), READ_ONCE(up_count), READ_ONCE(down_count),
		READ_ONCE(read_id));
}
static const struct kernel_param_ops trace_ops = { .get = br_trace_get };
module_param_cb(bloodrose, &trace_ops, NULL, 0400);

static int br_transition(struct br_mfg *m, bool on)
{
	struct br_island *b;
	u64 id = 0;
	int ret = 0;

	if (!m)
		return -ENODEV;
	mutex_lock(&m->lock);
	b = &m->board.power;
	if (b->uncertain || b->fault) {
		ret = -EIO;
	} else if (on && b->ready) {
		ret = br_board_guard(&m->board);
		if (!ret)
			ret = br_status(b, 4);
	} else if (on) {
		ret = br_island_on(b);
		if (ret)
			goto out;
		WRITE_ONCE(up_count, up_count + 1);
		ret = br_read_id(&m->board, m->regs, &id);
		WRITE_ONCE(read_id, id);
		if (ret) {
			/* Nothing in the DDK was allowed to use this cycle. */
			if (!br_island_off(b))
				WRITE_ONCE(down_count, down_count + 1);
		}
	} else if (b->ready) {
		ret = br_island_off(b);
		if (!ret)
			ret = br_quiescent(b);
		if (!ret)
			WRITE_ONCE(down_count, down_count + 1);
	} else {
		ret = br_quiescent(b);
	}
out:
	br_trace(BR_POWER_STEP, b->step);
	br_trace(BR_POWER_FAULT, b->fault);
	br_trace(BR_POWER_UNCERTAIN, b->uncertain);
	if (ret) {
		br_trace(BR_POWER_ERR, ret);
		dev_err_ratelimited(m->dev, "MFG %s failed (%d), step %u fault %u\n",
				   on ? "on" : "off", ret, b->step, b->fault);
	}
	mutex_unlock(&m->lock);
	return ret;
}

static void br_release(void *data)
{
	struct br_mfg *m = data;
	/* A successful DDK shutdown drains commands before the power-off
	 * callback. Do not force a questionable island down here. */
	if (m->board.power.active || m->board.power.uncertain)
		dev_err(m->dev, "MFG did not quiesce before release\n");
	br_board_put(&m->board);
}

int MTKRGXDeviceInit(PVRSRV_DEVICE_CONFIG *cfg)
{
	struct device *dev = cfg->pvOSDevice;
	RGX_DATA *rgx = cfg->hDevData;
	struct br_mfg *m;
	int ret;

	cfg->hSysData = NULL;
	m = devm_kzalloc(dev, sizeof(*m), GFP_KERNEL);
	if (!m)
		return PVRSRV_ERROR_OUT_OF_MEMORY;
	m->dev = dev;
	mutex_init(&m->lock);
	m->regs = devm_ioremap(dev, 0x13000000, SZ_512K);
	if (!m->regs)
		return PVRSRV_ERROR_OUT_OF_MEMORY;
	ret = br_board_get(&m->board);
	br_trace(BR_BOARD, ret ? ret : 1);
	if (ret)
		goto fail;
	ret = devm_add_action_or_reset(dev, br_release, m);
	if (ret)
		goto fail;
	ret = br_transition(m, true);
	if (!ret)
		ret = br_transition(m, false);
	br_trace(BR_CHECK, ret ? ret : 1);
	if (ret)
		goto fail;
	m->cycle_done = true;
	cfg->hSysData = m;
	rgx->psRGXTimingInfo->ui32CoreClockSpeed = BR_RATE;
	return PVRSRV_OK;
fail:
	dev_err_probe(dev, ret, "Lorne board or power cycle failed\n");
	return PVRSRV_ERROR_INIT_FAILURE;
}

int MTKRGXDeviceDeInit(PVRSRV_DEVICE_CONFIG *cfg)
{
	struct br_mfg *m = cfg->hSysData;
	cfg->hSysData = NULL;
	if (!m || !m->cycle_done)
		return 0;
	/* The common DDK code should already have stopped the firmware. */
	return br_quiescent(&m->board.power);
}

PVRSRV_ERROR MTKDevPostPowerState(IMG_HANDLE data,
		PVRSRV_DEV_POWER_STATE next, PVRSRV_DEV_POWER_STATE cur, IMG_BOOL forced)
{
	if (next == PVRSRV_DEV_POWER_STATE_ON && cur != next &&
	    br_transition(data, true))
		return PVRSRV_ERROR_DEVICE_POWER_CHANGE_FAILURE;
	return PVRSRV_OK;
}

PVRSRV_ERROR MTKDevPrePowerState(IMG_HANDLE data,
		PVRSRV_DEV_POWER_STATE next, PVRSRV_DEV_POWER_STATE cur, IMG_BOOL forced)
{
	if (next == PVRSRV_DEV_POWER_STATE_OFF && cur != next &&
	    br_transition(data, false))
		return PVRSRV_ERROR_DEVICE_POWER_CHANGE_FAILURE;
	return PVRSRV_OK;
}

static int br_require_file(struct device *dev, const char *name)
{
	const struct firmware *fw;
	int ret = request_firmware_direct(&fw, name, dev);

	if (ret)
		return dev_err_probe(dev, ret, "missing %s\n", name);
	ret = !strcmp(name, RGX_FW_FILENAME) ?
		br_check_firmware(fw->data, fw->size) : br_check_shader(fw->data, fw->size);
	if (ret)
		dev_err(dev, "unsupported %s metadata (%d)\n", name, ret);
	release_firmware(fw);
	return ret ? -EINVAL : 0;
}

int br_lorne_precheck(struct platform_device *pdev)
{
	struct device *dev = &pdev->dev;
	struct resource *regs = platform_get_resource(pdev, IORESOURCE_MEM, 0);
	struct device_node *expected = of_find_node_by_path("/soc/mfg_lorne@13000000");
	bool target = expected && expected == dev->of_node;
	int ret;

	/* FDT nodes store their local name in full_name on this kernel.
	 * Compare node identities, as in the physical survey, not string forms. */
	of_node_put(expected);
	if (PAGE_SIZE != BR_BLOCK || !target ||
	    !of_device_is_compatible(dev->of_node, "mediatek,lorne") ||
	    !regs || regs->start != 0x13000000ULL || resource_size(regs) != SZ_512K) {
		br_trace(BR_PRE, -ENODEV);
		return -ENODEV;
	}
	if (device_iommu_mapped(dev)) {
		br_trace(BR_PRE, -EOPNOTSUPP);
		return -EOPNOTSUPP;
	}
	br_trace(BR_PRE, 1);
	ret = dma_set_mask_and_coherent(dev, DMA_BIT_MASK(32));
	br_trace(BR_DMA, ret ? ret : 1);
	if (ret)
		return ret;
	ret = platform_get_irq(pdev, 0);
	br_trace(BR_IRQ, ret < 0 ? ret : 1);
	if (ret < 0)
		return ret;
	ret = br_require_file(dev, RGX_FW_FILENAME);
	br_trace(BR_FW, ret ? ret : 1);
	if (ret)
		return ret;
	ret = br_require_file(dev, RGX_SH_FILENAME);
	br_trace(BR_SH, ret ? ret : 1);
	return ret;
}
MODULE_FIRMWARE(RGX_FW_FILENAME);
MODULE_FIRMWARE(RGX_SH_FILENAME);
