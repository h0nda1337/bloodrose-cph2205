// SPDX-License-Identifier: GPL-2.0-only
/* Host-only timing, bus order and regression tests through #31. No physical hardware access. */
#include <sched.h>

static atomic_bool done;
static atomic_uint nread, midrun;
static void check_stats(u32 *k)
{
	br_ft3518_status(k);
	assert(k[0] == 0x42525431 && k[1] == 2);
	assert(k[2] >= k[3] && k[2] - k[3] <= 1);
	assert(k[4] == k[5] + k[6] + k[10]);
	assert(k[5] >= k[14] && k[14] >= k[15] && k[6] >= k[7] && k[7] >= k[8]);
	assert(k[8] >= k[9] && k[8] - k[9] <= 1);
	assert(!!k[10] == !!k[11]);
	assert(k[12] <= 6 && k[13] <= 1);
}
static void *reader(void *arg)
{
	(void)arg;
	u32 now[16], prev[16] = {0};
	do {
		check_stats(now);
		for (int i = 0; i < 16; i++)
			assert(now[i] >= prev[i]);
		memcpy(prev, now, sizeof(prev));
		nread++;
		if (now[4] && now[4] < 40000)
			midrun++;
	} while (!done);
	return NULL;
}

static void check_additions(void)
{
	struct br_ft3518 *s;
	static const __u8 idle[15] = {255, 0, 255};
	static const __u8 reset[15] = {255, 255, 255};

	u32 k[16];
	static const __u8 z[62] = {0}, blank[62] = {[0] = 0x12, [1] = 0, [2 ... 61] = 255};
	__u8 miss[62];
	fresh();
	check_stats(k);
	for (int i = 2; i < 16; i++)
		assert(!k[i]);
	s = start();
	check_stats(k);
	assert(k[13] == 1 && k[2] == 1 && k[4] == 0);
	int start_reads = reads;
	for (int i = 0; i < 100; i++) {
		poll_one(s, z);
		poll_one(s, blank);
		poll_one(s, idle);
	}
	check_stats(k);
	assert(k[4] == 300 && k[5] == 300 && k[6] == 0 && k[10] == 0 && k[14] == 0 &&
	       k[15] == 0);
	assert(reads == 400 + start_reads && !logged && !test_dev.events && !first_errors);
	poll_one(s, down);
	poll_one(s, move);
	poll_one(s, up);
	check_stats(k);
	assert(k[4] == 303 && k[6] == 3 && k[7] == 2 && k[8] == 1 && k[9] == 1 &&
	       !test_dev.btn_touch);
	poll_one(s, down);
	poll_one(s, z);
	poll_one(s, blank);
	check_stats(k);
	assert(k[8] == 2 && k[9] == 1 && test_dev.btn_touch);
	poll_one(s, z);
	check_stats(k);
	assert(k[9] == 2 && !test_dev.btn_touch);
	poll_one(s, down);
	test_dev.close(&test_dev);
	check_stats(k);
	assert(k[3] == 1 && k[9] == 3 && !test_dev.btn_touch);
	assert(!test_dev.open(&test_dev));
	check_stats(k);
	assert(k[2] == 2);
	poll_one(s, down);
	tick(&s->expire);
	check_stats(k);
	assert(k[9] == 4 && !test_dev.btn_touch && k[12] == 3);
	stop(s);
	check_stats(k);
	assert(k[12] == 3 && k[13] == 1);
	for (int i = 0; i < 15; i++) {
		memcpy(miss, z, 62);
		miss[i] = 1;
		assert(br_ft_poll_idle(miss) == BR_FT_STANDARD);
		if (i > 0) {
			memcpy(miss, blank, 62);
			miss[i] = 1;
			assert(br_ft_poll_idle(miss) == BR_FT_STANDARD);
		}
	}
	for (int i = 0; i <= 255; i++) {
		memcpy(miss, blank, 62);
		miss[0] = i;
		assert(br_ft_poll_idle(miss) == (i == 255 ? BR_FT_STANDARD : BR_FT_EMPTY_PREFIX));
	}
	s = start();
	poll_one(s, down);
	memcpy(miss, z, 62);
	miss[3] = 1;
	for (int i = 0; i < 4; i++)
		poll_one(s, miss);
	check_stats(k);
	assert(k[10] == 4 && k[11] == EPROTO && k[12] == 1 && !k[14] && !k[15] && k[9] == 1);
	stop(s);
	s = start();
	poll_one(s, down);
	memcpy(miss, blank, 62);
	miss[14] = 0;
	for (int i = 0; i < 4; i++)
		poll_one(s, miss);
	check_stats(k);
	assert(k[10] == 4 && k[11] == EPROTO && k[12] == 1 && !k[14] && !k[15] && k[9] == 1);
	stop(s);
	s = start();
	poll_one(s, down);
	poll_one(s, reset);
	check_stats(k);
	assert(!k[10] && !k[11] && !k[12] && !k[9] && k[14] == 1 && k[15] == 1);
	assert(test_dev.btn_touch && s->poll.queued && !s->stopped);
	stop(s);
	int failures[] = {-ETIMEDOUT, -EIO, 1};
	for (int i = 0; i < 3; i++) {
		s = start();
		failure = failures[i];
		poll_one(s, z);
		check_stats(k);
		assert(k[10] == 1 && k[11] == (i == 0 ? ETIMEDOUT : EIO) && k[12] == 1 && !k[14] &&
		       !k[15]);
		stop(s);
	}
	fresh();
	wrong_id = 1;
	assert(br_ft_driver.probe(&client) == -ENODEV);
	check_stats(k);
	assert(k[12] == 5 && !k[13]);
	fresh();
	reg_error = -ENOMEM;
	assert(br_ft_driver.probe(&client) == -ENOMEM);
	check_stats(k);
	assert(k[12] == 6 && !k[13]);
	s = start();
	poll_one(s, down);
	stop(s);
	check_stats(k);
	assert(k[12] == 4 && k[9] == 1);
	s = start();
	pthread_t rdr;
	assert(!pthread_create(&rdr, NULL, reader, NULL));
	for (int i = 0; i < 10000; i++) {
		poll_one(s, z);
		poll_one(s, blank);
		poll_one(s, down);
		poll_one(s, up);
		/* Require at least one consistent sample while the driver is live. */
		if (i == 5000)
			while (!midrun)
				sched_yield();
	}
	poll_one(s, idle);
	stop(s);
	free(private_alloc);
	private_alloc = NULL;
	done = true;
	assert(!pthread_join(rdr, NULL));
	check_stats(k);
	assert(k[4] == 40000 && k[5] == 20000 && k[6] == 20000 && k[7] == 10000 && k[8] == 10000 &&
	       k[9] == 10000 && k[12] == 2 && k[13] == 1 && k[14] == 0 && k[15] == 0 &&
	       nread > 0);
	printf("parallel snapshots=%u, midrun=%u, integrity OK after detach and free\n", nread,
	       midrun);
}

