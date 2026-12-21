/* SPDX-License-Identifier: GPL-2.0-only */
/* MT6779 MFG subset. Callers must hold exclusive ownership of the rail, clock
 * and domain policy. Never remove a parent while a child's state is uncertain.
 * Source: clk-mt6779-pg.c (OPPO 235dfa34) and the CPH2205 F.72 status masks.
 * No undocumented register writes, PLL changes, SPM unlocks or shared-rail changes.
 */
#ifndef BR_LORNE_DOMAINS_H
#define BR_LORNE_DOMAINS_H
#define BR_BIT(n) (1u << (n))
#define BR_RESET BR_BIT(0)
#define BR_ISO BR_BIT(1)
#define BR_ON BR_BIT(2)
#define BR_ON2 BR_BIT(3)
#define BR_CDIS BR_BIT(4)
#define BR_AXIS_1 0x00380000u
#define BR_AXIS_2 0x00600000u
#define BR_SPARE 0x00800000u
#define BR_MASK 0x00500090u
#define BR_ATTEMPTS 1000u

enum br_reg {
	BR_STATUS, BR_STATUS2, BR_CON0, BR_CON1, BR_CON2, BR_CON3,
	BR_PROT1, BR_ACK1, BR_SET1, BR_CLR1,
	BR_PROT2, BR_ACK2, BR_SET2, BR_CLR2,
	BR_BG_STA, BR_BG_SET, BR_BG_CLR, BR_LIMIT
};

struct br_island {
	void *ctx;
	unsigned int (*rd)(void *, enum br_reg);
	void (*wr)(void *, enum br_reg, unsigned int);
	void (*delay)(void *);
	int (*rails_ok)(void *);
	unsigned int active, peak, step, fault, last, polls;
	bool gate_owned, uncertain, ready;
};

static const unsigned int br_mask[] = {0x10, 0x80, 0x100000, 0x400000};
static const unsigned int br_sram[] = {0, 0x300, 0x100, 0x100};

static unsigned int br_read(struct br_island *b, enum br_reg r)
{
	return b->rd(b->ctx, r);
}
static void br_write(struct br_island *b, enum br_reg r, unsigned int bits)
{
	b->wr(b->ctx, r, bits);
}

static int br_wait(struct br_island *b, enum br_reg reg, unsigned int mask, unsigned int want)
{
	unsigned int n, a, other;
	for (n = 0; n < BR_ATTEMPTS; n++) {
		a = br_read(b, reg) & mask;
		other = reg == BR_STATUS ? br_read(b, BR_STATUS2) & mask : a;
		if (a == want && other == want)
			return 0;
		b->polls++;
		b->delay(b->ctx);
	}
	if (!b->fault) {
		b->fault = b->step;
		b->last = a == want ? other : a;
	}
	return -ETIMEDOUT;
}

static void br_control(struct br_island *b, unsigned int domain, unsigned int add, unsigned int remove)
{
	enum br_reg reg = (enum br_reg)(BR_CON0 + domain);
	unsigned int old = br_read(b, reg);
	br_write(b, reg, (old | add) & ~remove);
}

static unsigned int br_expected(unsigned int n)
{
	unsigned int result = BR_SPARE;
	while (n)
		result |= br_mask[--n];
	return result;
}

static int br_status(struct br_island *b, unsigned int count)
{
	unsigned int mask = BR_MASK | BR_SPARE;
	unsigned int want = br_expected(count);
	return (br_read(b, BR_STATUS) & mask) == want &&
	       (br_read(b, BR_STATUS2) & mask) == want ? 0 : -EIO;
}

static int br_quiescent(struct br_island *b)
{
	unsigned int i, v, m, p, q;
	if (b->uncertain || b->ready || b->gate_owned || b->active || br_status(b, 0))
		return -EBUSY;
	for (i = 0; i < 4; i++) {
		v = br_read(b, (enum br_reg)(BR_CON0 + i));
		m = br_sram[i] | (br_sram[i] << 4);
		if ((v & (0x1f | m)) != (BR_CDIS | BR_ISO | m))
			return -EPROTO;
	}
	p = br_read(b, BR_PROT1) & BR_AXIS_1;
	q = br_read(b, BR_PROT2) & BR_AXIS_2;
	/* Cold LK hand-off vs. a previously completed, protected power-down. */
	if (!p && !q) {
		if ((br_read(b, BR_ACK1) & BR_AXIS_1) != 0x180000 ||
		    (br_read(b, BR_ACK2) & BR_AXIS_2))
			return -EPROTO;
	} else if (p != BR_AXIS_1 || q != BR_AXIS_2 ||
		   (br_read(b, BR_ACK1) & BR_AXIS_1) != BR_AXIS_1 ||
		   (br_read(b, BR_ACK2) & BR_AXIS_2) != BR_AXIS_2) {
		return -EPROTO;
	}
	return b->rails_ok(b->ctx);
}

static int br_unprotect(struct br_island *b)
{
	int ret;
	b->step = 25;
	br_write(b, BR_CLR2, BR_AXIS_2);
	ret = br_wait(b, BR_PROT2, BR_AXIS_2, 0);
	if (ret)
		return ret;
	b->step = 26;
	br_write(b, BR_CLR1, BR_AXIS_1);
	return br_wait(b, BR_PROT1, BR_AXIS_1, 0);
}

