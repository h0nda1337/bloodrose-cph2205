/* Host-only model. Real pthreads, no I/O, no kernel scheduler. */
#include <pthread.h>
#include <stdatomic.h>
#include <stddef.h>
#include <unistd.h>
#define WQ_CPU_INTENSIVE 1
#define WQ_MEM_RECLAIM 2
#define HK_TYPE_WQ 0
#define PF_KTHREAD 1
#define PF_MEMALLOC 2
#define ARRAY_SIZE(x) (sizeof(x) / sizeof((x)[0]))
#define container_of(p,t,f) ((t *)((unsigned char *)(p) - offsetof(t,f)))
#define smp_store_release(p,v) __atomic_store_n((p),(v),__ATOMIC_RELEASE)
#define smp_load_acquire(p) __atomic_load_n((p),__ATOMIC_ACQUIRE)
static unsigned possible = 8, cpu_active_mask = 255, online = 255, hk = 255, local_cpu = 0;
static unsigned long submitted, retired, joined, pending, launches, delay_mask;
static unsigned held, pinned, fail_task, fail_preempt, irq, hotplug, fail_queue, alloc_fail, devm_fail;
static unsigned reclaimed, slot, spawn_early;
static unsigned char *base;
static _Thread_local unsigned lane, writes;
static atomic_uint stores, barriers;
struct task_mock { unsigned flags, cpus_ptr; };
static struct task_mock caller = {0, 255}, *current = &caller;
struct platform_device { int dev; };
struct workqueue_struct { int active; };
static struct workqueue_struct queue_mock;
struct work_struct {
    pthread_t id;
    void (*run)(struct work_struct *);
    unsigned lane, active, initialized, delayed;
};
#define num_possible_cpus() possible
#define in_task() (!fail_task)
#define preemptible() (!fail_preempt)
#define irqs_disabled() irq
#define cpus_read_trylock() (!hotplug && ++held)
#define cpus_read_unlock() do {assert(held==1 && !pinned && !pending); --held;} while(0)
#define migrate_disable() do {assert(!pinned++ && held); slot=0;} while(0)
#define migrate_enable() do {assert(pinned-- == 1 && held);} while(0)
#define smp_processor_id() local_cpu
#define for_each_cpu_and(c,a,b) for ((c)=0;(c)<8;++(c)) if (((a)&(b)) & (1u<<(c)))
#define cpu_online(c) (online & (1u<<(c)))
#define housekeeping_cpu(c,k) (hk & (1u<<(c)))
#define mb() do { assert(!pending && !held && !pinned); atomic_thread_fence(memory_order_seq_cst); } while(0)
static void wmb(void) {
    assert(writes == 800u*540 || (!lane && writes == 2400u*540));
    atomic_fetch_add(&stores, writes); writes = 0;
    atomic_fetch_add(&barriers, 1);
}
static inline void check_store(u64 *address) {
    const unsigned row = writes / 540, col = writes % 540;
    assert((unsigned char *)address == base + (lane*800 + row)*4352 + col*8);
    ++writes;
}
static struct workqueue_struct *alloc_workqueue(const char *name, int flags, int max_active) {
    assert(!strcmp(name,"br-stripes") && flags==3 && !max_active);
    if (alloc_fail) return NULL;
    assert(!queue_mock.active); queue_mock.active = 1;
    return &queue_mock;
}
static void destroy_workqueue(void *ptr) {
    assert(ptr == &queue_mock && queue_mock.active && !pending);
    queue_mock.active = 0; ++reclaimed;
}
static int devm_add_action_or_reset(int *dev, void (*release)(void *), void *ptr) {
    assert(dev && ptr);
    if (devm_fail) release(ptr);
    return devm_fail;
}
static void *execute(void *context) {
    struct work_struct *work = context;
    lane = work->lane;
    if (work->delayed) usleep(1200);
    work->run(work);
    assert(!writes);
    return NULL;
}
#define INIT_WORK_ONSTACK(w,f) do {memset((w),0,sizeof(*(w)));(w)->run=(f);(w)->initialized=1;} while(0)
static bool queue_work_on(unsigned cpu, struct workqueue_struct *wq, struct work_struct *work) {
    assert(held && pinned && work->initialized && !work->active && wq->active);
    assert(cpu!=local_cpu && (online & hk & cpu_active_mask & caller.cpus_ptr & (1u<<cpu)));
    ++submitted; ++slot;
    if (fail_queue == slot) return false;
    work->lane = slot;
    work->delayed = delay_mask & (1u<<slot);
    assert(!pthread_create(&work->id, NULL, execute, work));
    ++launches; work->active = 1; ++pending;
    if (spawn_early) {
        assert(!pthread_join(work->id, NULL));
        work->active = 0; --pending;
    }
    return true;
}
static bool flush_work(struct work_struct *work) {
    assert(held && !pinned && work->initialized);
    ++joined;
    if (!work->active) return false;
    assert(!pthread_join(work->id, NULL));
    work->active = 0; --pending;
    return true;
}
static void destroy_work_on_stack(struct work_struct *work) {
    assert(!work->active && work->initialized); ++retired; work->initialized=0;
}
