/* SPDX-License-Identifier: GPL-2.0-only */
/* Read only the live register contracts described in the prior physical
 * EDK2 observer. Never dereference the plane addresses in this snapshot. */
static void br_capture_banks(struct br_maps *maps, char *buf, size_t size)
{
	unsigned int bank, slot;
	size_t n = 0;
	u32 gate;

	if (!maps->bank[BR_MM]) {
		strscpy(buf, " cg=unmapped", size);
		return;
	}
	gate = readl(maps->bank[BR_MM] + 0x100);
	n += scnprintf(buf+n, size-n, " cg=%08x", gate);
	for (bank = 0; bank < 3; ++bank) {
		bool extra_map = false;
		void __iomem *regs = NULL;
		u32 en, src, ext, path, roi;

		if (readl(maps->bank[BR_MM] + 0x100) & BIT(20 + bank)) {
			n += scnprintf(buf+n, size-n, " b%u=gated", bank);
			continue;
		}
		if (bank < 2) {
			regs = maps->bank[bank+1];
		} else if (request_mem_region(br_bindings[3].address, 0x1000,
					      "cph2205-display-observe")) {
			regs = ioremap(br_bindings[3].address, 0x1000);
			extra_map = true;
		}
		if (!regs) {
			n += scnprintf(buf+n, size-n, " b%u=unmapped", bank);
			goto release;
		}
		if (readl(maps->bank[BR_MM] + 0x100) & BIT(20 + bank)) {
			n += scnprintf(buf+n, size-n, " b%u=gated", bank);
			goto release;
		}
		en = readl(regs + 0x00c);
		src = readl(regs + 0x02c);
		ext = readl(regs + 0x324);
		path = readl(regs + 0x024);
		roi = readl(regs + 0x020);
		n += scnprintf(buf+n, size-n, " b%u=%08x:%08x:%08x:%08x:%08x",
			       bank, en, src, ext, path, roi);
		for (slot = 0; (en & 1) && slot < 7; ++slot) {
			bool extended = slot >= 4;
			unsigned int i = extended ? slot - 4 : slot;
			unsigned int control = (extended ? 0x330 : 0x030) + 0x20*i;
			unsigned int addr = extended ? 0xfb0 + 4*i : 0xf40 + 0x20*i;

			if ((!extended && i >= (bank ? 2 : 4)) ||
			    !((extended ? ext : src) & BIT(i)))
				continue;
			if (readl(maps->bank[BR_MM] + 0x100) & BIT(20 + bank))
				break;
			n += scnprintf(buf+n, size-n, " b%u%c%u=%08x:%08x:%08x:%08x:%08x",
				       bank, extended ? 'e' : 'l', i, readl(regs+control),
				       readl(regs+addr), readl(regs+control+8),
				       readl(regs+control+12), readl(regs+control+20));
		}
release:
		if (extra_map) {
			if (regs) iounmap(regs);
			release_mem_region(br_bindings[3].address, 0x1000);
		}
	}
}