static int br_protect(struct br_island *b)
{
	int ret;
	b->step = 85;
	br_write(b, BR_SET1, BR_AXIS_1);
	ret = br_wait(b, BR_ACK1, BR_AXIS_1, BR_AXIS_1);
	if (ret || (br_read(b, BR_PROT1) & BR_AXIS_1) != BR_AXIS_1)
		return ret ? ret : -EIO;
	b->step = 86;
	br_write(b, BR_SET2, BR_AXIS_2);
	ret = br_wait(b, BR_ACK2, BR_AXIS_2, BR_AXIS_2);
	if (ret || (br_read(b, BR_PROT2) & BR_AXIS_2) != BR_AXIS_2)
		return ret ? ret : -EIO;
	return 0;
}

static int br_up_domain(struct br_island *b, unsigned int i)
{
	unsigned int bit, base = 10 + i * 10;
	enum br_reg reg = (enum br_reg)(BR_CON0 + i);
	int ret;
	b->step = base;
	if (br_status(b, i))
		return -EIO;
	b->uncertain = true;
	br_control(b, i, BR_ON, 0);
	br_control(b, i, BR_ON2, 0);
	b->step = base + 1;
	ret = br_wait(b, BR_STATUS, BR_MASK | BR_SPARE, br_expected(i + 1));
	if (ret)
		return ret;
	br_control(b, i, 0, BR_CDIS);
	br_control(b, i, 0, BR_ISO);
	br_control(b, i, BR_RESET, 0);
	b->active = i + 1;
	b->peak = b->active;
	b->uncertain = false;
	for (bit = 0x100; bit & br_sram[i]; bit <<= 1) {
		b->step = base + (bit == 0x100 ? 2 : 3);
		br_control(b, i, 0, bit);
		ret = br_wait(b, reg, bit << 4, 0);
		if (ret)
			return ret;
	}
	b->step = base + 4;
	if ((br_read(b, reg) & (0x1f | br_sram[i])) != (BR_ON | BR_ON2 | BR_RESET))
		return -EIO;
	return i == 1 ? br_unprotect(b) : 0;
}

static int br_down_domain(struct br_island *b, unsigned int i)
{
	enum br_reg reg = (enum br_reg)(BR_CON0 + i);
	unsigned int base = 70 + i * 10;
	int ret;
	b->step = base;
	if (br_status(b, i + 1))
		return -EIO;
	if (i == 1) {
		ret = br_protect(b);
		if (ret)
			return ret;
	}
	if (br_sram[i]) {
		b->step = base + 1;
		br_control(b, i, br_sram[i], 0);
		ret = br_wait(b, reg, br_sram[i] << 4, br_sram[i] << 4);
		if (ret)
			return ret;
	}
	b->uncertain = true;
	br_control(b, i, BR_ISO, 0);
	br_control(b, i, BR_CDIS, 0);
	br_control(b, i, 0, BR_RESET);
	br_control(b, i, 0, BR_ON);
	br_control(b, i, 0, BR_ON2);
	b->step = base + 2;
	ret = br_wait(b, BR_STATUS, BR_MASK | BR_SPARE, br_expected(i));
	if (ret)
		return ret;
	b->active = i;
	b->uncertain = false;
	return 0;
}

static int br_island_off(struct br_island *b)
{
	int ret;
	if (b->uncertain)
		return -EIO;
	b->ready = false;
	if (b->gate_owned) {
		b->step = 60;
		if (br_status(b, 4))
			return -EIO;
		br_write(b, BR_BG_SET, 1);
		ret = br_wait(b, BR_BG_STA, 1, 1);
		if (ret)
			return ret;
		b->gate_owned = false;
	}
	while (b->active) {
		ret = br_down_domain(b, b->active - 1);
		if (ret)
			return ret;
	}
	b->step = 110;
	return br_status(b, 0);
}

static int br_island_on(struct br_island *b)
{
	unsigned int i;
	int ret, rollback;
	b->step = 1;
	ret = br_quiescent(b);
	if (ret)
		return ret;
	for (i = 0; i < 4; i++) {
		ret = br_up_domain(b, i);
		if (ret)
			goto failed;
	}
	b->step = 50;
	ret = b->rails_ok(b->ctx);
	if (ret)
		goto failed;
	ret = br_status(b, 4);
	if (ret)
		goto failed;
	if ((br_read(b, BR_PROT1) & BR_AXIS_1) || (br_read(b, BR_PROT2) & BR_AXIS_2)) {
		ret = -EIO;
		goto failed;
	}
	b->step = 51;
	if (br_read(b, BR_BG_STA) & 1) {
		b->gate_owned = true;
		br_write(b, BR_BG_CLR, 1);
		ret = br_wait(b, BR_BG_STA, 1, 0);
		if (ret)
			goto failed;
	}
	b->step = 52;
	ret = br_status(b, 4);
	if (!ret) {
		b->ready = true;
		return 0;
	}
failed:
	if (!b->fault)
		b->fault = b->step;
	rollback = br_island_off(b);
	return rollback ? rollback : ret;
}
#endif
