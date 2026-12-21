// SPDX-License-Identifier: GPL-2.0-only
/* Same sequencer as the recovery module, no register access. */
#include <assert.h>
#include <stdbool.h>
#include <string.h>
#include <errno.h>
#include <stdio.h>
#include "lorne_domains.h"

struct mock {
	struct br_island b;
	unsigned int mem[BR_LIMIT], original[BR_LIMIT], writes, pauses, fail, guards;
	bool reject, bad_time;
};
static unsigned int rd(void *ctx, enum br_reg r)
{
	struct mock *m = ctx;
	assert(r >= 0 && r < BR_LIMIT);
	if (r >= BR_BG_STA) {
		assert((m->mem[BR_STATUS] & BR_MASK)==BR_MASK);
		assert((m->mem[BR_STATUS2] & BR_MASK)==BR_MASK);
		assert(!(m->mem[BR_PROT1] & BR_AXIS_1) && !(m->mem[BR_PROT2] & BR_AXIS_2));
	}
	if (m->fail == m->b.step) {
		switch (m->b.step) {
		case 11:case 21:case 31:case 41:case 72:case 82:case 92:case 102:
			if (r==BR_STATUS2) return m->mem[r]^BR_SPARE;
			break;
		case 22:case 23:case 32:case 42:
			if (r==BR_CON0+(m->b.step-10)/10)
				return m->mem[r] | (m->b.step==23 ? 0x2000:0x1000);
			break;
		case 81:case 91:case 101:
			if (r==BR_CON0+(m->b.step-70)/10) return m->mem[r]&~0x1000u;
			break;
		case 25:if (r==BR_PROT2) return BR_AXIS_2; break;
		case 26:if (r==BR_PROT1) return BR_AXIS_1; break;
		case 51:if (r==BR_BG_STA) return 1; break;
		case 60:if (r==BR_BG_STA) return 0; break;
		case 85:if (r==BR_ACK1) return 0; break;
		case 86:if (r==BR_ACK2) return 0; break;
		}
	}
	return m->mem[r];
}

