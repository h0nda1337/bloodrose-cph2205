/* SPDX-License-Identifier: GPL-2.0-only */

static int last_error, last_reads;
static unsigned char last_data;
static unsigned int bus_log[24], bus_n, live_events;
static bool trace_on;
static void trace_begin(void)
{
	assert(!trace_on);
	live_events = test_dev.events;
	bus_n = 0;
	trace_on = true;
}

static void trace_check(const unsigned int *expected, unsigned int n)
{
	assert(trace_on && n == bus_n);
	assert(!memcmp(bus_log, expected, n * sizeof(*expected)));
	trace_on = false;
}

#define EXPECT_ORDER(...) do { \
	const unsigned int expected[] = { __VA_ARGS__ }; \
	trace_check(expected, sizeof(expected)/sizeof(*expected)); \
} while (0)

/* Pack the register and read length only, never a contact payload. */
static void trace_message(struct i2c_msg *msg)
{
	if (trace_on) {
		assert(bus_n < sizeof(bus_log) / sizeof(bus_log[0]));
		assert(live_events == (unsigned int)test_dev.events);
		bus_log[bus_n++] = ((unsigned int)msg[0].buf[0] << 8) | msg[1].len;
	}
}