/* All time is synthetic. One host tick equals a mocked millisecond. */
static struct br_ft3518 *wait_start(unsigned long now)
{
	jiffies = now;
	id_reads = id_fail_read = id_error = id_latency = continuation_error = 0;
	struct br_ft3518 *ts = start();
	assert(ts->wait_deadline == now + 180000UL && !ts->waiting && !ts->saw_report);
	assert(ts->bus.identified == &client && !id_reads);
	return ts;
}

static void expect_guard_stop(struct br_ft3518 *ts, u32 err, u32 waits, u32 checks)
{
	u32 k[16];
	check_stats(k);
	assert(k[10] == 1 && k[11] == err && k[12] == 1 && k[14] == waits && k[15] == checks);
	assert(!k[8] && !k[9] && !test_dev.events && !logged && !ts->poll.queued && ts->stopped);
	assert(!ts->bus.identified && writes == 5);
	stop(ts);
}

static void check_wait(void)
{
	static const __u8 reset[15] = {255, 255, 255};
	static const __u8 idle[15] = {255, 0, 255};
	static const __u8 malformed[15] = {0, 15, 255, [14] = 255};
	static const __u8 extended[62] = {0, 1};
	u32 k[16];
	struct br_ft3518 *ts;

	/* Healthy ID at first FF, again exactly at 2 s. No input before DOWN. */
	ts = wait_start(1234);
	poll_one(ts, reset);
	check_stats(k);
	assert(k[4] == 1 && k[5] == 1 && k[14] == 1 && k[15] == 1 && !k[10]);
	assert(ts->poll.ms == 32 && ts->waiting && !ts->saw_report && id_reads == 2);
	assert(reads == 6 && writes == 3 && !test_dev.events && ts->bus.identified == &client);
	jiffies += 1999;
	poll_one(ts, reset);
	assert(id_reads == 2 && ts->poll.ms == 32);
	jiffies++;
	poll_one(ts, reset);
	assert(id_reads == 4 && writes == 3 && !test_dev.events && !logged);
	poll_one(ts, down);
	assert(ts->poll.ms == 16 && ts->saw_report && !ts->waiting && test_dev.btn_touch);
	poll_one(ts, move);
	poll_one(ts, up);
	check_stats(k);
	assert(k[4] == 6 && k[5] == 3 && k[6] == 3 && k[7] == 2 && k[8] == 1 && k[9] == 1);
	assert(!k[10] && !k[11] && k[14] == 3 && k[15] == 2);
	test_dev.close(&test_dev);
	assert(!test_dev.open(&test_dev));
	poll_one(ts, reset);
	check_stats(k);
	assert(!k[12] && !k[11] && id_reads == 6 && k[14] == 4 && k[15] == 3);
	stop(ts);

	/* An UP-only report must not create a contact or extend the wait. */
	ts = wait_start(0);
	poll_one(ts, reset);
	poll_one(ts, up);
	assert(ts->saw_report && !ts->waiting && !test_dev.btn_touch && !logged);
	poll_one(ts, reset);
	check_stats(k);
	assert(!k[11] && !k[12] && k[14] == 2 && k[15] == 2 && !k[8]);
	assert(ts->wait_deadline == 180000 && !ts->stopped);
	stop(ts);

	/* Strict deadline at 180000, no extra GPIO operation or contact. */
	ts = wait_start(17);
	for (unsigned int i = 0; i < 5625; i++) {
		poll_one(ts, reset);
		assert(!ts->stopped && ts->poll.ms == 32 && !test_dev.events && writes == 3);
		jiffies += ts->poll.ms;
	}
	assert(jiffies == ts->wait_deadline && id_reads == 180);
	poll_one(ts, reset);
	assert(id_reads == 180 && ts->polls == 5626);
	expect_guard_stop(ts, 65535, 5625, 90);

	/* Wrapped jiffies and a close/open must not reset the time budget. */
	ts = wait_start(~0UL - 1000);
	unsigned long limit = ts->wait_deadline;
	poll_one(ts, idle);
	poll_one(ts, reset);
	jiffies += 2000;
	poll_one(ts, reset);
	assert(id_reads == 4 && jiffies == 999);
	test_dev.close(&test_dev);
	jiffies = limit;
	assert(!test_dev.open(&test_dev) && ts->wait_deadline == limit);
	poll_one(ts, reset);
	expect_guard_stop(ts, 65535, 2, 2);

	/* A late initial FF and an ID read crossing expiry never extend it. */
	ts = wait_start(0);
	jiffies = ts->wait_deadline;
	poll_one(ts, reset);
	assert(!id_reads);
	expect_guard_stop(ts, 65535, 0, 0);
	ts = wait_start(10);
	jiffies = ts->wait_deadline - 1;
	id_latency = 1;
	poll_one(ts, reset);
	assert(id_reads == 2);
	expect_guard_stop(ts, 65535, 0, 0);

	/* Lost identity during the first or a later confirmation is terminal. */
	for (int later = 0; later <= 1; later++) {
		ts = wait_start(0);
		if (later) {
			poll_one(ts, reset);
			jiffies += 2000;
		}
		wrong_id = 1;
		poll_one(ts, reset);
		assert(id_reads == (later ? 4 : 2));
		expect_guard_stop(ts, ENODEV, later, later);
	}
	const int faults[] = {-EREMOTEIO, -EAGAIN, -ETIMEDOUT, 1};
	for (int i = 0; i < 4; i++) {
		ts = wait_start(0);
		id_error = faults[i];
		id_fail_read = 1 + i % 2;
		poll_one(ts, reset);
		assert(id_reads == id_fail_read);
		expect_guard_stop(ts, id_error < 0 ? -id_error : EIO, 0, 0);
	}
	ts = wait_start(10);
	poll_one(ts, reset);
	jiffies += 2000;
	id_error = -EREMOTEIO;
	id_fail_read = 4;
	poll_one(ts, reset);
	expect_guard_stop(ts, EREMOTEIO, 1, 1);

	/* Bus error after FF, either prefix or continuation. */
	ts = wait_start(15);
	poll_one(ts, reset);
	failure = -EREMOTEIO;
	poll_one(ts, reset);
	expect_guard_stop(ts, EREMOTEIO, 1, 1);
	failure = 0;
	ts = wait_start(15);
	poll_one(ts, reset);
	continuation_error = -EAGAIN;
	poll_one(ts, extended);
	expect_guard_stop(ts, EAGAIN, 1, 1);

	/* Interleaved FF cannot erase a malformed-frame streak. */
	ts = wait_start(150);
	for (int i = 0; i < 4; i++) {
		poll_one(ts, reset);
		poll_one(ts, malformed);
	}
	check_stats(k);
	assert(ts->stopped && k[10] == 4 && k[11] == EPROTO && k[12] == 1);
	assert(k[14] == 4 && k[15] == 1 && !test_dev.events && !logged);
	stop(ts);

	/* Waiting still counts towards the unconditional 40,000-poll cap. */
	ts = wait_start(2);
	for (int i = 0; i < 40000; i++)
		poll_one(ts, reset);
	assert(!ts->stopped && reads == 80004 && id_reads == 2 && !test_dev.events);
	poll_one(ts, reset);
	check_stats(k);
	assert(k[12] == 2 && k[4] == 40000 && k[14] == 40000 && k[15] == 1);
	assert(reads == 80004 && !ts->bus.identified);
	stop(ts);
}

