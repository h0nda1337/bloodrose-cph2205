/* SPDX-License-Identifier: GPL-2.0-only */
static_assert(BR_MOVIE_MAX == BR_PHASE_MAX);
static_assert(sizeof(struct br_movie_report) == 144);
static_assert(BR_MOVIE_OFFSET >= 4 + BR_CADENCE_CAP * 21);
static_assert(BR_MOVIE_OFFSET + sizeof(struct br_movie_report) <= BR_PHASE_OFFSET);
static struct br_movie_report br_movie;

/* Sample only after br_opaque_frame validated the complete XRGB source and
 * while the driver's CPU access is live. Never export sampled colors. The
 * lookup is a timing hint and must have no effect on presented pixels. */
static noinline __u8 br_movie_sample(const u32 *pixels)
{
	static const u64 signatures[102] = {
		/* BLOODROSE_LOCAL_SIGNATURES */
	};
	u64 hash = 14695981039346656037ULL;
	u32 lit = 0;
	unsigned int x, y;

	for (y = 75; y < 2400; y += 150) {
		for (x = 45; x < 1080; x += 90) {
			u32 rgb = READ_ONCE(pixels[y * 1080 + x]) & 0xffffff;

			lit |= rgb;
			hash = (hash ^ rgb) * 1099511628211ULL;
		}
	}
	if (!lit)
		return 103;
	for (x = 0; x < 102; x++)
		if (hash == signatures[x])
			return x + 1;
	return 0;
}
