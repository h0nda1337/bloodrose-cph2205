#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Run #26–#28 regression tests and #31 report completion checks using native WSL mocks only."""
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile

HERE = Path(__file__).resolve().parent
REF = HERE.parent
BASE = REF / "cph2205-ft3518-input-01"
OLD = REF / "cph2205-ft3518-touch-04"
RECEIPT = HERE / "verification.json"
EXPECTED = "f43f133a90a56992521767e8002ee45808c345b897297ace1aa7295dbd1648d7"
SOURCES = (
    HERE / "ft3518_touch.c", HERE / "mock_status.c", HERE / "mock_bus.h", HERE / "verify.py",
    BASE / "mock/linux/input.h", BASE / "mock/linux/input/mt.h",
    BASE / "test_input.c", OLD / "mock.h", OLD / "mock_test.c",
)
FLAGS = [
    "-std=gnu11", "-O2", "-Wall", "-Wextra", "-Werror", "-pthread",
    "-fsanitize=address,undefined", "-fno-sanitize-recover=all",
    "-fno-pie", "-no-pie", "-I.",
]

CLOCK_MOCK = r"""
static unsigned long jiffies;
static int id_reads, id_fail_read, id_error, id_latency, continuation_error;
#define time_after_eq(a,b) ((long)((a)-(b)) >= 0)
"""
RECHECK = r"""
	if (reads > 2 && msg[0].buf[0] == 0x3e) {
		assert(next_frame && registrations == 1 && msg[1].len == 1);
		last_reads++;
		if (last_error) return last_error;
		msg[1].buf[0] = last_data;
		return 2;
	}
	if (reads > 2 && (msg[0].buf[0]==0xa3 || msg[0].buf[0]==0x9f)) {
		assert(next_frame && registrations==1 && msg[1].len==1);
		assert(msg[0].buf[0] == (id_reads % 2 ? 0x9f : 0xa3));
		id_reads++;
		jiffies += id_latency;
		if (id_reads == id_fail_read) return id_error;
		msg[1].buf[0] = wrong_id ? 0x00 : (id_reads % 2 ? 0x54 : 0x52);
		return 2;
	}
	if (reads>2 && msg[0].buf[0]==0x10 && continuation_error)
		return continuation_error;
"""
LOCK_MOCK = r"""
#include <pthread.h>
#include <stdatomic.h>
#define DEFINE_SPINLOCK(a) pthread_mutex_t a = PTHREAD_MUTEX_INITIALIZER
#define spin_lock_irqsave(p,f) do { (f)=1; assert(!pthread_mutex_lock(p)); } while (0)
#define spin_unlock_irqrestore(p,f) do { assert((f)==1); assert(!pthread_mutex_unlock(p)); } while (0)
"""


def digest(data):
    return hashlib.sha256(data).hexdigest()


def replace_once(text, token, new):
    if text.count(token) != 1:
        raise ValueError(f"Missing or ambiguous fixture marker {token!r}")
    return text.replace(token, new)


def assemble():
    # Reuse input-01 host emulation and touch-04 assertions without editing either.
    header = (BASE / "mock/linux/input.h").read_text()
    header = replace_once(header, "struct input_dev {", """struct input_dev {
        const char *name,*phys;
        struct input_id id;
        int (*open)(struct input_dev *);
        void (*close)(struct input_dev *);
        void *data;""")
    core = (BASE / "test_input.c").read_text()
    core = core[core.index("static const __u8 down"):core.index("static void setup_errors")]
    old = (OLD / "mock_test.c").read_text()
    # In #31 the third fatal case requires a failed ID, not the FF marker alone.
    old=replace_once(old,"if (i==1) failure=-ETIMEDOUT;", "if (i==1) failure=-ETIMEDOUT; if (i==2) wrong_id=1;".replace("; if", ";"+chr(10)+chr(9)*2+"if"))
    # fresh() emulates an independent kernel boot for every scenario.
    old = replace_once(old, "br_ft_attempted=0;",
                       "br_ft_attempted=0; memset(br_ft_stats+2,0,14*sizeof(u32));")
    old = replace_once(old, "stop(s);\n\tfree(private_alloc);",
                       "stop(s);\n\tassert(cases==33);\n\tcheck_additions();\n\tassert(cases==45);\n\tcheck_wait();\n\tassert(cases==62);\n\tcheck_orders();\n\tassert(cases==75);\n\tcheck_recovery();\n\tfree(private_alloc);")
    old = replace_once(old, "int main(void)",
                       (HERE / "mock_status.c").read_text() + "\nint main(void)")
    code = (HERE / "ft3518_touch.c").read_bytes()
    if digest(code) != EXPECTED:
        raise ValueError("Unexpected #31 driver hash")
    # The test harness replaces kernel includes only. Driver bodies stay intact.
    driver = re.sub(r"(?m)^#include <linux/[^>]+>$", "", code.decode())
    mock = replace_once((OLD / "mock.h").read_text(), "if (reads<=2) {",
                        RECHECK + "\n\tif (reads<=2) {")
    marker = "static int i2c_transfer("
    mock = replace_once(mock, marker, (HERE / "mock_bus.h").read_text() + "\n" + marker)
    mock = replace_once(mock, "\treads++;", "trace_message(msg);\n\treads++;")
    unit = "\n".join((CLOCK_MOCK, mock, LOCK_MOCK, driver, core, old))
    return {
        "linux/input.h": header.encode(),
        "linux/input/mt.h": (BASE / "mock/linux/input/mt.h").read_bytes(),
        "test.c": unit.encode(),
    }


