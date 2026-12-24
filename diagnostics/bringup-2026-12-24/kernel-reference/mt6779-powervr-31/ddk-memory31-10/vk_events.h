/* SPDX-License-Identifier: MIT
 * Android API 30 per-process logger. Only count categories and named DDK
 * errors during our own test. Never forward arbitrary message text.
 */
#include <stdatomic.h>
#include <android/log.h>

static const char *const ddk_status[]={
    "PVRSRV_OK",
#define PVRE(name) #name,
#include "pvrsrv_errors.h"
#undef PVRE
};
static const char *const topics[]={
    "PMR","eap","DevMem","Alloc","alloc","irtual","eserv","page",
    "Page","apping","Map","map","ddress","ontigu","egion","sync",
    "Fence","DMA","ion_","bridge","ridge","space","lign","memory",
    "unsupported","denied","annot","ndroid","issing","initiali","unknown","ize",
    "device","Resource","/dev/","open","gralloc","allocate","image","buffer",
    "function","Handle","parameter","No such","not found","Bad","Invalid","failed",
    "device memory","version","size","incompat","PageSize","context","out of","heap",
    "irtualRange","XMap","Import","DevmemX","MMU","ION","phys","Error"
};
static _Atomic unsigned total_events, warning_events, hits[4], first_error, last_error;
static _Atomic unsigned bind_phase, first_phase, first_warning;
static int enabled;
static void capture_event(const struct __android_log_message *m)
{
    if (!m || !m->message || m->priority<ANDROID_LOG_INFO)
        return;
    unsigned when=atomic_load(&bind_phase);
    const char *s=m->message;
    atomic_fetch_add(&total_events,1);
    if (m->priority>=ANDROID_LOG_WARN) {
        unsigned zero=0;
        atomic_fetch_add(&warning_events,1);
        atomic_compare_exchange_strong(&first_warning,&zero,when);
    }
    if (when<2 && m->priority<ANDROID_LOG_WARN) return;
    unsigned words[4]={0};
    for (size_t i=0;i<sizeof(topics)/sizeof(topics[0]);++i) {
        if (strstr(s,topics[i]))
            words[i>>4]|=1u<<(i&15);
    }
    for (unsigned i=0;i<4;i++) atomic_fetch_or(hits+i,words[i]);
    const char *err=strstr(s,"PVRSRV_ERROR_");
    if (err) {
        unsigned code=9999;
        for (unsigned i=1;i<sizeof(ddk_status)/sizeof(ddk_status[0]);i++) {
            size_t n=strlen(ddk_status[i]);
            if (!strncmp(err,ddk_status[i],n) && !((err[n]>='A'&&err[n]<='Z') ||
                (err[n]>='0'&&err[n]<='9') || err[n]=='_')) {
                code=i;break;
            }
        }
        unsigned zero=0;
        if (atomic_compare_exchange_strong(&first_error,&zero,code))
            atomic_store(&first_phase,when);
        atomic_store(&last_error,code);
    }
}
static void start_events(void)
{
    atomic_store(&bind_phase,1);
    __android_log_set_logger(capture_event);
    __android_log_set_minimum_priority(ANDROID_LOG_INFO);
    enabled=1;
}
static void emit_events(void)
{
    if (!enabled) return;
    fprintf(stderr,"BR_UM %u %u %u %u %u %u %u %u %u %u\n",
            atomic_load(&total_events),atomic_load(&warning_events),
            atomic_load(&first_error),atomic_load(&last_error),
            atomic_load(&first_phase),atomic_load(&first_warning),
            atomic_load(hits),atomic_load(hits+1),atomic_load(hits+2),atomic_load(hits+3));
}
