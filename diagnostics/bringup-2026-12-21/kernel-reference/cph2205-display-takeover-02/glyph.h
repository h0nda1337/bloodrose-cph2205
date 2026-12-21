/* SPDX-License-Identifier: GPL-2.0-only */
/* Strict two-color, binary-alpha signature. In this observed OVL profile
 * CLRFMT=2, BYTE_SWAP=0, AEN=1 and CONST_BLEND=0. On little-endian ARM64 the
 * candidate DRM ARGB8888 bytes for opaque yellow are 00 ff ff ff. */
#define BR_PANEL_W 1080U
#define BR_PANEL_H 2400U
#define BR_GLYPH_WORD 0xffffff00U
struct br_glyph_stats {
	u32 clear, ink, other, alpha0, alpha255, first, hash;
	u32 xmin, ymin, xmax, ymax, runs, used_rows;
};

static void br_scan(const u32 *pixels, struct br_glyph_stats *s)
{
	u32 x, y;

	*s = (struct br_glyph_stats){ .xmin = BR_PANEL_W, .ymin = BR_PANEL_H,
				     .hash = 2166136261U };
	for (y = 0; y < BR_PANEL_H; ++y) {
		bool previous = false;
		u32 prior_ink = s->ink;

		for (x = 0; x < BR_PANEL_W; ++x) {
			u32 p = pixels[y * BR_PANEL_W + x];
			bool ink = p == BR_GLYPH_WORD;

			s->hash = (s->hash ^ p) * 16777619U;
			s->alpha0 += (p >> 24) == 0;
			s->alpha255 += (p >> 24) == 255;
			if (!p)
				++s->clear;
			else if (ink)
				++s->ink;
			else
				++s->other;
			if (p && !s->first)
				s->first = p;
			if (ink) {
				if (!previous) ++s->runs;
				if (x < s->xmin) s->xmin = x;
				if (x > s->xmax) s->xmax = x;
				if (y < s->ymin) s->ymin = y;
				if (y > s->ymax) s->ymax = y;
			}
			previous = ink;
		}
		s->used_rows += s->ink != prior_ink;
	}
}

static bool br_glyph_signature(const struct br_glyph_stats *s)
{
	u32 width, height;

	/* The physical photo places the small yellow lines on the left, near
	 * mid-height. No other color, opaque background, decoration, or UI may
	 * share the layer. Reject edges/bounds outside the observed area. */
	if (s->ink < 50 || s->ink > 16000 || s->other ||
	    s->clear + s->ink != BR_PANEL_W * BR_PANEL_H ||
	    s->alpha0 != s->clear || s->alpha255 != s->ink ||
	    s->xmin > 40 || s->ymin < 800 || s->ymax > 1550 || s->xmax > 900 ||
	    s->runs < 30 || s->used_rows < 5)
		return false;
	width = s->xmax - s->xmin + 1;
	height = s->ymax - s->ymin + 1;
	return width >= 60 && height <= 180 && s->ink * 2 < width * height;
}
