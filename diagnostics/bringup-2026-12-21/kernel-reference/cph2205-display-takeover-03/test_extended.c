/* SPDX-License-Identifier: GPL-2.0-only */
#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#include <stdio.h>
#include <stdarg.h>
typedef uint16_t u16;
typedef uint32_t u32;
typedef uint64_t u64;
#define ARRAY_SIZE(a) (sizeof(a)/sizeof((a)[0]))
#define __iomem
#define GFP_KERNEL 0
#define BIT(i) (1U << (i))
#define kvmalloc_array(n,s,flags) calloc(n,s)
#define kvfree(p) free(p)
#define cond_resched() ((void)0)
#define swap(a,b) do { __typeof__(a) old = a; a=b; b=old; } while(0)
#include "profile.h"
#include "glyph.h"
#include "histogram.h"
#include "register-model.h"
struct br_maps { void *bank[BR_BANKS]; };
struct fixture_binding { unsigned long address; };
static const struct fixture_binding br_bindings[]={{0},{0},{0},{0x1400a000}};
static u32 mmio[4][1024];
static bool third_claimed, held, allowed_claim;
static unsigned third_reads, forbidden;
static void *request_mem_region(unsigned addr, size_t n, const char *label)
{
	(void)label;
	assert(!third_claimed && addr==0x1400a000 && n==4096);
	third_claimed=true;
	held=allowed_claim;
	return held ? mmio[3] : NULL;
}
static void *ioremap(unsigned addr, size_t n)
{
	assert(held && addr==0x1400a000 && n==4096);
	return mmio[3];
}
static void iounmap(void *p) { assert(p==mmio[3] && held); }
static void release_mem_region(unsigned addr, size_t n)
{
	assert(addr==0x1400a000 && n==4096 && held);
	held=false;
}
static u32 readl(void *p)
{
	const uintptr_t d=(uintptr_t)p-(uintptr_t)mmio;
	assert(d<sizeof(mmio) && !(d%4));
	size_t bank=d/4096;
	if (bank && (mmio[0][0x100/4] & BIT(19+bank))) ++forbidden;
	if (bank==3) { ++third_reads; assert(held); }
	return *(u32*)p;
}
static size_t scnprintf(char *buf, size_t max, const char *fmt,...)
{
	va_list args; va_start(args,fmt);
	int written=vsnprintf(buf,max,fmt,args);
	va_end(args);
	assert(written>=0 && (size_t)written<max);
	return written;
}
#define strscpy(buf,src,n) snprintf(buf,n,"%s",src)
#include "observe.h"

static void profiles(void)
{
	struct model m=initial(), exp;
	const struct br_io io={&m,mock_get,mock_write};
	struct br_mismatch miss={};
	const u32 formats[]={0x000031ff,0x000021ff};
	const u32 pitch_hi[]={0,0x10000000,0x21ff0000,0x11ff0000,0xabcd0000};
	const u32 wrong[]={0x21fe,0x31fd,0x121ff,0x41ff,0x010021ff,0x2fff};
	assert(br_surface_range(0x76520000,10444800,0x22e0000,0x22e0000));
	for(size_t f=0;f<ARRAY_SIZE(formats);++f)
		for(size_t p=0;p<ARRAY_SIZE(pitch_hi);++p) {
			m=initial(); m.banks[BR_BASE][0x030/4]=formats[f];
			m.banks[BR_BASE][0x044/4]=pitch_hi[p] | 4352;
			exp=m; exp.banks[BR_OVL][0x02c/4]=0x10;
			assert(br_profile(&io,&miss,false));
			assert(!strcmp(br_commit(&io,&miss),"applied") && m.writes==1);
			assert(br_profile(&io,&miss,true));
			assert(!memcmp(m.banks,exp.banks,sizeof(m.banks)));
		}
	for(size_t i=0;i<ARRAY_SIZE(wrong);++i) {
		m=initial(); m.banks[BR_BASE][0x030/4]=wrong[i];
		assert(!br_profile(&io,&miss,false) && miss.bank==BR_BASE && miss.offset==0x030);
		assert(!strcmp(br_commit(&io,&miss),"source-changed") && !m.writes);
	}
	for(unsigned field=0;field<3;++field) {
		m=initial();
		if(field==0) m.banks[BR_BASE][0x044/4]^=1;
		if(field==1) m.banks[BR_OVL][0x064/4]^=BIT(28);
		if(field==2) m.banks[BR_OVL][0x050/4]=0x31ff;
		assert(!br_profile(&io,&miss,false) && !m.writes);
	}
}

