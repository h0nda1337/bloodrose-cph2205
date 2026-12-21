/* SPDX-License-Identifier: GPL-2.0-only */
#include <asm/unaligned.h>
#include <linux/delay.h>
#include <linux/io.h>
#include <linux/of_reserved_mem.h>

static bool br_takeover_requested;
static atomic_t br_takeover_done = ATOMIC_INIT(0);

static int __init br_takeover_setup(char *value)
{
	br_takeover_requested = !strcmp(value, "1");
	return 1;
}
__setup("cph2205.display_takeover=", br_takeover_setup);

struct br_maps {
	void __iomem *bank[BR_BANKS];
	bool claimed[BR_BANKS];
};
struct br_binding {
	const char *path, *compatible;
	u32 address;
};
static const struct br_binding br_bindings[] = {
	{"/soc/clock-controller@14000000", "mediatek,mt6779-mmsys", 0x14000000},
	{"/soc/disp_ovl0@14008000", "mediatek,mt6779-disp_ovl0", 0x14008000},
	{"/soc/disp_ovl0_2l@14009000", "mediatek,mt6779-disp_ovl0_2l", 0x14009000},
	{"/soc/disp_ovl1_2l@1400a000", "mediatek,mt6779-disp_ovl1_2l", 0x1400a000},
};

static bool br_bindings_match(void)
{
	size_t i;

	for (i = 0; i < ARRAY_SIZE(br_bindings); ++i) {
		const struct br_binding *binding = &br_bindings[i];
		struct device_node *node = of_find_node_by_path(binding->path);
		struct resource r;
		bool ok = of_device_is_available(node) &&
			  of_device_is_compatible(node, binding->compatible) &&
			  !of_address_to_resource(node, 0, &r) &&
			  r.start == binding->address && resource_size(&r) == 0x1000;

		of_node_put(node);
		if (!ok)
			return false;
	}
	return true;
}

static bool br_identity(struct platform_device *pdev)
{
	static const char panel[] = "oppo20291_samsung_ams643xy01_1080p_dsi_vdo";
	struct resource *fb = platform_get_resource(pdev, IORESOURCE_MEM, 0);
	struct reserved_mem *reserved;
	struct device_node *node;
	const u8 *tag;
	u32 tag_bytes;
	int len;
	bool ok;

	if (!of_machine_is_compatible("mediatek,MT6779") || pdev->dev.of_node ||
	    strcmp(pdev->name, "simple-framebuffer") || !fb)
		return false;
	node = of_find_node_by_path("/chosen");
	tag = of_get_property(node, "atag,videolfb", &len);
	ok = tag && len >= 20 + sizeof(panel) && get_unaligned_le32(tag + 8) &&
	     get_unaligned_le64(tag) == fb->start && !memcmp(tag + 20, panel, sizeof(panel));
	tag_bytes = ok ? get_unaligned_le32(tag + 16) : 0;
	of_node_put(node);
	if (!ok)
		return false;
	node = of_find_node_by_path("/reserved-memory/mblock-16-framebuffer");
	reserved = node ? of_reserved_mem_lookup(node) : NULL;
	ok = reserved && of_device_is_compatible(node, "mediatek,framebuffer") &&
	     of_property_read_bool(node, "no-map") && !of_property_read_bool(node, "reusable") &&
	     reserved->base == fb->start &&
	     br_surface_range(fb->start, resource_size(fb), tag_bytes, reserved->size);
	of_node_put(node);
	return ok && br_bindings_match();
}

static u32 br_read(void *context, enum br_bank bank, u16 offset)
{
	struct br_maps *maps = context;

	return readl(maps->bank[bank] + offset);
}

static void br_set_source(void *context, u32 value)
{
	struct br_maps *maps = context;

	writel(value, maps->bank[BR_OVL] + BR_OVL_SOURCE);
}

static bool br_map_banks(struct br_maps *maps)
{
	size_t i;

	for (i = 0; i < BR_BANKS; ++i) {
		resource_size_t start = br_bindings[i].address;

		/* The clock provider can own MMSYS. We only ever read its gates.
		 * Never compete for a display bank already owned by a native driver. */
		if (i != BR_MM) {
			if (!request_mem_region(start, 0x1000, "cph2205-recovery-display"))
				return false;
			maps->claimed[i] = true;
		}
		maps->bank[i] = ioremap(start, 0x1000);
		if (!maps->bank[i])
			return false;
	}
	return true;
}

