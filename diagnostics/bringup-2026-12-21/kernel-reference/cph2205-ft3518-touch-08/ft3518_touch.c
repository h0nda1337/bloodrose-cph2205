// SPDX-License-Identifier: GPL-2.0-only
/* Derived from #30 (f58e76bc4884e6a5). CPH2205 FT3518 x4, ACK 6.6, recovery only.
 * Frame format derived from the FT3518 driver, Copyright (C) 2018-2020 Oplus.
 * Reuses verified frame-01, input-01, transport-01 and identity-02.
 */
#include <linux/atomic.h>
#include <linux/delay.h>
#include <linux/errno.h>
#include <linux/gpio.h>
#include <linux/gpio/consumer.h>
#include <linux/i2c.h>
#include <linux/input.h>
#include <linux/input/mt.h>
#include <linux/jiffies.h>
#include <linux/module.h>
#include <linux/mutex.h>
#include <linux/of.h>
#include <linux/of_gpio.h>
#include <linux/slab.h>
#include <linux/spinlock.h>
#include <linux/string.h>
#include <linux/workqueue.h>

#define FT3518_PROBE_COMPATIBLE "bloodrose,cph2205-ft3518-touch"

#define FT3518_SLOT_COUNT 10U
#define FT3518_SLOT_MASK ((1U << FT3518_SLOT_COUNT) - 1U)
#define FT3518_PREFIX_BYTES 15U
#define FT3518_FRAME_BYTES 62U
#define FT3518_X4_WIDTH 4320U
#define FT3518_X4_HEIGHT 9600U

enum ft3518_frame_result {
	FT3518_FRAME_TOUCH = 0,
	FT3518_FRAME_IDLE,
	FT3518_FRAME_RESET,
};

enum ft3518_wire_event {
	FT3518_DOWN = 0,
	FT3518_UP = 1,
	FT3518_CONTACT = 2,
};

/* #31. One controller per boot. This independent, pointer-free snapshot
 * outlives driver detach. Only the counters below are visible to cadence.
 * Native u32 is little-endian on this target. Stop and registration latch.
 */
enum br_ft_word {
	BR_FT_MAGIC, BR_FT_VERSION, BR_FT_OPENS, BR_FT_CLOSES,
	BR_FT_POLLS, BR_FT_IDLE, BR_FT_TOUCH, BR_FT_ACTIVE,
	BR_FT_DOWN, BR_FT_UP, BR_FT_ERRORS, BR_FT_FIRST_ERRNO,
	BR_FT_STOP, BR_FT_REGISTERED, BR_FT_FF_WAITS, BR_FT_ID_RECHECKS,
};

enum br_ft_reason {
	BR_FT_RUNNING = 0,
	BR_FT_REPORT = 1,
	BR_FT_POLL_LIMIT = 2,
	BR_FT_DEADLINE = 3,
	BR_FT_SHUTDOWN = 4,
	BR_FT_PROBE = 5,
	BR_FT_REGISTRATION = 6,
};

enum br_ft_idle_form {
	BR_FT_STANDARD,
	BR_FT_ZERO_PREFIX,
	BR_FT_EMPTY_PREFIX,
	BR_FT_WAIT_FF,
	BR_FT_WAIT_VERIFIED,
};

static DEFINE_SPINLOCK(br_ft_stats_lock);
static u32 br_ft_stats[16] = { [BR_FT_MAGIC] = 0x42525431, [BR_FT_VERSION] = 2 };

void br_ft3518_status(u32 words[16]);

void br_ft3518_status(u32 words[16])
{
	unsigned long flags;

	spin_lock_irqsave(&br_ft_stats_lock, flags);
	memcpy(words, br_ft_stats, sizeof(br_ft_stats));
	spin_unlock_irqrestore(&br_ft_stats_lock, flags);
}

/* Called after a completed poll and all associated input releases. Idle
 * includes accepted FF waits. ID_RECHECKS is a subset of FF_WAITS. An
 * unaccepted reset marker uses 65535 instead of errno.
 * UP includes a forced release on close, stop, error or the idle deadline.
 */
