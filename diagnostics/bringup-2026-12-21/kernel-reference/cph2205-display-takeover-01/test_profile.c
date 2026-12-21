/* SPDX-License-Identifier: GPL-2.0-only */
#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
typedef uint16_t u16;
typedef uint32_t u32;
typedef uint64_t u64;
#define ARRAY_SIZE(a) (sizeof(a) / sizeof((a)[0]))
#include "profile.h"

struct model {
	u32 banks[3][1024];
	int writes, reads, inject_read;
	u32 flip;
	bool ignore_write;
};

static u32 mock_get(void *arg, enum br_bank bank, u16 offset)
{
	struct model *m = arg;
	u32 value;

	assert(bank < BR_BANKS && !(offset % 4) && offset < 4096);
	if (bank != BR_MM)
		assert((m->banks[BR_MM][0x100/4] & 0x700000U) == 0x400000U);
	value = m->banks[bank][offset/4];
	return ++m->reads == m->inject_read ? value ^ m->flip : value;
}

static void mock_write(void *arg, u32 value)
{
	struct model *m = arg;

	assert(!m->writes++ && value == 0x10);
	assert(m->banks[BR_OVL][0x02c/4] == 0x12);
	if (!m->ignore_write)
		m->banks[BR_OVL][0x02c/4] = value;
}

static struct model initial(void)
{
	struct model m = {};
	unsigned bank;

	m.banks[BR_MM][0x100/4] = 0x334fffe0;
	for (bank = BR_OVL; bank <= BR_BASE; ++bank) {
		m.banks[bank][0x00c/4] = 1;
		m.banks[bank][0x020/4] = 0x09600438;
		m.banks[bank][0x024/4] = 0x07000001;
	}
	m.banks[BR_OVL][0x02c/4] = 0x12;
	m.banks[BR_OVL][0x050/4] = 0x21ff;
	m.banks[BR_OVL][0xf60/4] = 0x76f16000;
	m.banks[BR_OVL][0x058/4] = 0x09600438;
	m.banks[BR_OVL][0x064/4] = 0x21ff10e0;
	m.banks[BR_BASE][0x02c/4] = 1;
	m.banks[BR_BASE][0x030/4] = 0x31ff;
	m.banks[BR_BASE][0xf40/4] = 0x76520000;
	m.banks[BR_BASE][0x038/4] = 0x09600438;
	m.banks[BR_BASE][0x044/4] = 0x21ff1100;
	return m;
}

int main(void)
{
	struct model m = initial(), expected;
	struct br_mismatch miss = {};
	const struct br_io io = { &m, mock_get, mock_write };
	const u32 minimum = 10444800 + 10368000;
	int i, checks;

	assert(br_surface_range(0x76520000, 10444800, 0x22e0000, 0x22e0000));
	assert(br_surface_range(0x76520000, 10444800, minimum, minimum));
	assert(!br_surface_range(0x76521000, 10444800, minimum, minimum));
	assert(!br_surface_range(0x76520000, 10444799, minimum, minimum));
	assert(!br_surface_range(0x76520000, 10444800, minimum-1, minimum));
	assert(!br_surface_range(0x76520000, 10444800, minimum, minimum-1));
	assert(!br_surface_range(UINT64_MAX-8, 10444800, minimum, minimum));
	assert(br_profile(&io, &miss, false));
	checks = m.reads;
	assert(checks == 21 && !m.writes);
	assert(!strcmp(br_commit(&io, &miss), "applied") && m.writes == 1);
	assert(br_profile(&io, &miss, true));
	expected = initial();
	expected.banks[BR_OVL][0x02c/4] = 0x10;
	assert(!memcmp(m.banks, expected.banks, sizeof(m.banks)));
	/* A second request must not write again. */
	assert(!strcmp(br_commit(&io, &miss), "source-changed") && m.writes == 1);
	/* Flip every matched sample, including the last independent source read. */
	for (i = 1; i <= checks + 1; ++i) {
		m = initial();
		m.inject_read = i;
		m.flip = i == 1 ? 1U << 20 : 1U;
		assert(!strcmp(br_commit(&io, &miss), "source-changed") && !m.writes);
	}
	m = initial();
	m.ignore_write = true;
	assert(!strcmp(br_commit(&io, &miss), "readback-mismatch") && m.writes == 1);
	m = initial();
	m.banks[BR_MM][0x100/4] = 0x700000;
	assert(!br_profile(&io, &miss, false) && m.reads == 1 && !m.writes);
	m = initial();
	/* Unrelated gate bits can differ. The three relevant bits cannot. */
	m.banks[BR_MM][0x100/4] ^= 0x8000;
	assert(br_profile(&io, &miss, false));
	assert(!strcmp(br_commit(&io, &miss), "applied"));
	m.banks[BR_OVL][0x02c/4] = 0x12;
	assert(!br_profile(&io, &miss, true) && m.writes == 1);
	printf("profile_reads=%d rejected_prewrite_changes=%d exact_writes=1\n", checks, checks+1);
	return 0;
}