/* Each transfer consists of the one-byte register selector and a read. */
enum {
	PREFIX = 0x010f, LAST = 0x3e01, CONT = 0x102f, ID_HIGH = 0xa301, ID_LOW = 0x9f01
};

static struct br_ft3518 *order_start(void)
{
	last_reads = last_error = last_data = 0;
	trace_begin();
	live_events = 0; /* fresh() resets the previous input mock before probing. */
	struct br_ft3518 *ts = wait_start(20);
	EXPECT_ORDER(ID_HIGH, ID_LOW);
	return ts;
}

static void check_orders(void)
{
	struct br_ft3518 *ts;
	static const __u8 idle[15] = {255, 0, 255};
	static const __u8 idle_marked[15] = {255, 0, 255, [14] = 255};
	static const __u8 reset[15] = {255, 255, 255};
	static const __u8 reset_marked[15] = {[0 ... 14] = 255};
	static const __u8 blank[15] = {0x12, 0, [2 ... 14] = 255};
	static const __u8 zero[15] = {0};
	static const __u8 malformed[15] = {0, 15, 255, [14] = 255};
	u32 k[16];
	__u8 extended[62];

	/* FF 00 FF is special even with the short marker. */
	ts = order_start();
	trace_begin();
	poll_one(ts, idle);
	poll_one(ts, idle_marked);
	poll_one(ts, zero);
	poll_one(ts, blank);
	EXPECT_ORDER(PREFIX, PREFIX, PREFIX, PREFIX, LAST);
	check_stats(k);
	assert(k[5] == 4 && !k[10] && !k[14] && !k[15] && last_reads == 1 && !test_dev.events);
	stop(ts);

	/* A reset marker gets one LAST before checking ID, never two. */
	ts = order_start();
	trace_begin();
	poll_one(ts, reset);
	EXPECT_ORDER(PREFIX, LAST, ID_HIGH, ID_LOW);
	trace_begin();
	poll_one(ts, reset_marked);
	EXPECT_ORDER(PREFIX, LAST);
	jiffies += 2000;
	trace_begin();
	poll_one(ts, reset_marked);
	EXPECT_ORDER(PREFIX, LAST, ID_HIGH, ID_LOW);
	assert(!test_dev.events && id_reads == 4);
	last_data = 255;
	trace_begin();
	poll_one(ts, down);
	EXPECT_ORDER(PREFIX, LAST);
	assert(test_dev.btn_touch);
	last_data = 0x54;
	trace_begin();
	poll_one(ts, move);
	EXPECT_ORDER(PREFIX, LAST);
	last_data = 0;
	trace_begin();
	poll_one(ts, up);
	EXPECT_ORDER(PREFIX, LAST);
	assert(!test_dev.btn_touch);
	trace_begin();
	poll_one(ts, reset_marked);
	EXPECT_ORDER(PREFIX, LAST, ID_HIGH, ID_LOW);
	check_stats(k);
	assert(!k[11] && !k[12] && k[14] == 4 && k[15] == 3 && last_reads == 7);
	stop(ts);

	/* Multi-record extension ends at LAST within the continuation. */
	ts = order_start();
	memset(extended, 0xff, sizeof(extended));
	memcpy(extended, mixed, sizeof(mixed));
	trace_begin();
	poll_one(ts, extended);
	EXPECT_ORDER(PREFIX, CONT);
	assert(!last_reads && test_dev.btn_touch);
	check_stats(k);
	assert(k[6] == 1 && k[7] == 1 && k[8] == 1 && !k[10]);
	stop(ts);

	/* Short read completes before decoder validation, even on EPROTO. */
	ts = order_start();
	trace_begin();
	poll_one(ts, malformed);
	EXPECT_ORDER(PREFIX, LAST);
	check_stats(k);
	assert(k[11] == EPROTO && !k[12] && !test_dev.events);
	stop(ts);

	const int faults[] = {-EREMOTEIO, -EAGAIN, -ETIMEDOUT, 1};
	for (int i = 0; i < 4; i++) {
		ts = order_start();
		last_error = faults[i];
		trace_begin();
		poll_one(ts, i & 1 ? reset_marked : reset);
		EXPECT_ORDER(PREFIX, LAST);
		assert(!id_reads && last_reads == 1);
		expect_guard_stop(ts, last_error < 0 ? -last_error : EIO, 0, 0);
	}

	/* A short frame whose final byte failed can never create contact. */
	ts = order_start();
	last_error = -EREMOTEIO;
	trace_begin();
	poll_one(ts, down);
	EXPECT_ORDER(PREFIX, LAST);
	expect_guard_stop(ts, EREMOTEIO, 0, 0);

	/* A failed MOVE must release any old contact without moving it. */
	ts = order_start();
	poll_one(ts, down);
	assert(test_dev.btn_touch);
	int before_x = test_dev.x[7], before_y = test_dev.y[7];
	last_error = -EAGAIN;
	trace_begin();
	poll_one(ts, move);
	EXPECT_ORDER(PREFIX, LAST);
	check_stats(k);
	assert(ts->stopped && k[11] == EAGAIN && k[12] == 1 && k[8] == 1 && k[9] == 1);
	assert(test_dev.x[7] == before_x && test_dev.y[7] == before_y && !test_dev.btn_touch);
	stop(ts);

	ts = order_start();
	poll_one(ts, reset);
	jiffies += 2000;
	last_error = -EREMOTEIO;
	trace_begin();
	poll_one(ts, reset_marked);
	EXPECT_ORDER(PREFIX, LAST);
	assert(id_reads == 2);
	expect_guard_stop(ts, EREMOTEIO, 1, 1);

	ts = order_start();
	failure = -EIO;
	trace_begin();
	poll_one(ts, reset_marked);
	EXPECT_ORDER(PREFIX);
	assert(!last_reads && !id_reads);
	expect_guard_stop(ts, EIO, 0, 0);

	ts = order_start();
	last_error = 1;
	trace_begin();
	poll_one(ts, blank);
	EXPECT_ORDER(PREFIX, LAST);
	expect_guard_stop(ts, EIO, 0, 0);
}