static void br_unmap_banks(struct br_maps *maps)
{
	size_t i;

	for (i = 0; i < BR_BANKS; ++i) {
		if (maps->bank[i])
			iounmap(maps->bank[i]);
		if (maps->claimed[i])
			release_mem_region(br_bindings[i].address, 0x1000);
	}
}

/* Fixed, bounded read-only observations from the two validated surfaces.
 * Hash 16 adjacent pixels at an 8 x 16 grid. The hash describes those
 * samples; it neither identifies text nor proves what the panel presented. */
static u32 br_surface_sample(void __iomem *surface, unsigned int pitch)
{
	u8 line[64];
	u32 hash = 2166136261U;
	unsigned int row, col, i;

	for (row = 0; row < 16; ++row) {
		for (col = 0; col < 8; ++col) {
			memcpy_fromio(line, surface + (row * 2399 / 15) * pitch +
				      (col * (1080 - 16) / 7) * 4, sizeof(line));
			for (i = 0; i < ARRAY_SIZE(line); ++i)
				hash = (hash ^ line[i]) * 16777619U;
		}
	}
	return hash;
}

static bool br_has_picture(void __iomem *screen)
{
	u32 first = readl(screen) & 0xffffff;
	unsigned int row, col;

	for (row = 1; row < 8; ++row)
		for (col = 1; col < 8; ++col)
			if ((readl(screen + row * 300 * BR_PRIMARY_PITCH +
				   col * 135 * 4) & 0xffffff) != first)
				return true;
	return false;
}

static void br_first_picture(struct simpledrm_device *sdev, const struct drm_rect *clip)
{
	struct br_maps maps = {};
	struct br_io io = { &maps, br_read, br_set_source };
	struct br_mismatch miss = {};
	const char *outcome;
	void __iomem *extra;

	if (!br_takeover_requested || atomic_read(&br_takeover_done) ||
	    clip->x1 != 0 || clip->y1 != 0 || clip->x2 != 1080 || clip->y2 != 2400 ||
	    sdev->mode.hdisplay != 1080 || sdev->mode.vdisplay != 2400 ||
	    sdev->pitch != BR_PRIMARY_PITCH || sdev->format->format != DRM_FORMAT_ARGB8888 ||
	    !sdev->screen_base.is_iomem)
		return;
	/* The full scanout was just copied. Order the WC writes before the
	 * picture sample and before retiring a firmware plane. */
	wmb();
	if (!br_has_picture(sdev->screen_base.vaddr_iomem) ||
	    atomic_cmpxchg(&br_takeover_done, 0, 1))
		return;
	pr_info("BRDISPLAY phase=frame width=1080 height=2400 pitch=%u\n", sdev->pitch);
	if (!br_identity(to_platform_device(sdev->dev.dev))) {
		outcome = "binding-mismatch";
		goto finish;
	}
	if (!br_map_banks(&maps)) {
		outcome = "mapping-failed";
		goto finish;
	}
	if (!br_profile(&io, &miss, false)) {
		outcome = "profile-mismatch";
		goto finish;
	}
	extra = ioremap_wc(BR_PRIMARY_ADDRESS + BR_PRIMARY_BYTES, BR_EXTRA_BYTES);
	if (!extra) {
		outcome = "surface-map-failed";
		goto finish;
	}
	pr_info("BRDISPLAY phase=surfaces base=%08x extra=%08x base_sample=%08x extra_sample=%08x bytes_each=8192\n",
		BR_PRIMARY_ADDRESS, BR_PRIMARY_ADDRESS + BR_PRIMARY_BYTES,
		br_surface_sample(sdev->screen_base.vaddr_iomem, BR_PRIMARY_PITCH),
		br_surface_sample(extra, BR_EXTRA_PITCH));
	iounmap(extra);
	outcome = br_commit(&io, &miss);
	if (!strcmp(outcome, "applied")) {
		pr_info("BRDISPLAY outcome=applied source_before=12 source_after=10\n");
		/* Read once more after two nominal video periods. Do not repeat a
		 * write if a separate owner reasserted the old state. */
		msleep(40);
		outcome = br_profile(&io, &miss, true) ? "stable" : "reasserted";
	}
finish:
	pr_info("BRDISPLAY outcome=%s bank=%u offset=%03x expected=%08x observed=%08x\n",
		outcome, miss.bank, miss.offset, miss.expected, miss.observed);
	br_unmap_banks(&maps);
}