static void br_ft_note_poll(int ret, enum br_ft_idle_form form, bool was_active,
			    bool active)
{
	unsigned long flags;

	spin_lock_irqsave(&br_ft_stats_lock, flags);
	br_ft_stats[BR_FT_POLLS]++;
	if (ret == FT3518_FRAME_TOUCH) {
		br_ft_stats[BR_FT_TOUCH]++;
		br_ft_stats[BR_FT_ACTIVE] += active;
	} else if (ret == FT3518_FRAME_IDLE) {
		br_ft_stats[BR_FT_IDLE]++;
		br_ft_stats[BR_FT_FF_WAITS] += form == BR_FT_WAIT_FF ||
						  form == BR_FT_WAIT_VERIFIED;
		br_ft_stats[BR_FT_ID_RECHECKS] += form == BR_FT_WAIT_VERIFIED;
	} else {
		br_ft_stats[BR_FT_ERRORS]++;
		if (!br_ft_stats[BR_FT_FIRST_ERRNO])
			br_ft_stats[BR_FT_FIRST_ERRNO] = ret == FT3518_FRAME_RESET ?
						       65535U : 0U - (u32)ret;
	}
	br_ft_stats[BR_FT_DOWN] += !was_active && active;
	br_ft_stats[BR_FT_UP] += was_active && !active;
	spin_unlock_irqrestore(&br_ft_stats_lock, flags);
}

static void br_ft_note_state(enum br_ft_word word, enum br_ft_reason reason,
			     bool released)
{
	unsigned long flags;

	spin_lock_irqsave(&br_ft_stats_lock, flags);
	if (word == BR_FT_STOP)
		br_ft_stats[BR_FT_STOP] = reason;
	else if (word == BR_FT_REGISTERED)
		br_ft_stats[BR_FT_REGISTERED] = 1;
	else
		br_ft_stats[word]++;
	br_ft_stats[BR_FT_UP] += released;
	spin_unlock_irqrestore(&br_ft_stats_lock, flags);
}

struct ft3518_point {
	__u16 x;
	__u16 y;
	__u8 event;
	__u8 pressure;
	__u8 major;
};

struct ft3518_frame {
	struct ft3518_point slots[FT3518_SLOT_COUNT];
	__u16 present;
	__u16 active;
	__u16 pressed;
	__u16 released;
	__u8 irq_type;
	__u8 reported_count;
};

struct ft3518_input {
	struct input_dev *dev;
	__u16 active;
};

struct ft3518_i2c {
	struct i2c_client *identified;
};

enum {
	REPORT_HEADER_BYTES = 2,
	CONTACT_BYTES = 6,
	SHORT_MARKER_INDEX = FT3518_PREFIX_BYTES - 1,
	SHORT_RECORDS = (SHORT_MARKER_INDEX - REPORT_HEADER_BYTES) / CONTACT_BYTES,
};

static int ft3518_decode_x4(const __u8 *report, size_t length, __u16 previous_active,
		     struct ft3518_frame *out)
{
	struct ft3518_frame next = { 0 };
	unsigned int records = FT3518_SLOT_COUNT;

	if (!report || !out || (previous_active & ~FT3518_SLOT_MASK))
		return -EINVAL;
	if (length != FT3518_PREFIX_BYTES && length != FT3518_FRAME_BYTES)
		return -EMSGSIZE;

	if (report[0] == 0xff && report[2] == 0xff) {
		if (report[1] == 0)
			return FT3518_FRAME_IDLE;
		if (report[1] == 0xff)
			return FT3518_FRAME_RESET;
	}

	if (report[SHORT_MARKER_INDEX] == 0xff) {
		size_t i;

		/* Stock leaves the unread tail of a short report initialized to FF. */
		for (i = FT3518_PREFIX_BYTES; i < length; i++)
			if (report[i] != 0xff)
				return -EPROTO;
		records = SHORT_RECORDS;
	} else if (length != FT3518_FRAME_BYTES) {
		return -EMSGSIZE;
	}

	next.irq_type = report[0];
	next.reported_count = report[1];
	if (next.reported_count > FT3518_SLOT_COUNT)
		return -EPROTO;

	for (unsigned int index = 0; index < records; index++) {
		const __u8 *record = report + REPORT_HEADER_BYTES + CONTACT_BYTES * index;
		unsigned int slot = record[2] >> 4;
		struct ft3518_point *point;
		__u16 bit;

		if (slot >= FT3518_SLOT_COUNT)
			break;
		bit = (__u16)(1U << slot);
		if (next.present & bit)
			return -EPROTO;
		point = &next.slots[slot];
		point->event = record[0] >> 6;
		if (point->event > FT3518_CONTACT)
			return -EPROTO;
		next.present |= bit;

		/* The two coordinate fractions share the high nibble of byte 4. */
		point->x = (__u16)(4U * (((record[0] & 15U) << 8) | record[1]) +
				   (record[4] >> 6));
		point->y = (__u16)(4U * (((record[2] & 15U) << 8) | record[3]) +
				   ((record[4] >> 4) & 3U));
		point->pressure = record[4] & 15U;
		point->major = record[5];
		if (point->event == FT3518_UP)
			continue;
		if (point->x >= FT3518_X4_WIDTH || point->y >= FT3518_X4_HEIGHT)
			return -ERANGE;
		next.active |= bit;
	}