/* #31. Only synthetic data, including the #30 frame counts and ordering. */
static void check_recovery(void)
{
	static const __u8 gap[15] = {[0 ... 14] = 0xff};
	static const __u8 idle[15] = {255, 0, 255};
	struct br_ft3518 *ts;
	u32 k[16];

	ts = order_start();
	for (int i=0; i<618; ++i) {
		poll_one(ts,gap);
		jiffies += 37;
	}
	assert(!test_dev.events);
	poll_one(ts,down);
	poll_one(ts,down);
	poll_one(ts,down);
	unsigned int events=test_dev.events;
	trace_begin();
	poll_one(ts,gap);
	EXPECT_ORDER(PREFIX,LAST,ID_HIGH,ID_LOW);
	check_stats(k);
	assert(k[4]==622 && k[5]==619 && k[6]==3 && k[7]==3 && k[8]==1 && !k[9]);
	assert(!k[10] && !k[11] && !k[12] && k[14]==619 && k[15]==13);
	assert(ts->poll.ms==16 && test_dev.events==events && test_dev.btn_touch);
	poll_one(ts,gap);
	poll_one(ts,move);
	assert(test_dev.tracking[7]==0 && test_dev.btn_touch);
	poll_one(ts,up);
	poll_one(ts,gap);
	poll_one(ts,down);
	assert(test_dev.tracking[7]==1);
	poll_one(ts,up);
	check_stats(k);
	assert(k[8]==2 && k[9]==2 && !k[12] && !k[10] && writes==3);
	stop(ts);

	/* A missing UP is released once after three idle polls, never replayed. */
	ts=order_start();
	poll_one(ts,down);
	poll_one(ts,gap);
	poll_one(ts,idle);
	assert(test_dev.btn_touch && test_dev.tracking[7]==0);
	poll_one(ts,gap);
	assert(!test_dev.btn_touch && test_dev.tracking[7]==-1);
	events=test_dev.events;
	for (int i=0;i<256;i++) {
		jiffies+=16;
		poll_one(ts,gap);
	}
	assert(test_dev.events==events && !ts->stopped && writes==3);
	poll_one(ts,down);
	poll_one(ts,up);
	check_stats(k);
	assert(k[8]==2 && k[9]==2 && k[15]==3 && !k[12] && !k[10]);
	stop(ts);

	/* Repeated valid bursts, no injected press, no toggling the rail. */
	ts=order_start();
	for(int i=0;i<1000;i++) {
		poll_one(ts,down);
		jiffies+=16;
		poll_one(ts,gap);
		jiffies+=16;
		poll_one(ts,move);
		poll_one(ts,up);
		poll_one(ts,gap);
		jiffies+=16;
	}
	check_stats(k);
	assert(k[8]==1000 && k[9]==1000 && k[15]==2000 && !k[12] && !k[10] && writes==3);
	stop(ts);

	/* Elapsed time follows live contacts only, even across jiffies wrap. */
	ts=wait_start(~0UL - 3000);
	jiffies+=60000;
	poll_one(ts,down);
	unsigned long end=jiffies+180000;
	assert(ts->wait_deadline==end);
	jiffies+=175000;
	poll_one(ts,up);
	poll_one(ts,gap);
	test_dev.close(&test_dev);
	assert(!test_dev.open(&test_dev) && ts->wait_deadline==end);
	jiffies=end;
	poll_one(ts,gap);
	check_stats(k);
	assert(k[11]==65535 && k[12]==1 && k[8]==k[9] && !test_dev.btn_touch);
	stop(ts);

	/* A bad identity, short read, bus error or end failure still stops. */
	for (int i=0;i<5;i++) {
		ts=order_start();
		poll_one(ts,down);
		if (i==0) wrong_id=1;
		if (i==1 || i==2) {
			id_fail_read=i;
			id_error=i==1 ? -EAGAIN : 1;
		}
		if (i==3) last_error=-EREMOTEIO;
		if (i==4) jiffies=ts->wait_deadline-1, id_latency=1;
		poll_one(ts,gap);
		check_stats(k);
		const unsigned int err[]={ENODEV,EAGAIN,EIO,EREMOTEIO,65535};
		assert(k[11]==err[i] && k[12]==1 && k[10]==1 && k[9]==1 && !k[14]);
		assert(ts->stopped && !ts->poll.queued && !test_dev.btn_touch && writes==5);
		stop(ts);
	}
	ts=order_start();
	poll_one(ts,down);
	poll_one(ts,gap);
	tick(&ts->expire);
	check_stats(k);
	assert(k[12]==3 && k[9]==1 && !test_dev.btn_touch && !ts->poll.queued);
	stop(ts);
}
