// SPDX-License-Identifier: GPL-2.0-only
/* Read-only, single snapshot of always-on resources for the CPH2205.
 * Never touch MFGCFG or RGX registers while the domains may be off.
 * Source: OPPO mt6779 clk-mt6779-pg.c and common 6.6 clk-mt6779.c.
 */
#include <linux/clk.h>
#include <linux/clk-provider.h>
#include <linux/err.h>
#include <linux/io.h>
#include <linux/kobject.h>
#include <linux/module.h>
#include <linux/of_address.h>
#include <linux/of_platform.h>
#include <linux/regulator/consumer.h>
#include <linux/sysfs.h>

#define BR_DOM_MASK (BIT(4) | BIT(7) | BIT(20) | BIT(22) | BIT(23))
#define BR_CTL_MASK (GENMASK(4, 0) | GENMASK(9, 8) | GENMASK(13, 12))
#define BR_AXI_A GENMASK(21, 19)
#define BR_AXI_B GENMASK(22, 21)

static char snapshot[1536];
static size_t used;
#define APPEND(...) do { used += scnprintf(snapshot + used, sizeof(snapshot) - used, __VA_ARGS__); } while (0)

static void __iomem *br_map(struct device_node *node, unsigned int index,
                            resource_size_t address, resource_size_t size)
{
	struct resource r;

	if (!node || of_address_to_resource(node, index, &r) ||
	    r.start != address || resource_size(&r) != size)
		return NULL;
	return of_iomap(node, index);
}

static void br_rail(struct device *consumer, const char *name, bool mode)
{
	struct regulator *r = regulator_get_optional(consumer, name);

	if (IS_ERR(r)) {
		APPEND("%s_err=%ld\n", name, PTR_ERR(r));
		return;
	}
	APPEND("%s_uv=%d\n", name, regulator_get_voltage(r));
	APPEND("%s_enabled=%d\n", name, regulator_is_enabled(r));
	if (mode)
		APPEND("%s_mode=%u\n", name, regulator_get_mode(r));
	regulator_put(r);
}

static void br_clock(struct device_node *freq, const char *name)
{
	struct clk *c = of_clk_get_by_name(freq, name);
	struct clk *parent;

	if (IS_ERR(c)) {
		APPEND("%s_err=%ld\n", name, PTR_ERR(c));
		return;
	}
	parent = clk_get_parent(c);
	APPEND("%s_name=%s\n", name, __clk_get_name(c));
	APPEND("%s_parent=%s\n", name,
	       IS_ERR_OR_NULL(parent) ? "none" : __clk_get_name(parent));
	APPEND("%s_hz=%lu\n", name, clk_get_rate(c));
	APPEND("%s_on=%d\n", name, (int)__clk_is_enabled(c));
	clk_put(c);
}

static ssize_t bloodrose_gpu_survey_show(struct kobject *obj,
					  struct kobj_attribute *attr, char *buf)
{
	return sysfs_emit(buf, "%s", snapshot);
}
static struct kobj_attribute br_attr = __ATTR(bloodrose_gpu_survey, 0400,
					       bloodrose_gpu_survey_show, NULL);

static int __init br_survey_init(void)
{
	struct device_node *soc = of_find_node_by_path("/soc/scpsys@10006000");
	struct device_node *freq = of_find_node_by_path("/soc/gpufreq");
	struct device_node *pll = of_find_node_by_path("/soc/clock-controller@1000c000");
	struct device_node *gpu = of_find_node_by_path("/soc/mfg_lorne@13000000");
	struct platform_device *pdev;
	void __iomem *infra = NULL, *spm = NULL, *top = NULL, *apm = NULL;
	int i, ret = -ENODEV;

	if (!soc || !freq || !pll || !gpu ||
	    !of_device_is_compatible(soc, "mediatek,mt6779-scpsys") ||
	    !of_device_is_compatible(freq, "mediatek,mt6779-gpufreq") ||
	    !of_device_is_compatible(pll, "mediatek,mt6779-apmixed") ||
	    !of_device_is_compatible(gpu, "mediatek,lorne"))
		goto out;
	infra = br_map(soc, 0, 0x10001000, 0x1000);
	spm = br_map(soc, 1, 0x10006000, 0x1000);
	top = br_map(soc, 3, 0x10000000, 0x1000);
	apm = br_map(pll, 0, 0x1000c000, 0xe00);
	if (!infra || !spm || !top || !apm)
		goto out;
	APPEND("format=1\n");
	APPEND("status=%u\n", (u32)(readl(spm + 0x160) & BR_DOM_MASK));
	APPEND("status2=%u\n", (u32)(readl(spm + 0x164) & BR_DOM_MASK));
	for (i = 0; i < 4; ++i)
		APPEND("mfg%d_ctl=%u\n", i, (u32)(readl(spm + 0x328 + 4*i) & BR_CTL_MASK));
	APPEND("protect1=%u\n", (u32)(readl(infra + 0x250) & BR_AXI_A));
	APPEND("ack1=%u\n", (u32)(readl(infra + 0x258) & BR_AXI_A));
	APPEND("protect2=%u\n", (u32)(readl(infra + 0x220) & BR_AXI_B));
	APPEND("ack2=%u\n", (u32)(readl(infra + 0x228) & BR_AXI_B));
	APPEND("mfg_mux=%u\n", (readl(top + 0x50) >> 16) & 0x83);
	APPEND("pll_en=%u\n", readl(apm + 0x250) & 1);
	APPEND("pll_pcw=%u\n", readl(apm + 0x254) & 0x073fffff);
	APPEND("pll_pwr=%u\n", readl(apm + 0x25c) & 3);
	br_clock(freq, "clk_mux");
	br_clock(freq, "clk_main_parent");
	br_clock(freq, "clk_sub_parent");
	pdev = of_find_device_by_node(freq);
	if (pdev) {
		br_rail(&pdev->dev, "vgpu11", true);
		br_rail(&pdev->dev, "vsram_others", false);
		put_device(&pdev->dev);
	} else {
		APPEND("gpufreq_err=%d\n", -ENODEV);
	}
	APPEND("end_status=%u\n", (u32)(readl(spm + 0x160) & BR_DOM_MASK));
	APPEND("end_status2=%u\n", (u32)(readl(spm + 0x164) & BR_DOM_MASK));
	ret = used < sizeof(snapshot) - 1 ? sysfs_create_file(kernel_kobj, &br_attr.attr) : -E2BIG;
out:
	if (apm)
		iounmap(apm);
	if (top)
		iounmap(top);
	if (spm)
		iounmap(spm);
	if (infra)
		iounmap(infra);
	of_node_put(gpu);
	of_node_put(pll);
	of_node_put(freq);
	of_node_put(soc);
	return ret;
}
static void __exit br_survey_exit(void)
{
	sysfs_remove_file(kernel_kobj, &br_attr.attr);
}
module_init(br_survey_init);
module_exit(br_survey_exit);
MODULE_DESCRIPTION("CPH2205 read-only MFG power snapshot");
MODULE_LICENSE("GPL");