	if (!next.present || (!next.reported_count && next.active))
		return -EPROTO;
	next.pressed = next.active & (__u16)~previous_active;
	next.released = previous_active & (__u16)~next.active;
	*out = next;
	return FT3518_FRAME_TOUCH;
}

static int ft3518_input_setup(struct ft3518_input *state, struct input_dev *dev)
{
	int ret;

	if (!state || !dev)
		return -EINVAL;
	if (state->dev || dev->mt)
		return -EBUSY;

	input_alloc_absinfo(dev);
	if (!dev->absinfo)
		return -ENOMEM;
	input_set_abs_params(dev, ABS_MT_POSITION_X, 0, FT3518_X4_WIDTH - 1, 0, 0);
	input_set_abs_params(dev, ABS_MT_POSITION_Y, 0, FT3518_X4_HEIGHT - 1, 0, 0);
	input_set_abs_params(dev, ABS_MT_TOUCH_MAJOR, 0, 255, 0, 0);

	ret = input_mt_init_slots(dev, FT3518_SLOT_COUNT, INPUT_MT_DIRECT);
	if (ret)
		return ret;
	state->dev = dev;
	state->active = 0;
	return 0;
}

static void ft3518_input_emit(struct ft3518_input *state, const struct ft3518_frame *frame)
{
	struct input_dev *dev = state->dev;

	for (unsigned int slot = 0; slot < FT3518_SLOT_COUNT; slot++) {
		unsigned int bit = 1U << slot;
		const struct ft3518_point *point = &frame->slots[slot];

		if (!(bit & (frame->active | frame->released)))
			continue;
		input_mt_slot(dev, (int)slot);
		if (!(bit & frame->active)) {
			input_mt_report_slot_state(dev, MT_TOOL_FINGER, false);
			continue;
		}
		input_mt_report_slot_state(dev, MT_TOOL_FINGER, true);
		input_report_abs(dev, ABS_MT_POSITION_X, point->x);
		input_report_abs(dev, ABS_MT_POSITION_Y, point->y);
		input_report_abs(dev, ABS_MT_TOUCH_MAJOR, point->major);
	}
	/* On INPUT_MT_DIRECT, the MT core emits aggregate BTN_TOUCH here. */
	input_mt_sync_frame(dev);
	input_sync(dev);
	state->active = frame->active;
}

static int ft3518_input_report(struct ft3518_input *state, const __u8 *report, size_t length)
{
	struct ft3518_frame frame;
	int ret;

	if (!state || !state->dev)
		return -EINVAL;
	ret = ft3518_decode_x4(report, length, state->active, &frame);
	if (ret == FT3518_FRAME_TOUCH)
		ft3518_input_emit(state, &frame);
	return ret;
}

static void ft3518_input_release_all(struct ft3518_input *state)
{
	struct ft3518_frame release = { 0 };

	if (!state || !state->dev || !state->active)
		return;
	release.released = state->active;
	ft3518_input_emit(state, &release);
}

enum {
	FT3518_ADDRESS = 0x38,
	FT3518_CHIP_ID_HIGH_REG = 0xa3,
	FT3518_CHIP_ID_LOW_REG = 0x9f,
	FT3518_CHIP_ID_HIGH = 0x54,
	FT3518_CHIP_ID_LOW = 0x52,
	FT3518_TOUCH_PREFIX_REG = 0x01,
	FT3518_TOUCH_CONTINUATION_REG = 0x10,
	FT3518_TOUCH_LAST_REG = 0x3e,
};

enum br_ft_bus_error {
	BR_FT_BUS_OK,
	BR_FT_TRANSFER_FAILED,
	BR_FT_END_FAILED,
};

static int ft3518_read(struct i2c_client *client, __u8 reg, __u8 *bytes, __u16 length)
{
	struct i2c_msg messages[] = {
		{ .addr = client->addr, .len = 1, .buf = &reg },
		{ .addr = client->addr, .flags = I2C_M_RD, .len = length, .buf = bytes },
	};
	int ret = i2c_transfer(client->adapter, messages, 2);
	if (ret < 0)
		return ret;
	return ret == 2 ? 0 : -EIO;
}

