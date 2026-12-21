/* SPDX-License-Identifier: GPL-2.0-only */
/* Register profile observed on the CPH2205, EDK2 physical probe 36. */
#define BR_PRIMARY_ADDRESS 0x76520000U
#define BR_PRIMARY_PITCH   4352U
#define BR_EXTRA_PITCH     4320U
#define BR_PRIMARY_BYTES   (BR_PRIMARY_PITCH * 2400U)
#define BR_EXTRA_BYTES     (BR_EXTRA_PITCH * 2400U)
#define BR_OVL_SOURCE      0x02c

enum br_bank { BR_MM, BR_OVL, BR_BASE, BR_BANKS };
struct br_field {
	u16 offset;
	u32 value;
};
struct br_mismatch {
	u32 bank, offset, expected, observed;
};
struct br_io {
	void *context;
	u32 (*get)(void *, enum br_bank, u16);
	void (*set_source)(void *, u32);
};

static bool br_surface_range(u64 base, u64 resource_bytes, u64 tag_bytes, u64 reserve_bytes)
{
	return base == BR_PRIMARY_ADDRESS && resource_bytes == BR_PRIMARY_BYTES &&
	       tag_bytes <= reserve_bytes && tag_bytes >= BR_PRIMARY_BYTES + BR_EXTRA_BYTES;
}

static bool br_expect(const struct br_io *io, struct br_mismatch *miss,
		      enum br_bank bank, u16 offset, u32 mask, u32 expected)
{
	u32 observed = io->get(io->context, bank, offset);

	if ((observed & mask) == expected)
		return true;
	*miss = (struct br_mismatch){ bank, offset, expected, observed };
	return false;
}

static bool br_fields(const struct br_io *io, struct br_mismatch *miss,
		      enum br_bank bank, const struct br_field *fields, size_t count)
{
	size_t i;

	for (i = 0; i < count; ++i)
		if (!br_expect(io, miss, bank, fields[i].offset, ~0U, fields[i].value))
			return false;
	return true;
}

static bool br_profile(const struct br_io *io, struct br_mismatch *miss, bool retired)
{
	static const struct br_field common[] = {
		{0x00c, 1}, {0x324, 0}, {0x024, 0x07000001}, {0x020, 0x09600438}
	};
	static const struct br_field extra_l1[] = {
		{0x050, 0x000021ff}, {0xf60, BR_PRIMARY_ADDRESS + BR_PRIMARY_BYTES},
		{0x058, 0x09600438}, {0x05c, 0}, {0x064, 0x21ff10e0}
	};
	static const struct br_field base_l0[] = {
		{0xf40, BR_PRIMARY_ADDRESS}, {0x038, 0x09600438}, {0x03c, 0}
	};
	u32 control;
	/* Never touch the gated third bank, nor the L1 registers once inactive. */
	if (!br_expect(io, miss, BR_MM, 0x100, 0x00700000, 0x00400000))
		return false;
	if (!br_fields(io, miss, BR_OVL, common, ARRAY_SIZE(common)) ||
	    !br_expect(io, miss, BR_OVL, BR_OVL_SOURCE, ~0U, retired ? 0x10 : 0x12))
		return false;
	if (!retired && !br_fields(io, miss, BR_OVL, extra_l1, ARRAY_SIZE(extra_l1)))
		return false;
	if (!br_fields(io, miss, BR_BASE, common, ARRAY_SIZE(common)) ||
	    !br_expect(io, miss, BR_BASE, BR_OVL_SOURCE, ~0U, 1))
		return false;
	/* Exact 32-bit primary formats seen on this panel: EDK2 #36 and
	 * recovery #16. No other control bit or channel arrangement is admitted. */
	control = io->get(io->context, BR_BASE, 0x030);
	if (control != 0x000031ff && control != 0x000021ff) {
		*miss = (struct br_mismatch){ BR_BASE, 0x030, 0x000031ff, control };
		return false;
	}
	/* Linear OVL L_PITCH[15:0] is the byte stride. The packed upper
	 * bits (including CONST_BLEND) are not a stride extension. Primary
	 * blending is owned by firmware; this handoff never programs it. */
	return br_fields(io, miss, BR_BASE, base_l0, ARRAY_SIZE(base_l0)) &&
	       br_expect(io, miss, BR_BASE, 0x044, 0xffffU, BR_PRIMARY_PITCH);
}

static const char *br_commit(const struct br_io *io, struct br_mismatch *miss)
{
	/* Validate again after sampling the surfaces; compare the sole write
	 * target immediately beforehand. Clearing bit 1 retains the LC source. */
	if (!br_profile(io, miss, false) ||
	    !br_expect(io, miss, BR_OVL, BR_OVL_SOURCE, ~0U, 0x12))
		return "source-changed";
	io->set_source(io->context, 0x10);
	if (!br_expect(io, miss, BR_OVL, BR_OVL_SOURCE, ~0U, 0x10))
		return "readback-mismatch";
	return "applied";
}
