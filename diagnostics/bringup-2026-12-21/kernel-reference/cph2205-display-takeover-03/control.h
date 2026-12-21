/* SPDX-License-Identifier: GPL-2.0-only */
#include <linux/vmalloc.h>

static bool br_cmdline_one(const char *cmd, const char *key)
{
	size_t len = strlen(key);
	bool found = false;

	while (*cmd) {
		const char *end;

		cmd = skip_spaces(cmd);
		end = cmd + strcspn(cmd, " \t\r\n");
		if (end - cmd >= len && !strncmp(cmd, key, len)) {
			if (found || end - cmd != len + 1 || cmd[len] != '1')
				return false;
			found = true;
		}
		cmd = end;
	}
	return found;
}

/* Take a read-only, full snapshot. LK's 4320-byte secondary pitch is
 * distinct from the primary pitch. The original primary is never written. */
static void br_read_extra(void __iomem *extra, u32 *snapshot)
{
	unsigned int y;

	for (y = 0; y < BR_PANEL_H; ++y) {
		memcpy_fromio(snapshot + y * BR_PANEL_W, extra + y * BR_EXTRA_PITCH,
			      BR_EXTRA_PITCH);
		cond_resched();
	}
}

static const char *br_make_transparent(const struct br_io *io, void __iomem *extra,
				       const u32 *original, u32 *changed)
{
	u32 *line = kmalloc(BR_EXTRA_PITCH, GFP_KERNEL);
	struct br_mismatch miss;
	unsigned int x, y;
	const char *state = "surface-changed";

	if (!line)
		return "no-scratch";
	/* Compare every byte before altering any pixel; verify the survivor
	 * and the retired source immediately before changing the secondary RAM. */
	for (y = 0; y < BR_PANEL_H; ++y) {
		memcpy_fromio(line, extra + y * BR_EXTRA_PITCH, BR_EXTRA_PITCH);
		if (memcmp(line, original + y * BR_PANEL_W, BR_EXTRA_PITCH))
			goto done;
		cond_resched();
	}
	if (!br_profile(io, &miss, true))
		goto done;
	for (y = 0; y < BR_PANEL_H; ++y) {
		for (x = 0; x < BR_PANEL_W; ++x) {
			void __iomem *word;

			if (original[y * BR_PANEL_W + x] != BR_GLYPH_WORD)
				continue;
			word = extra + y * BR_EXTRA_PITCH + x * sizeof(u32);
			if (readl_relaxed(word) != BR_GLYPH_WORD) {
				state = *changed ? "partial-content-change" : "surface-changed";
				goto done;
			}
			/* Write the exact transparent background value. */
			writel_relaxed(0, word);
			++*changed;
		}
		cond_resched();
	}
	wmb();
	state = "transparent-verified";
	for (y = 0; y < BR_PANEL_H; ++y) {
		memcpy_fromio(line, extra + y * BR_EXTRA_PITCH, BR_EXTRA_PITCH);
		if (memchr_inv(line, 0, BR_EXTRA_PITCH)) {
			state = "clear-readback-mismatch";
			break;
		}
		cond_resched();
	}
done:
	wmb();
	kfree(line);
	return state;
}