static int ft3518_i2c_identify(struct ft3518_i2c *bus, struct i2c_client *client)
{
	__u8 id_high, id_low;
	int ret;

	if (!bus || !client || !client->adapter || client->addr != FT3518_ADDRESS ||
	    (client->flags & I2C_CLIENT_TEN))
		return -EINVAL;
	if (bus->identified)
		return -EBUSY;
	if (!i2c_check_functionality(client->adapter, I2C_FUNC_I2C))
		return -EOPNOTSUPP;

	ret = ft3518_read(client, FT3518_CHIP_ID_HIGH_REG, &id_high, 1);
	if (ret)
		return ret;
	ret = ft3518_read(client, FT3518_CHIP_ID_LOW_REG, &id_low, 1);
	if (ret)
		return ret;
	if (id_high != FT3518_CHIP_ID_HIGH || id_low != FT3518_CHIP_ID_LOW)
		return -ENODEV;

	bus->identified = client;
	return 0;
}

/* Polling may run before any IRQ. Accept only exact, full-length prefix
 * patterns incapable of expressing an active contact or an UP record.
 * Preserve the stock FF 00 FF idle and FF FF FF reset in the decoder.
 * A short report's final byte has already been read when required.
 */
static enum br_ft_idle_form br_ft_poll_idle(const __u8 prefix[FT3518_PREFIX_BYTES])
{
	bool zero = prefix[0] == 0;
	bool empty = prefix[0] != 0xff;
	unsigned int i;

	if (prefix[1])
		return BR_FT_STANDARD;
	for (i = REPORT_HEADER_BYTES; i < FT3518_PREFIX_BYTES; i++) {
		zero &= prefix[i] == 0;
		empty &= prefix[i] == 0xff;
	}
	if (zero)
		return BR_FT_ZERO_PREFIX;
	return empty ? BR_FT_EMPTY_PREFIX : BR_FT_STANDARD;
}

static int ft3518_i2c_report(const struct ft3518_i2c *bus, struct ft3518_input *input,
			     enum br_ft_idle_form *form, enum br_ft_bus_error *bus_error)
{
	__u8 report[FT3518_FRAME_BYTES];
	int ret;

	if (!bus || !bus->identified || !input || !input->dev)
		return -EINVAL;
	ret = ft3518_read(bus->identified, FT3518_TOUCH_PREFIX_REG, report,
			   FT3518_PREFIX_BYTES);
	if (ret) {
		*bus_error = BR_FT_TRANSFER_FAILED;
		return ret;
	}

	/* Match the stock end-of-report read. FF 00 FF returns immediately.
	 * FF FF FF always consumes 0x3e, even if the short marker is absent.
	 * Other short prefixes consume it once before any input is emitted.
	 * Long reports already include 0x3e in the 0x10..0x3e continuation.
	 */
	if (report[0] == 0xff && report[1] == 0 && report[2] == 0xff)
		return FT3518_FRAME_IDLE;
	if ((report[0] == 0xff && report[1] == 0xff && report[2] == 0xff) ||
	    report[SHORT_MARKER_INDEX] == 0xff) {
		__u8 discard;

		ret = ft3518_read(bus->identified, FT3518_TOUCH_LAST_REG, &discard, 1);
		if (ret) {
			*bus_error = BR_FT_END_FAILED;
			return ret;
		}
	}

	*form = br_ft_poll_idle(report);
	if (*form != BR_FT_STANDARD)
		return FT3518_FRAME_IDLE;

	/* Only an extended report needs the second register window. */
	ret = ft3518_input_report(input, report, FT3518_PREFIX_BYTES);
	if (ret != -EMSGSIZE)
		return ret;

	ret = ft3518_read(bus->identified, FT3518_TOUCH_CONTINUATION_REG,
			   report + FT3518_PREFIX_BYTES,
			   FT3518_FRAME_BYTES - FT3518_PREFIX_BYTES);
	if (ret) {
		*bus_error = BR_FT_TRANSFER_FAILED;
		return ret;
	}
	return ft3518_input_report(input, report, FT3518_FRAME_BYTES);
}

static bool ft3518_node_is_at(const struct device_node *node, const char *path)
{
	struct device_node *expected = of_find_node_by_path(path);
	bool matches = expected && node == expected;

	of_node_put(expected);
	return matches;
}

