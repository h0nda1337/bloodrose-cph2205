/* SPDX-License-Identifier: GPL-2.0-only */
/* Private recovery only. No DVFS. Preserve the live CPH2205 LK clock, VGPU11 and
 * VSRAM_OTHERS. Require a profile already verified by passive survey and never
 * share control of the SCPSYS subset or BG3D with a separate provider.
 */
#ifndef BR_LORNE_BOARD_H
#define BR_LORNE_BOARD_H
#include <linux/clk.h>
#include <linux/clk-provider.h>
#include <linux/delay.h>
#include <linux/err.h>
#include <linux/io.h>
#include <linux/module.h>
#include <linux/of_address.h>
#include <linux/of_platform.h>
#include <linux/regulator/consumer.h>
#include "lorne_domains.h"

#define BR_BVNC 0x0018003200d001f8ULL
#define BR_RATE 99999985UL
struct br_board {
	struct br_island power;
	struct platform_device *freq;
	struct regulator *vgpu, *sram;
	struct clk *mux;
	bool exclusive;
	void __iomem *infra, *spm, *top, *apm, *bg;
};
struct br_location {
	unsigned char region;
	unsigned short offset;
};
enum br_space { BR_SPM, BR_INFRA, BR_BG };
static const struct br_location br_loc[BR_LIMIT] = {
	[BR_STATUS]  = {BR_SPM, 0x160}, [BR_STATUS2] = {BR_SPM, 0x164},
	[BR_CON0]    = {BR_SPM, 0x328}, [BR_CON1]    = {BR_SPM, 0x32c},
	[BR_CON2]    = {BR_SPM, 0x330}, [BR_CON3]    = {BR_SPM, 0x334},
	[BR_PROT1]   = {BR_INFRA, 0x250}, [BR_ACK1]  = {BR_INFRA, 0x258},
	[BR_SET1]    = {BR_INFRA, 0x2a8}, [BR_CLR1]  = {BR_INFRA, 0x2ac},
	[BR_PROT2]   = {BR_INFRA, 0x220}, [BR_ACK2]  = {BR_INFRA, 0x228},
	[BR_SET2]    = {BR_INFRA, 0x2a0}, [BR_CLR2]  = {BR_INFRA, 0x2a4},
	[BR_BG_STA]  = {BR_BG, 0}, [BR_BG_SET]       = {BR_BG, 4},
	[BR_BG_CLR]  = {BR_BG, 8},
};

static void __iomem *br_addr(struct br_board *h, enum br_reg r)
{
	const struct br_location *loc = &br_loc[r];
	void __iomem *base = loc->region == BR_SPM ? h->spm :
			      loc->region == BR_INFRA ? h->infra : h->bg;
	return base + loc->offset;
}
static unsigned int br_board_read(void *ctx, enum br_reg r)
{
	return readl(br_addr(ctx, r));
}
static void br_board_write(void *ctx, enum br_reg r, unsigned int value)
{
	switch (r) {
	case BR_CON0: case BR_CON1: case BR_CON2: case BR_CON3:
		break;
	case BR_SET1: case BR_CLR1:
		if (value != BR_AXIS_1)
			return;
		break;
	case BR_SET2: case BR_CLR2:
		if (value != BR_AXIS_2)
			return;
		break;
	case BR_BG_SET: case BR_BG_CLR:
		if (value != 1)
			return;
		break;
	default:
		return;
	}
	writel(value, br_addr(ctx, r));
	/* mt6779 spm_write is ordered and followed by a full barrier. */
	mb();
}
static void br_wait_us(void *ctx)
{
	udelay(10);
}

static int br_board_guard(void *ctx)
{
	struct br_board *h = ctx;
	struct clk *p = clk_get_parent(h->mux);

	if (IS_ERR_OR_NULL(p) || !h->exclusive ||
	    strcmp(__clk_get_name(h->mux), "mfg_sel") ||
	    strcmp(__clk_get_name(p), "mfgpll_ck") ||
	    clk_get_rate(h->mux) != BR_RATE || !__clk_is_enabled(h->mux) ||
	    ((readl(h->top + 0x50) >> 16) & 0x83) != 1 ||
	    (readl(h->apm + 0x250) & 1) != 1 ||
	    (readl(h->apm + 0x254) & 0x073fffff) != 0x040f6276 ||
	    (readl(h->apm + 0x25c) & 3) != 1)
		return -ERANGE;
	if (regulator_is_enabled(h->vgpu) != 1 ||
	    regulator_is_enabled(h->sram) != 1 ||
	    regulator_get_voltage(h->vgpu) != 600000 ||
	    regulator_get_voltage(h->sram) != 875000 ||
	    regulator_get_mode(h->vgpu) != REGULATOR_MODE_NORMAL)
		return -ENODATA;
	return 0;
}

