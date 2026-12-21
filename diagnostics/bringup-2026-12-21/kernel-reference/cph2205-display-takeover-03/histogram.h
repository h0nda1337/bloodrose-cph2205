/* SPDX-License-Identifier: GPL-2.0-only */
struct br_color_count { u32 word, count; };
struct br_histogram {
	struct br_color_count top[4];
	u32 bins, pixels;
	bool valid;
};

static void br_add_color(struct br_histogram *h, u32 word, u32 count)
{
	struct br_color_count item = { word, count };
	unsigned int i;

	if (!count)
		return;
	++h->bins;
	h->pixels += count;
	for (i = 0; i < ARRAY_SIZE(h->top); ++i) {
		struct br_color_count prior = h->top[i];

		if (item.count > prior.count ||
		    (item.count == prior.count && item.word < prior.word)) {
			h->top[i] = item;
			item = prior;
		}
	}
}

/* The strictly accepted two-color source remains in its original order.
 * When other words occur, the text-only RAM operation is already forbidden.
 * Sort only the nonzero words of that private snapshot, without touching the
 * scanout. Counts and the four most frequent words are exact even if every
 * nonzero word differs; no image data leaves the device. */
static void br_histogram(u32 *snapshot, const struct br_glyph_stats *s, struct br_histogram *h)
{
	u32 *scratch, *src, *dst;
	size_t i, end, used = 0;
	unsigned int shift;

	if (!s->other) {
		br_add_color(h, 0, s->clear);
		br_add_color(h, BR_GLYPH_WORD, s->ink);
		h->valid = true;
		return;
	}
	for (i = 0; i < BR_PANEL_W * BR_PANEL_H; ++i)
		if (snapshot[i])
			snapshot[used++] = snapshot[i];
	scratch = kvmalloc_array(used, sizeof(u32), GFP_KERNEL);
	if (!scratch)
		return;
	br_add_color(h, 0, s->clear);
	src = snapshot;
	dst = scratch;
	for (shift = 0; shift < 32; shift += 8) {
		u32 start[256] = {};
		u32 cumulative = 0;

		for (i = 0; i < used; ++i)
			++start[(src[i] >> shift) & 255];
		for (i = 0; i < ARRAY_SIZE(start); ++i) {
			u32 count = start[i];

			start[i] = cumulative;
			cumulative += count;
		}
		for (i = 0; i < used; ++i)
			dst[start[(src[i] >> shift) & 255]++] = src[i];
		swap(src, dst);
		cond_resched();
	}
	for (i = 0; i < used; i = end) {
		for (end = i + 1; end < used && src[end] == src[i]; ++end)
			;
		br_add_color(h, src[i], end - i);
	}
	h->valid = true;
	kvfree(scratch);
}