static int ft3518_validate_client(struct i2c_client *client)
{
	struct device_node *node = client->dev.of_node;
	struct device_node *bus = client->adapter->dev.of_node;
	struct device *controller = client->adapter->dev.parent;
	const char *chip;

	if (!node || !bus || !controller || node->parent != bus || client->addr != 0x38 ||
	    (client->flags & I2C_CLIENT_TEN) ||
	    !ft3518_node_is_at(node, "/soc/i2c0@11007000/Focaltech@38") ||
	    !of_device_is_compatible(node, FT3518_PROBE_COMPATIBLE) ||
	    !of_device_is_compatible(bus, "mediatek,mt6779-i2c") ||
	    strcmp(dev_name(controller), "11007000.i2c0") ||
	    strcmp(dev_driver_string(controller), "i2c-mt65xx") ||
	    of_get_available_child_count(bus) != 1 ||
	    of_property_read_string(node, "chip-name", &chip) || strcmp(chip, "FT3518") ||
	    of_property_present(node, "vcc_1v8-supply") || of_property_present(node, "vdd_2v8-supply") ||
	    of_property_present(node, "enable1v8_gpio"))
		return -ENODEV;
	if (!i2c_check_functionality(client->adapter, I2C_FUNC_I2C) ||
	    client->adapter->retries || client->adapter->timeout != 2 * HZ)
		return -EOPNOTSUPP;
	return 0;
}

static int ft3518_validate_pin(struct device_node *node, const char *property,
			       u32 pin, u32 flags)
{
	struct of_phandle_args ref;
	int status = of_parse_phandle_with_args(node, property, "#gpio-cells", 0, &ref);
	if (status)
		return status;
	bool matches = ref.args_count == 2 && ref.args[0] == pin && ref.args[1] == flags &&
		       ft3518_node_is_at(ref.np, "/soc/pinctrl@10005000");
	of_node_put(ref.np);
	return matches ? 0 : -ENODEV;
}

static int ft3518_request_pin(struct device *dev, const char *property, struct gpio_desc **out)
{
	int gpio = of_get_named_gpio(dev->of_node, property, 0);
	if (gpio < 0)
		return gpio;
	int status = devm_gpio_request(dev, gpio, property);
	if (status)
		return status;
	*out = gpio_to_desc(gpio);
	if (!*out)
		return -ENODEV;
	int direction = gpiod_get_direction(*out);
	if (direction < 0)
		return direction;
	int level = gpiod_get_raw_value_cansleep(*out);
	if (level < 0)
		return level;
	return !direction && !level ? 0 : -EBUSY;
}

/* CPH2205 recovery-only driver. Appended to the reviewed x4/Type B transport. */
#define BR_FT_POLL_MS 16
#define BR_FT_WAIT_MS 32
#define BR_FT_WAIT_LIMIT_MS 180000
#define BR_FT_CHECK_MS 2000
#define BR_FT_ERROR_MS 100
#define BR_FT_MAX_BAD 4
#define BR_FT_MAX_ERRORS 16
#define BR_FT_MAX_POLLS 40000
#define BR_FT_EXPIRE_MS 660000

static atomic_t br_ft_attempted = ATOMIC_INIT(0);

struct br_ft3518 {
	struct i2c_client *client;
	struct ft3518_i2c bus;
	struct ft3518_input input;
	struct gpio_desc *reset;
	struct gpio_desc *enable;
	struct mutex lock;
	struct delayed_work poll;
	struct delayed_work expire;
	unsigned int bad;
	unsigned int errors;
	unsigned int idle;
	unsigned int polls;
	bool opened;
	bool stopped;
	bool first_event;
	bool first_open;
	bool saw_report;
	bool waiting;
	unsigned long wait_deadline;
	unsigned long next_check;
};

/* Exact boot tokens, ignoring values of unrelated properties. */
static bool br_ft_token(const char *cmd, const char *expected)
{
	size_t key = strcspn(expected, "=") + 1;
	bool found = false;

	while (*cmd) {
		size_t n;

		cmd += strspn(cmd, " \t\n");
		n = strcspn(cmd, " \t\n");
		if (n >= key && !strncmp(cmd, expected, key)) {
			if (found || n != strlen(expected) || strncmp(cmd, expected, n))
				return false;
			found = true;
		}
		cmd += n;
	}
	return found;
}

