/* SPDX-License-Identifier: GPL-2.0-only */
#ifndef MT6359_BATADC_SAMPLE_H
#define MT6359_BATADC_SAMPLE_H

#define MT6359_BATADC_RESULT        0x1088
#define MT6359_BATADC_REQUEST       0x1108
#define MT6359_BATADC_READY         BIT(15)
#define MT6359_BATADC_MAX_RAW       (MT6359_BATADC_READY - 1)
#define MT6359_BATADC_FULL_SCALE_MV 6300  /* 1800 mV reference, divider 7:2 */

/* One on-demand BATADC request. Poll only its result. The stock MT6359
 * on this board uses a write-one conversion request and a 128-sample wait.
 */
static int mt6359_batadc_sample(struct regmap *map, unsigned int *raw)
{
	unsigned int result;
	int ret;

	ret = regmap_write(map, MT6359_BATADC_REQUEST, BIT(0));
	if (ret)
		return ret;

	usleep_range(1280, 1290);
	ret = regmap_read_poll_timeout(map, MT6359_BATADC_RESULT, result,
				      result & MT6359_BATADC_READY, 100, 32000);
	if (ret)
		return ret;

	*raw = result & MT6359_BATADC_MAX_RAW;
	return 0;
}

static int mt6359_batadc_mv(unsigned int raw, int *mv)
{
	if (raw > MT6359_BATADC_MAX_RAW)
		return -ERANGE;

	*mv = raw * MT6359_BATADC_FULL_SCALE_MV / (MT6359_BATADC_MAX_RAW + 1);
	return 0;
}

#endif