static void snapshots(void)
{
	struct br_maps maps={ {mmio[0],mmio[1],mmio[2]} };
	struct model m=initial();
	memcpy(mmio,m.banks,sizeof(m.banks));
	char out[1250]={};
	br_capture_banks(&maps,out,sizeof(out));
	assert(strstr(out," b0l1=000021ff:76f16000:09600438:00000000:21ff10e0"));
	assert(strstr(out," b1l0=000031ff:76520000:09600438:00000000:21ff1100"));
	assert(strstr(out," b2=gated") && !third_reads && !third_claimed);
	for(unsigned j=1;j<=3;++j) {
		mmio[j][0x00c/4]=1;
		mmio[j][0x02c/4]=15;
		mmio[j][0x324/4]=7;
	}
	mmio[0][0x100/4]=0; allowed_claim=true;
	br_capture_banks(&maps,out,sizeof(out));
	assert(strstr(out,"b0l3=") && strstr(out,"b0e2=") && strstr(out,"b1e2=") &&
	       strstr(out,"b2e2=") && !strstr(out,"b1l2=") && !strstr(out,"b2l2="));
	assert(third_reads==30 && !held && !forbidden && strlen(out)<1250);
	printf("max_active_register_snapshot_bytes=%zu ",strlen(out));
	third_claimed=false; allowed_claim=false;
	br_capture_banks(&maps,out,sizeof(out));
	assert(strstr(out," b2=unmapped") && third_reads==30 && !forbidden);
	maps.bank[0]=NULL;
	br_capture_banks(&maps,out,sizeof(out));
	assert(!strcmp(out," cg=unmapped"));
}

static void color_counts(void)
{
	const u32 n=BR_PANEL_W*BR_PANEL_H;
	u32 *p=calloc(n,4); assert(p);
	struct br_glyph_stats s;
	struct br_histogram h={};
	for(u32 i=0;i<1200;++i) p[10000+i%1200]=BR_GLYPH_WORD;
	br_scan(p,&s); br_histogram(p,&s,&h);
	assert(!br_glyph_signature(&s) && h.valid && h.bins==2 && h.pixels==n);
	assert(h.top[0].word==0 && h.top[0].count==n-1200);
	assert(h.top[1].word==BR_GLYPH_WORD && h.top[1].count==1200 && p[10030]==BR_GLYPH_WORD);
	memset(&h,0,sizeof(h));
	/* Wrap and equal-count ordering, including the largest unsigned color. */
	u32 freq[260]={};
	for(u32 i=0;i<n;++i) { u32 k=i%260; ++freq[k]; p[i]=k==259 ? UINT32_MAX : k*0x10203; }
	br_scan(p,&s); br_histogram(p,&s,&h);
	assert(h.valid && h.bins==260 && h.pixels==n);
	for(u32 i=0;i<4;++i) assert(h.top[i].word==i*0x10203 && h.top[i].count==freq[i]);
	memset(&h,0,sizeof(h)); memset(p,0,n*4);
	for(u32 i=0;i<200;++i) p[i]=UINT32_MAX;
	for(u32 i=200;i<300;++i) p[i]=0xff00ffff;
	br_scan(p,&s); br_histogram(p,&s,&h);
	assert(h.bins==3 && h.top[0].count==n-300 && h.top[1].word==UINT32_MAX &&
	       h.top[1].count==200 && h.top[2].word==0xff00ffff && h.top[2].count==100);
	free(p);
}
int main(void) {
	profiles(); snapshots(); color_counts();
	puts("profile_cases=19 active_layers=17 histograms=exact gated_reads=0");
}