static void __iomem *br_map_checked(struct device_node *np, int i,
				    resource_size_t addr, resource_size_t size)
{
	struct resource r;

	if (!np || of_address_to_resource(np, i, &r) || r.start != addr ||
	    resource_size(&r) != size)
		return NULL;
	return of_iomap(np, i);
}

static void br_board_put(struct br_board *h)
{
	if (h->exclusive)
		clk_rate_exclusive_put(h->mux);
	if (!IS_ERR_OR_NULL(h->mux))
		clk_put(h->mux);
	if (!IS_ERR_OR_NULL(h->sram))
		regulator_put(h->sram);
	if (!IS_ERR_OR_NULL(h->vgpu))
		regulator_put(h->vgpu);
	if (h->freq)
		put_device(&h->freq->dev);
	if (h->bg)
		iounmap(h->bg);
	if (h->apm)
		iounmap(h->apm);
	if (h->top)
		iounmap(h->top);
	if (h->spm)
		iounmap(h->spm);
	if (h->infra)
		iounmap(h->infra);
	memset(h, 0, sizeof(*h));
}

static bool br_unowned(struct device_node *node)
{
	struct platform_device *pdev = of_find_device_by_node(node);
	bool free;

	if (!pdev)
		return false;
	free = !READ_ONCE(pdev->dev.driver);
	put_device(&pdev->dev);
	return free;
}

static int br_board_get(struct br_board *h)
{
	struct device_node *soc = of_find_node_by_path("/soc/scpsys@10006000");
	struct device_node *freq = of_find_node_by_path("/soc/gpufreq");
	struct device_node *apm = of_find_node_by_path("/soc/clock-controller@1000c000");
	struct device_node *bg = of_find_node_by_path("/soc/clock-controller@13fbf000");
	int ret = -ENODEV;

	if (!soc || !freq || !apm || !bg ||
	    !of_device_is_compatible(soc, "mediatek,mt6779-scpsys") ||
	    !of_device_is_compatible(freq, "mediatek,mt6779-gpufreq") ||
	    !of_device_is_compatible(apm, "mediatek,mt6779-apmixed") ||
	    !of_device_is_compatible(bg, "mediatek,mt6779-mfgcfg"))
		goto out;
	if (!br_unowned(soc) || !br_unowned(bg) || !br_unowned(freq)) {
		ret = -EBUSY;
		goto out;
	}
	h->infra = br_map_checked(soc, 0, 0x10001000, 0x1000);
	h->spm = br_map_checked(soc, 1, 0x10006000, 0x1000);
	h->top = br_map_checked(soc, 3, 0x10000000, 0x1000);
	h->apm = br_map_checked(apm, 0, 0x1000c000, 0xe00);
	h->bg = br_map_checked(bg, 0, 0x13fbf000, 0x1000);
	if (!h->infra || !h->spm || !h->top || !h->apm || !h->bg)
		goto out;
	h->freq = of_find_device_by_node(freq);
	if (!h->freq)
		goto out;
	h->vgpu = regulator_get_optional(&h->freq->dev, "vgpu11");
	if (IS_ERR(h->vgpu)) {
		ret = PTR_ERR(h->vgpu);
		goto out;
	}
	h->sram = regulator_get_optional(&h->freq->dev, "vsram_others");
	if (IS_ERR(h->sram)) {
		ret = PTR_ERR(h->sram);
		goto out;
	}
	h->mux = of_clk_get_by_name(freq, "clk_mux");
	if (IS_ERR(h->mux)) {
		ret = PTR_ERR(h->mux);
		goto out;
	}
	ret = clk_rate_exclusive_get(h->mux);
	if (ret)
		goto out;
	h->exclusive = true;
	h->power = (struct br_island) {
		.ctx = h, .rd = br_board_read, .wr = br_board_write,
		.delay = br_wait_us, .rails_ok = br_board_guard,
	};
	ret = br_quiescent(&h->power);
out:
	of_node_put(bg);
	of_node_put(apm);
	of_node_put(freq);
	of_node_put(soc);
	if (ret)
		br_board_put(h);
	return ret;
}

/* Do not touch the RGX aperture unless the two power-status banks and clock
 * gates agree. Read the immutable product ID only. */
static int br_read_id(struct br_board *h, void __iomem *regs, u64 *id)
{
	u64 a, b;
	int ret = br_board_guard(h);

	if (ret)
		return ret;
	if (!regs || !h->power.ready || h->power.active != 4 ||
	    br_status(&h->power, 4) || (readl(h->infra + 0x250) & BR_AXIS_1) ||
	    (readl(h->infra + 0x220) & BR_AXIS_2) || (readl(h->bg) & 1))
		return -EIO;
	a = readq(regs + 0x20);
	b = readq(regs + 0x20);
	if (a != b)
		return -EIO;
	*id = a;
	return a == BR_BVNC ? 0 : -ENODEV;
}
#endif