def run():
    inputs = {str(p.relative_to(REF)): digest(p.read_bytes()) for p in SOURCES}
    saved = json.loads(RECEIPT.read_text()) if RECEIPT.is_file() else None
    if saved and saved["sha256"] != inputs:
        raise ValueError("Inputs differ from verification.json")
    files = assemble()
    with tempfile.TemporaryDirectory(dir=HERE) as temp:
        t = Path(temp)
        (t / "linux/input").mkdir(parents=True)
        for filename, data in files.items():
            (t / filename).write_bytes(data)
        env = dict(os.environ, TMPDIR=temp)
        cc = subprocess.check_output(["cc", "--version"], text=True).splitlines()[0]
        subprocess.run(["cc", *FLAGS, "test.c", "-o", "test"],
                       cwd=t, env=env, check=True, timeout=40)
        line, result = subprocess.check_output(
            ["./test"], cwd=t, env=env, timeout=30, text=True).splitlines()
    match = re.fullmatch(r"parallel snapshots=(\d+), midrun=(\d+), integrity OK after detach and free", line)
    if not match:
        raise ValueError("Unexpected snapshot summary")
    snapshots, active_samples = map(int, match.groups())
    data = json.loads(result)
    if not 0 < active_samples <= snapshots or data != {
        "passed": True, "cases": 85, "poll_limit": 40000, "bus": "host mock"
    }:
        raise ValueError("Unexpected test result")
    receipt = {
        "profile": "CPH2205 #31 FT3518 host-only",
        "sha256": inputs,
        "mock_sha256": {name: digest(content) for name, content in files.items()},
        "flags": FLAGS,
        "result": data,
        "coverage": {
            "prior_cases": 33, "diagnostic_cases": 12, "first_report_cases": 17,
            "post_contact_cases": 10, "post_gap_grace_polls": 3, "repeated_gestures": 1000,
            "bus_order_cases": 13, "reset_completion_before_id": True,
            "short_completion_before_input": True, "idle_ff00ff_skips_completion": True,
            "extension_includes_final_byte": True, "completion_error_stops": True,
            "ff_wait_ms": 32, "ff_timeout_ms": 180000, "recheck_ms": 2000,
            "ff_waits_before_expiry": 5625, "accepted_rechecks": 90,
            "jiffies_wrap": True, "close_reopen_cannot_extend": True,
            "reset_after_up": True, "bad_id_terminal": True, "partial_id_terminal": True,
            "prefix_and_continuation_faults_during_wait_terminal": True,
            "idle_polls_without_input_or_continuation": 300,
            "single_byte_near_misses": 29, "status_byte_variants": 256,
            "release_on_third_idle": True, "first_error_and_reset": True,
            "stop_reasons": [1, 2, 3, 4, 5, 6],
            "active_transitions": 10000, "release_transitions": 10000,
            "read_after_driver_memory_free": True,
        },
    }
    if saved is None:
        with RECEIPT.open("x") as fp:
            json.dump(dict(receipt, sample={
                "compiler": cc, "snapshots": snapshots, "during_polling": active_samples,
            }), fp, indent=2)
            fp.write("\n")
    elif {k: v for k, v in saved.items() if k != "sample"} != receipt:
        raise ValueError("Reproduction differs from verification.json")
    print(cc)
    print(line)
    print(result)
    print("verification.json", digest(RECEIPT.read_bytes()))


if __name__ == "__main__":
    run()
