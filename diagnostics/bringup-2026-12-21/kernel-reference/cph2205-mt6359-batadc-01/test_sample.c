/* SPDX-License-Identifier: GPL-2.0-only */
#include <assert.h>
#include <errno.h>
#include <limits.h>
#include <stdint.h>
#include <stdio.h>

#define BIT(n) (1U << (n))
struct regmap {
	int write_error;
	int read_error;
	unsigned int values[3];
	unsigned int count;
	unsigned int reads;
	unsigned int writes;
};
static unsigned int waits;
static int regmap_write(struct regmap *map, unsigned int address, unsigned int value)
{
	assert(address == 0x1108 && value == 1 && map->writes == 0);
	map->writes++;
	return map->write_error;
}
static void usleep_range(unsigned int from, unsigned int to)
{
	assert(from == 1280 && to == 1290);
	waits++;
}
static int read_result(struct regmap *map, unsigned int addr, unsigned int *val)
{
	assert(addr == 0x1088 && map->writes == 1 && waits == 1);
	if (map->read_error)
		return map->read_error;
	*val = map->values[map->reads++];
	return 0;
}
/* Deterministic stand-in for the kernel's poll primitive. Reuse the actual
 * driver's status predicate. Verify production polling and deadline arguments.
 */
#define regmap_read_poll_timeout(map, addr, val, ready, interval, timeout) \
	({ int rc = -ETIMEDOUT;                                            \
	   assert((interval) == 100 && (timeout) == 32000);                \
	   while ((map)->reads < (map)->count) {                           \
		   rc = read_result(map, addr, &(val));                        \
		   if (rc || (ready))                                          \
			   break;                                                  \
		   rc = -ETIMEDOUT;                                            \
	   }                                                               \
	   rc; })

#include "mt6359-batadc-sample.h"

static void acquisition(struct regmap map, int expected_error, unsigned int expected_raw,
			unsigned int expected_reads, unsigned int expected_waits)
{
	unsigned int raw = UINT_MAX;
	waits = 0;
	assert(mt6359_batadc_sample(&map, &raw) == expected_error);
	assert(raw == expected_raw && map.writes == 1 && map.reads == expected_reads);
	assert(waits == expected_waits);
}

int main(void)
{
	int mv = -1, previous = -1;
	unsigned int raw;
	for (raw = 0; raw < 32768; raw++) {
		uint64_t expected = (uint64_t)raw * 1800 * 7 / (32768 * 2);
		assert(mt6359_batadc_mv(raw, &mv) == 0 && mv == (int)expected);
		assert(mv >= previous);
		previous = mv;
	}
	assert(previous == 6299);
	assert(mt6359_batadc_mv(32768, &mv) == -ERANGE && mv == 6299);
	assert(mt6359_batadc_mv(UINT_MAX, &mv) == -ERANGE && mv == 6299);
	acquisition((struct regmap){ .write_error = -EIO }, -EIO, UINT_MAX, 0, 0);
	acquisition((struct regmap){ .read_error = -EREMOTEIO, .count = 1 },
		    -EREMOTEIO, UINT_MAX, 0, 1);
	acquisition((struct regmap){ .values = {123, 456, 789}, .count = 3 },
		    -ETIMEDOUT, UINT_MAX, 3, 1);
	acquisition((struct regmap){ .values = {789, 0x1100, 0xc000}, .count = 3 },
		    0, 0x4000, 3, 1);
	acquisition((struct regmap){ .values = {0x8000}, .count = 1 }, 0, 0, 1, 1);
	acquisition((struct regmap){ .values = {0xffff}, .count = 1 }, 0, 32767, 1, 1);
	puts("32768 conversions, 2 rejected codes, 6 acquisition cases passed");
}
