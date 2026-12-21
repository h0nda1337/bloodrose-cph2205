// SPDX-License-Identifier: GPL-2.0-only
/* Tests only headers, with synthetic, non-executable layout data. */
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <assert.h>
#include "br_fw.h"

static void put32(unsigned char *p, unsigned int v)
{
	for (unsigned i = 0; i < 4; ++i)
		p[i] = (unsigned char)(v >> (8*i));
}
#define EXPECT(ptr, value, code) do { unsigned char save_[4]; \
	memcpy(save_, ptr, 4); put32(ptr, value); \
	assert(br_check_firmware(p,n)==code); memcpy(ptr, save_, 4); ++checks; } while (0)
int main(void)
{
	unsigned char input[2*BR_BLOCK+1]={0};
	unsigned char *p=input+1, *hdr=p+BR_BLOCK, *ph=p+52;
	unsigned char sh[64]={0};
	const size_t n=2*BR_BLOCK;
	unsigned checks=0;

	assert(br_check_firmware(NULL,n)==BR_FW_SIZE);
	assert(br_check_firmware(p,BR_MAX_FILE+1)==BR_FW_SIZE);
	assert(br_check_shader(NULL,24)==BR_SH_SIZE);
	assert(br_check_shader(sh,23)==BR_SH_SIZE);
	assert(br_check_shader(sh,BR_MAX_FILE+1)==BR_SH_SIZE);
	assert(br_check_shader(sh,sizeof(sh))==BR_SH_BOUNDS);
	put32(sh+20,24); put32(sh+8,40);
	assert(br_check_shader(sh,sizeof(sh))==BR_FW_OK);
	for (size_t len=0; len<sizeof(sh); ++len)
		assert(br_check_shader(sh,len)!=BR_FW_OK);
	put32(sh+8,41);
	assert(br_check_shader(sh,sizeof(sh))==BR_SH_BOUNDS);
	put32(sh+8,1); put32(sh+20,UINT32_MAX);
	assert(br_check_shader(sh,sizeof(sh))==BR_SH_BOUNDS);

	memcpy(p,"\177ELF\001\001\001",7);
	p[18]=8; p[28]=52; p[40]=52; p[42]=32; p[44]=1;
	put32(ph,1); put32(ph+4,84); put32(ph+16,8); put32(ph+20,16);
	put32(ph+8,0x1000);
	put32(hdr,1); put32(hdr+4,32); put32(hdr+8,6); put32(hdr+12,24);
	put32(hdr+16,(208u<<16)|504u); put32(hdr+20,(24u<<16)|50u);
	put32(hdr+24,BR_BLOCK);
	for (unsigned i=0; i<6; ++i) {
		unsigned char *e=hdr+32+24*i;
		put32(e,4+i); put32(e+4,i<3?1:2);
		put32(e+8,0x1000*(i+1)); put32(e+12,BR_BLOCK);
		put32(e+16,BR_BLOCK); put32(e+20,(i%3)*BR_BLOCK);
	}
	assert(br_check_firmware(p,n)==BR_FW_OK);
	for (size_t len=0;len<n;++len)
		assert(br_check_firmware(p,len)!=BR_FW_OK);
	EXPECT(p,0,BR_FW_ELF);
	EXPECT(p+18,183,BR_FW_ELF);
	EXPECT(p+28,UINT32_MAX,BR_FW_SEGMENTS);
	EXPECT(p+44,0xffff,BR_FW_SEGMENTS);
	EXPECT(ph,0,BR_FW_SEGMENTS);
	EXPECT(ph+4,UINT32_MAX,BR_FW_SEGMENTS);
	EXPECT(ph+16,20,BR_FW_SEGMENTS);
	EXPECT(ph+20,UINT32_MAX,BR_FW_SEGMENTS);
	EXPECT(hdr,2,BR_FW_INFO);
	EXPECT(hdr+4,64,BR_FW_INFO);
	EXPECT(hdr+8,9,BR_FW_INFO);
	EXPECT(hdr+12,32,BR_FW_INFO);
	EXPECT(hdr+16,503,BR_FW_BVNC);
	EXPECT(hdr+20,0,BR_FW_BVNC);
	EXPECT(hdr+24,16384,BR_FW_PAGE);
	EXPECT(hdr+32,3,BR_FW_LAYOUT);
	EXPECT(hdr+32,6,BR_FW_LAYOUT);
	EXPECT(hdr+36,3,BR_FW_LAYOUT);
	EXPECT(hdr+48,UINT32_MAX,BR_FW_LAYOUT);
	EXPECT(hdr+52,UINT32_MAX,BR_FW_LAYOUT);
	printf("{\"metadata_checks\":%u,\"truncations\":%u,\"real_firmware\":false}\n",
	       checks+9u, (unsigned)(n+sizeof(sh)));
	return 0;
}
