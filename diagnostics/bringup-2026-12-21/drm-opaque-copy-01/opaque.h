/* SPDX-License-Identifier: GPL-2.0-only */
#include <drm/drm_framebuffer.h>

/*
 * CPH2205 recovery only. The existing PID 1 display handoff enables
 * br_cadence_enabled only after the primary plane has been verified.
 * Leave every other mode, offset, source layout and damage rectangle
 * to drm_fb_blit. Never touch the final 32 bytes of any scanline.
 */
static noinline bool br_opaque_frame(struct simpledrm_device *sdev,
				    const struct drm_framebuffer *fb,
				    const struct iosys_map *src, const struct iosys_map *dst,
				    const struct drm_rect *damage, const struct drm_rect *clip)
{
	const u64 opaque = 0xff000000ff000000ULL;
	const u64 *line;
	u64 __iomem *out;
	unsigned int x, y;

	if (!READ_ONCE(sdev->br_cadence_enabled) ||
	    damage->x1 || damage->y1 || damage->x2 != 1080 || damage->y2 != 2400 ||
	    clip->x1 || clip->y1 || clip->x2 != 1080 || clip->y2 != 2400 ||
	    sdev->mode.hdisplay != 1080 || sdev->mode.vdisplay != 2400 ||
	    sdev->pitch != 4352 || sdev->format->format != DRM_FORMAT_ARGB8888 ||
	    !sdev->screen_base.is_iomem || !dst->is_iomem || !dst->vaddr_iomem ||
	    dst->vaddr_iomem != sdev->screen_base.vaddr_iomem ||
	    !IS_ALIGNED((unsigned long)dst->vaddr_iomem, 8) ||
	    fb->width != 1080 || fb->height != 2400 || fb->pitches[0] != 4320 ||
	    fb->offsets[0] || fb->modifier != DRM_FORMAT_MOD_LINEAR ||
	    fb->format->format != DRM_FORMAT_XRGB8888 || fb->format->num_planes != 1 ||
	    !fb->obj[0] || fb->obj[0]->import_attach || fb->obj[0]->size < 4320U * 2400U ||
	    src->is_iomem || !src->vaddr || !IS_ALIGNED((unsigned long)src->vaddr, 8))
		return false;

	/* As with arm64 __memcpy_toio, use aligned 64-bit I/O writes to WC
	 * memory. Fold the opaque-alpha transform into the same pass. Load
	 * four pairs first so each full row takes exactly 135 iterations.
	 */
	line = src->vaddr;
	out = dst->vaddr_iomem;
	for (y = 0; y < 2400; y++) {
		for (x = 0; x < 540; x += 4) {
			u64 a = line[x], b = line[x + 1];
			u64 c = line[x + 2], d = line[x + 3];

			__raw_writeq(a | opaque, out + x);
			__raw_writeq(b | opaque, out + x + 1);
			__raw_writeq(c | opaque, out + x + 2);
			__raw_writeq(d | opaque, out + x + 3);
		}
		line += 4320 / sizeof(*line);
		out += 4352 / sizeof(*out);
	}
	return true;
}