static void wr(void *ctx, enum br_reg r, unsigned int v)
{
	struct mock *m=ctx;
	unsigned int *a=m->mem;
	m->writes++;
	if (r>=BR_CON0 && r<=BR_CON3) {
		unsigned int i=r-BR_CON0;
		unsigned int change=a[r]^v;
		assert(!(change & ~(0x1f | br_sram[i])));
		assert((a[BR_STATUS] & BR_MASK) == (br_expected(i) & BR_MASK) ||
		       (a[BR_STATUS] & BR_MASK) == (br_expected(i+1) & BR_MASK));
		if (i==1 && ((change & v & 0x300) || (change & ~v & BR_ON)))
			assert((a[BR_ACK1]&BR_AXIS_1)==BR_AXIS_1 && (a[BR_ACK2]&BR_AXIS_2)==BR_AXIS_2);
		if (change & v & (BR_ISO|BR_CDIS))
			assert((a[r] & (br_sram[i]<<4))==(br_sram[i]<<4));
		if ((change & BR_ON) && !(v & BR_ON))
			assert((v & (BR_RESET|BR_ISO|BR_CDIS))==(BR_ISO|BR_CDIS));
		if (v & BR_ON2) {
			if (v & BR_ON) a[BR_STATUS] |= br_mask[i];
		} else if (!(v & BR_ON)) {
			a[BR_STATUS] &= ~br_mask[i];
		}
		a[BR_STATUS2]=a[BR_STATUS];
		a[r]=(v&~(br_sram[i]<<4))|((v&br_sram[i])<<4);
		return;
	}
	switch (r) {
	case BR_SET1:case BR_CLR1:
		assert(v==BR_AXIS_1);
		if (r==BR_CLR1) assert(!(a[BR_PROT2] & BR_AXIS_2));
		if (r==BR_SET1) a[BR_PROT1]|=v; else a[BR_PROT1]&=~v;
		a[BR_ACK1]=a[BR_PROT1];
		break;
	case BR_SET2:case BR_CLR2:
		assert(v==BR_AXIS_2);
		if (r==BR_SET2) assert((a[BR_ACK1]&BR_AXIS_1)==BR_AXIS_1);
		if (r==BR_SET2) a[BR_PROT2]|=v; else a[BR_PROT2]&=~v;
		a[BR_ACK2]=a[BR_PROT2];
		break;
	case BR_BG_SET:case BR_BG_CLR:
		assert(v==1 && (a[BR_STATUS]&BR_MASK)==BR_MASK);
		if (r==BR_BG_SET) a[BR_BG_STA]|=1; else a[BR_BG_STA]&=~1u;
		break;
	default:assert(0);
	}
}
static void delay(void *ctx)
{
	struct mock *m=ctx;
	m->pauses++;
	assert(m->pauses<=BR_ATTEMPTS);
}
static int guard(void *ctx)
{
	struct mock *m=ctx;
	++m->guards;
	return m->reject || (m->bad_time && m->guards>1) ? -ERANGE : 0;
}
static void init(struct mock *m)
{
	memset(m,0,sizeof(*m));
	m->b=(struct br_island){ .ctx=m,.rd=rd,.wr=wr,.delay=delay,.rails_ok=guard };
	for (int i=0;i<BR_LIMIT;i++)m->mem[i]=0x82000000;
	m->mem[BR_STATUS]=m->mem[BR_STATUS2]=BR_SPARE|0x82000000;
	m->mem[BR_CON0]|=0x312;
	for (int i=1;i<4;i++)m->mem[BR_CON0+i]|=0x3312;
	m->mem[BR_ACK1]|=0x180000;
	m->mem[BR_BG_STA]|=1;
	memcpy(m->original,m->mem,sizeof(m->mem));
}
static void preserved(struct mock *m)
{
	assert(!m->b.active && !m->b.uncertain && !m->b.gate_owned && !m->b.ready);
	for (int i=BR_STATUS;i<=BR_CON3;i++) assert(m->mem[i]==m->original[i]);
	assert(m->mem[BR_BG_STA]==m->original[BR_BG_STA]);
	assert((m->mem[BR_PROT1]&~BR_AXIS_1)==m->original[BR_PROT1]);
	assert((m->mem[BR_PROT2]&~BR_AXIS_2)==m->original[BR_PROT2]);
}
int main(void)
{
	struct mock m;
	unsigned int errors=0, rejections=0;
	init(&m);
	for (int i=0;i<1000;i++) {
		assert(br_island_on(&m.b)==0 && m.b.ready && m.b.active==4);
		assert(br_island_on(&m.b)==-EBUSY && m.b.ready);
		assert(br_island_off(&m.b)==0);
		assert(br_island_off(&m.b)==0);
		preserved(&m);
	}
	init(&m);
	m.mem[BR_BG_STA]&=~1u;
	m.original[BR_BG_STA]&=~1u;
	assert(!br_island_on(&m.b) && !m.b.gate_owned);
	assert(!br_island_off(&m.b));
	preserved(&m);
	init(&m);
	m.reject=true;
	assert(br_island_on(&m.b)==-ERANGE && m.writes==0);
	init(&m);
	m.bad_time=true;
	assert(br_island_on(&m.b)==-ERANGE);
	preserved(&m);
	unsigned int regs[]={BR_STATUS,BR_STATUS2,BR_CON0,BR_CON1,BR_CON2,BR_CON3,BR_PROT1,BR_PROT2,BR_ACK1,BR_ACK2};
	unsigned int masks[]={BR_MASK|BR_SPARE,BR_MASK|BR_SPARE,31,0x331f,0x111f,0x111f,BR_AXIS_1,BR_AXIS_2,BR_AXIS_1,BR_AXIS_2};
	for (unsigned i=0;i<sizeof(regs)/sizeof(*regs);i++) {
		for (unsigned int bit=1;bit;bit<<=1) {
			if (!(masks[i]&bit)) continue;
			init(&m);
			m.mem[regs[i]]^=bit;
			assert(br_island_on(&m.b)<0 && !m.writes);
			rejections++;
		}
	}
	unsigned int failures[]={11,21,22,23,25,26,31,32,41,42,51,60,101,102,91,92,85,86,81,82,72};
	for (unsigned i=0;i<sizeof(failures)/sizeof(*failures);i++) {
		init(&m);
		m.fail=failures[i];
		if (m.fail<60) {
			assert(br_island_on(&m.b)<0);
			if (!m.b.uncertain) preserved(&m);
		} else {
			assert(!br_island_on(&m.b));
			assert(br_island_off(&m.b)<0);
			assert(m.b.active);
		}
		assert(m.b.fault==m.fail && m.pauses==BR_ATTEMPTS && !m.b.ready);
		if (m.b.uncertain) {
			unsigned int w=m.writes;
			assert(br_island_off(&m.b)<0 && w==m.writes);
		}
		errors++;
	}
	printf("{\"cycles\":1000,\"entry_rejections\":%u,\"poll_timeouts\":%u,\"guard_errors\":2}\n",rejections,errors);
	return 0;
}
