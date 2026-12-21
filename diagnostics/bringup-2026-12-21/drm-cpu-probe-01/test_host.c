/* SPDX-License-Identifier: GPL-2.0-only */
/* Simulated Linux host APIs. The publisher and sysfs read callback below
 * are extracted unchanged from the generated source, not from a kernel. */
#define _GNU_SOURCE
#include <assert.h>
#include <errno.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

typedef uint64_t u64;
typedef uint32_t u32;
typedef uint16_t u16;
#define noinline __attribute__((noinline))
#define PAGE_SIZE 4096
#define BITS_PER_LONG 64
#define NR_CPUS 32
#define READ_ONCE(x) (x)
#define WRITE_ONCE(x,y) ((x) = (y))
#define DEFINE_SPINLOCK(x) int x
#define spin_lock_irqsave(lock, flags) do { assert(!pinned && !*(lock)); *(lock) = 1; (flags) = 0; } while (0)
#define spin_unlock_irqrestore(lock, flags) do { assert(*(lock) && !(flags)); *(lock) = 0; } while (0)
struct simpledrm_device { bool br_cadence_enabled; };
struct file; struct kobject; struct kobj_attribute;
struct bin_attribute { unsigned mode; void *write; size_t size; };
#define __BIN_ATTR(name,mode,read,write,size) { (mode), (write), (size) }
#define task_pid_nr(unused) pid
#define __get_free_page(unused) ((unsigned long)malloc(PAGE_SIZE))
#define free_page(ptr) free((void *)(ptr))
#define sysfs_emit(ptr,...) snprintf((ptr),PAGE_SIZE,__VA_ARGS__)
#define sysfs_emit_at(ptr,i,...) snprintf((ptr)+(i),PAGE_SIZE-(i),__VA_ARGS__)
static ssize_t memory_read_from_buffer(char *dst, size_t size, loff_t *offset,
				       const char *src, size_t used)
{
	assert(*offset >= 0);
	if ((size_t)*offset >= used) return 0;
	if (size > used - *offset) size = used - *offset;
	memcpy(dst, src + *offset, size);
	return size;
}

static int pid = 1;
static unsigned pinned, polls, cpu, nr_cpu_ids = 8, running = 5;
static unsigned long mask = 0xff, next_mask = 0xff;
#define cpumask_bits(unused) (&mask)
static unsigned get_cpu(void) { assert(!pinned); pinned = 1; return cpu; }
static void put_cpu(void) { assert(pinned); pinned = 0; }
static unsigned nr_running(void)
{
	assert(pinned);
	++polls;
	mask = next_mask;
	return running;
}
static u64 clock_values[3];
static unsigned clock_pos;
static u64 ktime_get_ns(void)
{
	assert(clock_pos < 3 && pinned == (clock_pos < 2));
	return clock_values[clock_pos++];
}
#include "implementation.h"
static struct simpledrm_device owner = { true };
static void sample(u64 start, u64 end, u64 completion, unsigned issues)
{
	unsigned i = br_cadence_count, old_polls = polls;
	struct br_phase_update phase = { .movie_tag = 12 };
	clock_values[0] = start;
	clock_values[1] = end;
	clock_values[2] = completion;
	clock_pos = 0;
	br_phase_clip(&phase, completion - 90, completion - 80, 0);
	br_cadence_copied(&owner, &phase);
	assert(!pinned && !br_cadence_lock && clock_pos == 3 && polls == old_polls + 1);
	assert(br_cpu.count == i + 1 && br_cadence_count == br_cpu.count);
	assert(br_cpu.magic == BR_CPU_MAGIC && br_cpu.last_completion == completion);
	assert(br_cpu.rows[i].start_ns == start && br_cpu.rows[i].issues == issues);
	assert(br_cpu.rows[i].runnable == running && br_cpu.rows[i].core == cpu);
	assert(br_cpu.rows[i].reserved == 0);
	assert(br_phases.count == br_cpu.count && br_phases.last_completion == completion);
	assert(br_movie.count == br_cpu.count && br_movie.last_completion == completion);
	assert(br_movie.tags[i] == 12 && br_phases.low[i] == 10 && br_phases.clips[i] == 1);
}

static ssize_t snapshot(void *dst, loff_t offset, size_t size)
{
	return br_phase_read(NULL, NULL, &br_cadence_attr, dst, offset, size);
}