static int br_ft_platform(struct i2c_client *client)
{
	struct device_node *node = client->dev.of_node;
	struct device_node *pins;
	const char *cmd;
	u32 size[2];
	bool correct;
	int err = ft3518_validate_client(client);

	if (err)
		return err;
	if (!of_chosen || of_property_read_string(of_chosen, "bootargs", &cmd) ||
	    !br_ft_token(cmd, "cph2205.recovery=1") ||
	    !br_ft_token(cmd, "androidboot.dtb_idx=0") ||
	    !br_ft_token(cmd, "androidboot.dtbo_idx=9") ||
	    !br_ft_token(cmd, "androidboot.prjname=20295"))
		return -ENODEV;
	if (client->adapter->nr != 0 || client->irq ||
	    of_property_present(node, "interrupts") || of_property_present(node, "interrupts-extended") ||
	    !of_property_present(node, "high_resolution_support") ||
	    of_property_present(node, "high_resolution_support_x8") ||
	    of_property_read_u32_array(node, "touchpanel,panel-coords", size, 2) ||
	    size[0] != FT3518_X4_WIDTH || size[1] != FT3518_X4_HEIGHT ||
	    of_property_read_u32_array(node, "touchpanel,display-coords", size, 2) ||
	    size[0] != 1080 || size[1] != 2400 ||
	    of_property_read_u32(node, "touchpanel,max-num-support", size) ||
	    size[0] != FT3518_SLOT_COUNT)
		return -ENODEV;
	pins = of_parse_phandle(node->parent, "pinctrl-0", 0);
	correct = ft3518_node_is_at(pins, "/soc/pinctrl@10005000/i2cmode_default");
	of_node_put(pins);
	if (!correct)
		return -ENODEV;
	err = ft3518_validate_pin(node, "reset-gpio", 58, 0);
	return err ?: ft3518_validate_pin(node, "enable2v8_gpio", 4, 1);
}

static int br_ft_raw(struct gpio_desc *pin, int level)
{
	int err = gpiod_direction_output_raw(pin, level);
	int observed;

	if (err)
		return err;
	observed = gpiod_get_raw_value_cansleep(pin);
	if (observed < 0)
		return observed;
	return observed == level ? 0 : -EIO;
}

/* Only one power-up and identification attempt per recovery boot. The
 * original driver uses raw GPIO levels despite the flag on enable2v8_gpio.
 * Neither supply has a controllable regulator in this device's verified DT.
 */
static int br_ft_power_and_identify(struct br_ft3518 *ts)
{
	int err = br_ft_raw(ts->reset, 0);

	if (err)
		return err;
	msleep(1);
	err = br_ft_raw(ts->enable, 1);
	if (err)
		return err;
	msleep(10);
	err = br_ft_raw(ts->reset, 1);
	if (err)
		return err;
	msleep(200);
	return ft3518_i2c_identify(&ts->bus, ts->client);
}

/* Caller holds lock, or has not registered the input device yet. */
static void br_ft_halt(struct br_ft3518 *ts, enum br_ft_reason reason, int err)
{
	static const char * const names[] = {
		[BR_FT_REPORT] = "report",
		[BR_FT_POLL_LIMIT] = "poll-limit",
		[BR_FT_DEADLINE] = "deadline",
		[BR_FT_SHUTDOWN] = "shutdown",
		[BR_FT_PROBE] = "probe",
		[BR_FT_REGISTRATION] = "registration",
	};
	bool released;
	int reset, rail;

	if (ts->stopped)
		return;
	released = ts->input.active != 0;
	ts->stopped = true;
	ts->opened = false;
	ft3518_input_release_all(&ts->input);
	br_ft_note_state(BR_FT_STOP, reason, released);
	ts->bus.identified = NULL;
	reset = br_ft_raw(ts->reset, 0);
	rail = br_ft_raw(ts->enable, 0);
	dev_info(&ts->client->dev,
		 "BR_FT3518 stop=%s errno=%d reset_restore=%d rail_restore=%d\n",
		 names[reason], err, reset, rail);
}

/* #30 observed FF FF FF immediately after a valid contact. Do not
 * translate the marker into a press or cut a drag at a single gap.
 * The first marker in a burst requires a fresh chip ID after the LAST
 * read. Keep the normal three-idle release limit, even if ID is valid.
 * Only live contacts extend the silence budget. Expiry and total poll
 * count are independent and cannot be extended by any input.
 */
static int br_ft_wait_report(struct br_ft3518 *ts, enum br_ft_idle_form *form)
{
	struct ft3518_i2c verified = { 0 };
	int ret;

	if (time_after_eq(jiffies, ts->wait_deadline))
		return FT3518_FRAME_RESET;
	if (!ts->waiting || time_after_eq(jiffies, ts->next_check)) {
		ret = ft3518_i2c_identify(&verified, ts->client);
		if (ret)
			return ret;
		if (time_after_eq(jiffies, ts->wait_deadline))
			return FT3518_FRAME_RESET;
		ts->next_check = jiffies + msecs_to_jiffies(BR_FT_CHECK_MS);
		ts->waiting = true;
		*form = BR_FT_WAIT_VERIFIED;
	} else {
		*form = BR_FT_WAIT_FF;
	}
	return FT3518_FRAME_IDLE;
}