static void br_control_execute(struct simpledrm_device *sdev)
{
	struct br_maps maps = {};
	struct br_io io = { &maps, br_read, br_set_source };
	struct br_mismatch miss = {};
	struct br_glyph_stats pixels = {};
	struct br_histogram histogram = {};
	void __iomem *extra = NULL;
	u32 *snapshot = NULL;
	u32 changed = 0, base_hash = 0;
	const char *outcome, *alpha = "unobserved";
	bool signature = false, matched;
	size_t length;
	int i;

	if (!br_identity(to_platform_device(sdev->dev.dev))) {
		outcome = "binding-mismatch";
		goto finish;
	}
	if (!br_map_banks(&maps)) {
		br_capture_banks(&maps, sdev->br_observed, sizeof(sdev->br_observed));
		outcome = "mapping-failed";
		goto finish;
	}
	br_capture_banks(&maps, sdev->br_observed, sizeof(sdev->br_observed));
	/* An inactive L1 cannot be used as evidence about its backing storage. */
	matched = br_profile(&io, &miss, false);
	if (!matched) {
		struct br_mismatch post = {};

		outcome = br_profile(&io, &post, true) ? "already-retired" : "profile-mismatch";
		/* Only a failure in the final primary-bank checks implies all
		 * secondary fields, address, size and pitch have been verified. */
		if (miss.bank != BR_BASE)
			goto finish;
	}
	base_hash = br_surface_sample(sdev->screen_base.vaddr_iomem, BR_PRIMARY_PITCH);
	extra = ioremap_wc(BR_PRIMARY_ADDRESS + BR_PRIMARY_BYTES, BR_EXTRA_BYTES);
	if (extra)
		snapshot = kvmalloc(BR_EXTRA_BYTES, GFP_KERNEL);
	if (snapshot) {
		br_read_extra(extra, snapshot);
		br_scan(snapshot, &pixels);
		signature = br_glyph_signature(&pixels);
		alpha = signature ? "signature-matched" : "signature-rejected";
		br_histogram(snapshot, &pixels, &histogram);
	} else {
		alpha = extra ? "no-scratch" : "surface-map-failed";
	}
	if (!matched)
		goto finish;
	/* The register handoff remains available on a matched hardware profile
	 * even if the secondary pixel format or glyph signature is unproved. */
	outcome = br_commit(&io, &miss);
	if (!strcmp(outcome, "applied")) {
		msleep(40);
		if (!br_profile(&io, &miss, true)) {
			outcome = "reasserted";
			goto finish;
		}
		outcome = "applied-stable";
		if (signature)
			alpha = br_make_transparent(&io, extra, snapshot, &changed);
	}
finish:
	length = scnprintf(sdev->br_status, sizeof(sdev->br_status),
		  "outcome=%s alpha=%s changed=%u bank=%u offset=%03x expected=%08x observed=%08x "
		  "base_sample=%08x extra_hash=%08x zero=%u yellow=%u other=%u alpha0=%u alpha255=%u "
		  "first=%08x xmin=%u ymin=%u xmax=%u ymax=%u runs=%u rows=%u%s hist_bins=%u hist_pixels=%u hist=",
		  outcome, alpha, changed, miss.bank, miss.offset, miss.expected, miss.observed,
		  base_hash, pixels.hash, pixels.clear, pixels.ink, pixels.other, pixels.alpha0,
		  pixels.alpha255, pixels.first, pixels.xmin, pixels.ymin, pixels.xmax, pixels.ymax,
		  pixels.runs, pixels.used_rows, sdev->br_observed, histogram.bins, histogram.pixels);
	if (!histogram.valid)
		length += scnprintf(sdev->br_status + length, sizeof(sdev->br_status) - length, "unavailable");
	for (i = 0; i < ARRAY_SIZE(histogram.top) && histogram.top[i].count; ++i)
		length += scnprintf(sdev->br_status + length, sizeof(sdev->br_status) - length,
				    "%s%08x:%u", i ? "/" : "", histogram.top[i].word, histogram.top[i].count);
	scnprintf(sdev->br_status + length, sizeof(sdev->br_status) - length, "\n");
	kvfree(snapshot);
	if (extra)
		iounmap(extra);
	br_unmap_banks(&maps);
}

static ssize_t bloodrose_display_handoff_show(struct device *dev,
					     struct device_attribute *attr, char *buf)
{
	struct simpledrm_device *sdev = dev_get_drvdata(dev);
	ssize_t result;

	mutex_lock(&sdev->br_lock);
	result = sysfs_emit(buf, "%s", sdev->br_status);
	mutex_unlock(&sdev->br_lock);
	return result;
}

static ssize_t bloodrose_display_handoff_store(struct device *dev,
					      struct device_attribute *attr,
					      const char *buf, size_t count)
{
	struct simpledrm_device *sdev = dev_get_drvdata(dev);
	ssize_t result;
	int idx;

	if (count != sizeof("takeover\n") - 1 || memcmp(buf, "takeover\n", count))
		return -EINVAL;
	if (task_pid_nr(current) != 1)
		return -EPERM;
	mutex_lock(&sdev->br_lock);
	if (sdev->br_done)
		result = -EALREADY;
	else if (!drm_dev_enter(&sdev->dev, &idx))
		result = -ENODEV;
	else {
		sdev->br_done = true;
		br_control_execute(sdev);
		drm_dev_exit(idx);
		result = count;
	}
	mutex_unlock(&sdev->br_lock);
	return result;
}
static DEVICE_ATTR(bloodrose_display_handoff, 0600, bloodrose_display_handoff_show,
		   bloodrose_display_handoff_store);
static struct attribute *br_control_attributes[] = {
	&dev_attr_bloodrose_display_handoff.attr, NULL
};
static const struct attribute_group br_control_group = { .attrs = br_control_attributes };

static void br_control_register(struct platform_device *pdev, struct simpledrm_device *sdev)
{
	if (sdev->mode.hdisplay != BR_PANEL_W || sdev->mode.vdisplay != BR_PANEL_H ||
	    sdev->pitch != BR_PRIMARY_PITCH || sdev->format->format != DRM_FORMAT_ARGB8888 ||
	    !sdev->screen_base.is_iomem || !br_cmdline_one(saved_command_line, "cph2205.recovery=") ||
	    !br_cmdline_one(saved_command_line, "cph2205.lkfb=") || !br_identity(pdev))
		return;
	mutex_init(&sdev->br_lock);
	strscpy(sdev->br_status, "outcome=idle\n", sizeof(sdev->br_status));
	if (devm_device_add_group(&pdev->dev, &br_control_group))
		dev_warn(&pdev->dev, "CPH2205 recovery display control unavailable\n");
}