static void check_read(void)
{
	unsigned char page[PAGE_SIZE];
	memset(page, 0xa7, sizeof(page));
	assert(br_cadence_attr.mode == 0400 && !br_cadence_attr.write);
	assert(br_cadence_attr.size == BR_CPU_OFFSET + sizeof(br_cpu));
	pid = 2;
	assert(snapshot(page, BR_CPU_OFFSET, PAGE_SIZE) == -EACCES);
	assert(snapshot(page, BR_MOVIE_OFFSET, PAGE_SIZE) == -EACCES);
	assert(snapshot(page, BR_PHASE_OFFSET, PAGE_SIZE) == -EACCES);
	assert(snapshot(page, 0, PAGE_SIZE) == -EACCES);
	pid = 1;
	assert(snapshot(page, BR_CPU_OFFSET, sizeof(br_cpu)-1) == -EINVAL);
	assert(snapshot(page, BR_CPU_OFFSET-1, PAGE_SIZE) == 0);
	assert(snapshot(page, BR_CPU_OFFSET+1, PAGE_SIZE) == 0);
	for (unsigned i = 0; i < PAGE_SIZE; i++) assert(page[i] == 0xa7);
	assert(snapshot(page, BR_CPU_OFFSET, sizeof(br_cpu)) == sizeof(br_cpu));
	assert(!memcmp(page, &br_cpu, sizeof(br_cpu)));
	for (unsigned i = sizeof(br_cpu); i < PAGE_SIZE; i++) assert(page[i] == 0xa7);
	assert(snapshot(page, BR_MOVIE_OFFSET, PAGE_SIZE) == sizeof(br_movie));
	assert(!memcmp(page, &br_movie, sizeof(br_movie)));
	assert(snapshot(page, BR_PHASE_OFFSET, PAGE_SIZE) == sizeof(br_phases));
	assert(!memcmp(page, &br_phases, sizeof(br_phases)));
	assert(snapshot(page, 0, PAGE_SIZE) > 0);
	assert(!pinned && !br_cadence_lock);
}

int main(void)
{
	struct br_phase_update phase = {};
	struct simpledrm_device stranger = { true };
	br_cadence_owner = &owner;
	owner.br_cadence_enabled = false;
	br_cadence_copied(&owner, &phase);
	assert(!polls && !br_cadence_count);
	owner.br_cadence_enabled = true;
	br_cadence_copied(&stranger, &phase);
	assert(!br_cadence_count && !br_cpu.magic && !pinned && !br_cadence_lock);
	sample(100, 120, 200, 0);
	assert(br_cpu.rows[0].online == 255 && br_cpu.rows[0].span_ns == 20);
	check_read();
	struct br_cpu_row empty = {};
	for (unsigned i = 1; i < BR_CPU_MAX; ++i)
		assert(!memcmp(&empty, &br_cpu.rows[i], sizeof(empty)));
	next_mask = 0x7f;
	sample(300, 320, 400, BR_CPU_HOTPLUG);
	cpu = 7;
	sample(500, 520, 600, BR_CPU_TOPOLOGY);
	mask = next_mask = 0xff;
	running = 0;
	sample(700, 720, 800, BR_CPU_EMPTY);
	running = 1;
	sample(900, 890, 1000, BR_CPU_CLOCK);
	sample(999, 1100, 1200, BR_CPU_OVERLAP);
	sample(1300, 1401, 1400, BR_CPU_OVERLAP);
	cpu = 32;
	sample(1500, 1520, 1600, BR_CPU_TOPOLOGY);
	cpu = 31; nr_cpu_ids = 32;
	mask = next_mask = 0x80000001;
	sample(1700, 1720, 1800, 0);
	assert(br_cpu.rows[8].online == 0x80000001);
	sample(1900, 1900 + (1ULL << 32), 2000 + (1ULL << 32), BR_CPU_CLOCK);
	for (unsigned i = br_cadence_count; i < BR_CPU_MAX; ++i) {
		u64 now = br_cpu.last_completion + 100;
		sample(now, now+20, now+100, 0);
	}
	check_read();
	unsigned old_polls = polls;
	br_cadence_copied(&owner, &phase);
	assert(br_cpu.count == BR_CPU_MAX && polls == old_polls);
	/* A mock buffer returned via stdout for a separate ABI check. */
	assert(fwrite(&br_cpu, sizeof(br_cpu), 1, stdout) == 1);
	assert(fwrite(br_cadence_ns, sizeof(br_cadence_ns), 1, stdout) == 1);
	return 0;
}