/* All queueing is serialized with close, expiry, shutdown and remove.
 * No coordinates, raw bytes or slot identifiers are ever logged.
 */
static void br_ft_poll(struct work_struct *work)
{
	struct br_ft3518 *ts = container_of(to_delayed_work(work), struct br_ft3518, poll);
	enum br_ft_idle_form form = BR_FT_STANDARD;
	unsigned int delay = BR_FT_POLL_MS;
	enum br_ft_bus_error bus_error = BR_FT_BUS_OK;
	bool was_active, fatal = false;
	int ret;

	mutex_lock(&ts->lock);
	if (ts->stopped || !ts->opened)
		goto out;
	if (ts->polls >= BR_FT_MAX_POLLS) {
		br_ft_halt(ts, BR_FT_POLL_LIMIT, 0);
		goto out;
	}
	ts->polls++;
	was_active = ts->input.active != 0;
	ret = ft3518_i2c_report(&ts->bus, &ts->input, &form, &bus_error);
	if (ret == FT3518_FRAME_RESET) {
		ret = br_ft_wait_report(ts, &form);
		fatal = ret != FT3518_FRAME_IDLE;
		if (!ts->saw_report)
			delay = BR_FT_WAIT_MS;
	}
	if (ret == FT3518_FRAME_TOUCH) {
		if (ts->input.active)
			ts->wait_deadline = jiffies + msecs_to_jiffies(BR_FT_WAIT_LIMIT_MS);
		ts->saw_report = true;
		ts->waiting = false;
		ts->bad = 0;
		ts->idle = 0;
		if (!ts->first_event && ts->input.active) {
			ts->first_event = true;
			dev_info(&ts->client->dev, "BR_FT3518 first_contact=reported\n");
		}
	} else if (ret == FT3518_FRAME_IDLE) {
		/* A tolerated reset must not erase a malformed-frame streak. */
		if (form != BR_FT_WAIT_FF && form != BR_FT_WAIT_VERIFIED)
			ts->bad = 0;
		if (ts->input.active && ++ts->idle >= 3)
			ft3518_input_release_all(&ts->input);
	} else {
		/* Invalid frame cannot move an existing contact or start a new one. */
		ft3518_input_release_all(&ts->input);
		ts->idle = 0;
		if (!ts->errors)
			dev_warn(&ts->client->dev, "BR_FT3518 first_read_error=%d\n", ret);
		ts->errors++;
		ts->bad++;
		fatal = fatal || bus_error == BR_FT_END_FAILED ||
			(ts->waiting && bus_error == BR_FT_TRANSFER_FAILED) ||
			ret == FT3518_FRAME_RESET || ret == -ETIMEDOUT || ret == -EIO ||
			ts->bad >= BR_FT_MAX_BAD || ts->errors >= BR_FT_MAX_ERRORS;
		delay = BR_FT_ERROR_MS;
	}
	br_ft_note_poll(ret, form, was_active, ts->input.active != 0);
	if (fatal) {
		br_ft_halt(ts, BR_FT_REPORT, ret);
		goto out;
	}
	queue_delayed_work(system_freezable_wq, &ts->poll, msecs_to_jiffies(delay));
out:
	mutex_unlock(&ts->lock);
}

static int br_ft_open(struct input_dev *input)
{
	struct br_ft3518 *ts = input_get_drvdata(input);
	int err = 0;

	mutex_lock(&ts->lock);
	if (ts->stopped) {
		err = -ENODEV;
	} else {
		ts->opened = true;
		br_ft_note_state(BR_FT_OPENS, BR_FT_RUNNING, false);
		if (!ts->first_open) {
			dev_info(&ts->client->dev, "BR_FT3518 input_opened=yes\n");
			ts->wait_deadline = jiffies + msecs_to_jiffies(BR_FT_WAIT_LIMIT_MS);
			ts->first_open = true;
		}
		queue_delayed_work(system_freezable_wq, &ts->poll, 0);
	}
	mutex_unlock(&ts->lock);
	return err;
}

