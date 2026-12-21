/* SPDX-License-Identifier: GPL-2.0-only */
#include <assert.h>
#include <ctype.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
typedef uint16_t u16;
typedef uint32_t u32;
typedef uint64_t u64;
#define ARRAY_SIZE(a) (sizeof(a)/sizeof((a)[0]))
#define __iomem
#define GFP_KERNEL 0
#define kmalloc(size, flags) malloc(size)
#define kfree(ptr) free(ptr)
#define cond_resched() ((void)0)
#define wmb() ((void)0)
#define memcpy_fromio(dst,src,n) memcpy(dst,src,n)
#include "profile.h"
#include "glyph.h"
#include "register-model.h"
static const char *skip_spaces(const char *s) { while (isspace(*s)) ++s; return s; }
static const void *bytes_not_equal(const void *buf, int c, size_t n)
{
	const unsigned char *p = buf;
	while (n--) { if (*p++ != c) return p - 1; }
	return NULL;
}
#define memchr_inv(buf,c,n) bytes_not_equal(buf,c,n)
static u32 *extra;
static unsigned writes, interference;
static u32 readl_relaxed(void *p)
{
	assert((u32*)p >= extra && (u32*)p < extra + BR_PANEL_W*BR_PANEL_H);
	if (interference && writes == interference) return 0x12345678;
	return *(u32*)p;
}
static void writel_relaxed(u32 v, void *p)
{
	assert(!v && (u32*)p >= extra && (u32*)p < extra + BR_PANEL_W*BR_PANEL_H);
	assert(*(u32*)p == BR_GLYPH_WORD);
	++writes;
	*(u32*)p = v;
}
#include "control-functions.h"
int main(void)
{
	const size_t count = BR_PANEL_W*BR_PANEL_H;
	u32 *original = calloc(count, sizeof(u32)), changed = 0;
	struct br_glyph_stats s;
	struct model m = initial();
	const struct br_io io = { &m, mock_get, mock_write };
	struct br_mismatch miss = {};
	unsigned x,y,ink=0;
	int n;
	const char *status;

	assert(br_surface_range(0x76520000, 10444800, 0x22e0000, 0x22e0000));
	assert(br_cmdline_one(" cph2205.lkfb=1  cph2205.recovery=1 ", "cph2205.lkfb="));
	assert(!br_cmdline_one("xcph2205.lkfb=1", "cph2205.lkfb="));
	assert(!br_cmdline_one("cph2205.lkfb=10", "cph2205.lkfb="));
	assert(!br_cmdline_one("cph2205.lkfb=1 cph2205.lkfb=0", "cph2205.lkfb="));
	assert(!br_cmdline_one(" cph2205.lkfb=1 cph2205.lkfb=1", "cph2205.lkfb="));
	extra = calloc(count, sizeof(u32));
	assert(extra && original);
	for (y=1100; y<1126; ++y)
		for (x=6; x<306; ++x)
			if (x%7 < 2) { original[y*BR_PANEL_W+x] = BR_GLYPH_WORD; ++ink; }
	br_scan(original,&s);
	assert(br_glyph_signature(&s) && s.ink == ink && s.clear == count-ink);
	/* Unknown byte order, opaque background, unexpected non-yellow pixel. */
	u32 rejected[] = {0xff000000, 0xff00ffff, 0xffff00ff, 0x00ffff00, 0x80ffff00, 0xffffffff};
	for (n=0; n<(int)ARRAY_SIZE(rejected); ++n) {
		original[count-1] = rejected[n];
		br_scan(original,&s);
		assert(!br_glyph_signature(&s));
	}
	original[count-1]=BR_GLYPH_WORD;
	br_scan(original,&s); assert(!br_glyph_signature(&s));
	original[count-1]=0;
	br_scan(original,&s); assert(br_glyph_signature(&s));
	struct br_glyph_stats bad=s;
	bad.runs=1; assert(!br_glyph_signature(&bad));
	bad=s; bad.ink=4; assert(!br_glyph_signature(&bad));
	bad=s; bad.xmin=41; assert(!br_glyph_signature(&bad));
	memcpy(extra,original,count*4);
	/* Contents match but the additional plane is still enabled: no write. */
	status=br_make_transparent(&io,extra,original,&changed);
	assert(!strcmp(status,"surface-changed") && !writes);
	assert(!strcmp(br_commit(&io,&miss),"applied"));
	extra[count-1]=0xabcdef01;
	status=br_make_transparent(&io,extra,original,&changed);
	assert(!strcmp(status,"surface-changed") && !writes);
	extra[count-1]=0;
	interference=2;
	status=br_make_transparent(&io,extra,original,&changed);
	assert(!strcmp(status,"partial-content-change") && writes==2 && changed==2);
	memcpy(extra,original,count*4);
	interference=changed=writes=0;
	status=br_make_transparent(&io,extra,original,&changed);
	assert(!strcmp(status,"transparent-verified") && changed==ink && writes==ink);
	assert(!bytes_not_equal(extra,0,count*4));
	br_scan(original,&s); assert(br_glyph_signature(&s) && s.ink==ink);
	free(original); free(extra);
	printf("verified_words=%zu glyphs_cleared=%u color_rejections=6 location_and_race_checks=passed\n",
		count,ink);
}