static void br_ft_close(struct input_dev *input)
{
	struct br_ft3518 *ts = input_get_drvdata(input);

	mutex_lock(&ts->lock);
	ts->opened = false;
	br_ft_note_state(BR_FT_CLOSES, BR_FT_RUNNING, ts->input.active != 0);
	ft3518_input_release_all(&ts->input);
	mutex_unlock(&ts->lock);
	cancel_delayed_work_sync(&ts->poll);
}

static void br_ft_expire(struct work_struct *work)
{
	struct br_ft3518 *ts = container_of(to_delayed_work(work), struct br_ft3518, expire);

	mutex_lock(&ts->lock);
	br_ft_halt(ts, BR_FT_DEADLINE, 0);
	mutex_unlock(&ts->lock);
	cancel_delayed_work_sync(&ts->poll);
}

static void br_ft_shutdown(struct i2c_client *client)
{
	struct br_ft3518 *ts = i2c_get_clientdata(client);

	if (!ts)
		return;
	mutex_lock(&ts->lock);
	br_ft_halt(ts, BR_FT_SHUTDOWN, 0);
	mutex_unlock(&ts->lock);
	cancel_delayed_work_sync(&ts->expire);
	cancel_delayed_work_sync(&ts->poll);
}

static int br_ft3518_probe(struct i2c_client *client)
{
	struct device *dev = &client->dev;
	struct br_ft3518 *ts;
	struct input_dev *input;
	int err;

	err = br_ft_platform(client);
	if (err)
		return dev_err_probe(dev, err, "BR_FT3518 rejected=platform\n");
	ts = devm_kzalloc(dev, sizeof(*ts), GFP_KERNEL);
	if (!ts)
		return -ENOMEM;
	ts->client = client;
	mutex_init(&ts->lock);
	INIT_DELAYED_WORK(&ts->poll, br_ft_poll);
	INIT_DELAYED_WORK(&ts->expire, br_ft_expire);

	err = ft3518_request_pin(dev, "reset-gpio", &ts->reset);
	if (!err)
		err = ft3518_request_pin(dev, "enable2v8_gpio", &ts->enable);
	if (err)
		return dev_err_probe(dev, err, "BR_FT3518 rejected=gpio-before\n");

	input = devm_input_allocate_device(dev);
	if (!input)
		return -ENOMEM;
	input->name = "touchpanel";
	input->phys = "i2c-0/0038/input0";
	input->id.bustype = BUS_I2C;
	input->open = br_ft_open;
	input->close = br_ft_close;
	input_set_drvdata(input, ts);
	err = ft3518_input_setup(&ts->input, input);
	if (err)
		return dev_err_probe(dev, err, "BR_FT3518 rejected=input-setup\n");

	if (atomic_xchg(&br_ft_attempted, 1))
		return -EBUSY;
	err = br_ft_power_and_identify(ts);
	if (err) {
		br_ft_halt(ts, BR_FT_PROBE, err);
		return dev_err_probe(dev, err, "BR_FT3518 rejected=power-or-id\n");
	}
	dev_info(dev, "BR_FT3518 id=54:52\n");
	i2c_set_clientdata(client, ts);
	err = input_register_device(input);
	if (err) {
		i2c_set_clientdata(client, NULL);
		br_ft_halt(ts, BR_FT_REGISTRATION, err);
		return dev_err_probe(dev, err, "BR_FT3518 rejected=registration\n");
	}
	br_ft_note_state(BR_FT_REGISTERED, BR_FT_RUNNING, false);
	queue_delayed_work(system_freezable_wq, &ts->expire, msecs_to_jiffies(BR_FT_EXPIRE_MS));
	dev_info(dev, "BR_FT3518 registered=touchpanel type=B poll_ms=%d\n", BR_FT_POLL_MS);
	return 0;
}

static const struct of_device_id br_ft_match[] = {
	{ .compatible = FT3518_PROBE_COMPATIBLE },
	{}
};
MODULE_DEVICE_TABLE(of, br_ft_match);

static struct i2c_driver br_ft_driver = {
	.driver = {
		.name = "bloodrose-ft3518-touch",
		.of_match_table = br_ft_match,
		.probe_type = PROBE_FORCE_SYNCHRONOUS,
		.suppress_bind_attrs = true,
	},
	.probe = br_ft3518_probe,
	.remove = br_ft_shutdown,
	.shutdown = br_ft_shutdown,
};
builtin_i2c_driver(br_ft_driver);
MODULE_LICENSE("GPL");
MODULE_DESCRIPTION("BloodRose CPH2205 bounded FT3518 Type B recovery input");

