/* SPDX-License-Identifier: BSD-2-Clause
 * Real local fork/pipe/close_range/time tests, NEVER links restart_callback.c.
 * Terminal callback records shared memory and returns; no reboot or policy load.
 */
#ifndef _GNU_SOURCE
#define _GNU_SOURCE 1
#endif
#include "watchdog.h"
#include <sys/mman.h>
#include <sys/wait.h>
#include <unistd.h>
#include <signal.h>
#include <time.h>
#include <stdatomic.h>
#include <stdio.h>
#include <stdlib.h>
#include <errno.h>
#include <string.h>
#include <fcntl.h>
#include <poll.h>
static unsigned checks,reaped;static int scenario;
struct shared { _Atomic unsigned calls;_Atomic uint64_t when;_Atomic int why,error,ready_error,mutation_window,mutated; };
static struct shared *shared;
void br_wd_lab_reset_once(void);
#define T(x) do{if(!(x)){fprintf(stderr,"test line%d: %s errno%d\n",__LINE__,#x,errno);abort();}++checks;}while(0)
static void pause_ns(uint64_t n){struct timespec t={(time_t)(n/1000000000),(long)(n%1000000000)};while(nanosleep(&t,&t)&&errno==EINTR){} }
static void lab_terminal(void *ctx,enum br_wd_reason why,int error){struct shared *s=ctx;atomic_store(&s->why,why);atomic_store(&s->error,error);atomic_store(&s->when,br_wd_now_ns());atomic_fetch_add(&s->calls,1);}
int br_wd_lab_parent_guard(void){return scenario==1?EPERM:0;}
int br_wd_lab_child_prepare(void){return scenario==2?EPERM:0;}
int br_wd_lab_before_close(void){return scenario==3?ENOSYS:0;}
ssize_t br_wd_lab_ready_write(int fd,struct br_wd_ready *p,size_t size){
    if(scenario==4)p->nonce[0]^=1;
    if(scenario==5)size=8;
    if(scenario==6)pause_ns(70000000);
    if(scenario==11){atomic_store(&shared->mutation_window,1);for(int i=0;i<1000&&!atomic_load(&shared->mutated);++i)pause_ns(100000);}
    if(scenario==8){atomic_store(&shared->ready_error,EIO);errno=EIO;return -1;}
    ssize_t n=write(fd,p,size);if(n<0)atomic_store(&shared->ready_error,errno);return n;
}
void br_wd_lab_after_ready_write(void){if(scenario==7)pause_ns(70000000);}
static struct br_wd_config config(void){
    uint64_t now=br_wd_now_ns();struct br_wd_config c={.absolute_deadline_ns=now+180000000,.ready_deadline_ns=now+110000000,.reviewed_direct_boot=1,.terminal=lab_terminal,.context=shared};
    for(unsigned i=0;i<sizeof(c.nonce);++i)c.nonce[i]=(unsigned char)(i+1);
    if(scenario==6||scenario==7)c.ready_deadline_ns=now+20000000;
    return c;
}
static uint64_t run_case(int which){
    br_wd_lab_reset_once();scenario=which;memset(shared,0,sizeof(*shared));
    int tty_sim[2];T(pipe2(tty_sim,O_CLOEXEC|O_NONBLOCK)==0);
    struct br_wd_config c=config(),*input=&c;pid_t mutator=-1;
    if(which==11){
        input=mmap(NULL,sizeof(c),PROT_READ|PROT_WRITE,MAP_SHARED|MAP_ANONYMOUS,-1,0);T(input!=MAP_FAILED);*input=c;
        mutator=fork();T(mutator>=0);
        if(!mutator){for(int i=0;i<1000&&!atomic_load(&shared->mutation_window);++i)pause_ns(100000);
            if(!atomic_load(&shared->mutation_window))_exit(90);
            input->absolute_deadline_ns+=500000000;input->nonce[0]^=255;atomic_store(&shared->mutated,1);_exit(0);}
    }
    struct br_wd_handle h;int error=br_wd_arm(input,&h);
    int should_ready=which==0||which==9||which==10||which==11;
    T((error==0)==should_ready);
    if(which==1){T(h.pid==-1);T(!atomic_load(&shared->calls));close(tty_sim[0]);close(tty_sim[1]);return 0;}
    T(h.pid>1);
    struct br_wd_handle second={.pid=-1};T(br_wd_arm(&c,&second)==EALREADY&&second.pid==-1);
    if(should_ready){
        T(h.ready_confirmed&&br_wd_health(&h)==0);
        T(close(tty_sim[1])==0);tty_sim[1]=-1;
        struct pollfd p={.fd=tty_sim[0],.events=POLLIN};T(poll(&p,1,30)==1);char x;
        T(read(tty_sim[0],&x,1)==0); /* Child TTY duplicate closed BEFORE READY, not only on expiry. */
        T(!atomic_load(&shared->calls));
    }else T(!h.ready_confirmed);
    if(which==9)for(int i=0;i<10;++i){T(kill(h.pid,SIGUSR1)==0);pause_ns(2000000);} /* blocked signals cannot reset/cancel clock */
    if(which==10){pause_ns(250000000);T(atomic_load(&shared->calls)==1);T(atomic_load(&shared->when)<br_wd_now_ns());}
    int status;pid_t got;do{got=waitpid(h.pid,&status,0);}while(got<0&&errno==EINTR);
    T(got==h.pid&&WIFEXITED(status)&&WEXITSTATUS(status)==BR_WD_CALLBACK_RETURNED);++reaped;
    if(which==11){T(waitpid(mutator,&status,0)==mutator&&WIFEXITED(status)&&WEXITSTATUS(status)==0);++reaped;
        T(h.absolute_deadline_ns==c.absolute_deadline_ns&&h.nonce[0]==c.nonce[0]);T(munmap(input,sizeof(c))==0);}
    T(atomic_load(&shared->calls)==1);
    int reason=atomic_load(&shared->why);uint64_t at=atomic_load(&shared->when),late=0;
    if(which==2)T(reason==BR_WD_CHILD_SETUP&&atomic_load(&shared->error)==EPERM);
    else if(which==3)T(reason==BR_WD_FD_CLOSE&&atomic_load(&shared->error)==ENOSYS);
    else{T(reason==BR_WD_DEADLINE);T(at>=c.absolute_deadline_ns);late=at-c.absolute_deadline_ns;T(late<1000000000);}
    if(which==6)T(atomic_load(&shared->ready_error)==EPIPE); /* Parent timeout doesn't cancel guardian. */
    T(br_wd_health(&h)!=0);
    close(tty_sim[0]);if(tty_sim[1]>=0)close(tty_sim[1]);return late;
}
int main(void){
    shared=mmap(NULL,sizeof(*shared),PROT_READ|PROT_WRITE,MAP_SHARED|MAP_ANONYMOUS,-1,0);T(shared!=MAP_FAILED);
    uint64_t maximum=0;
    for(int i=0;i<=11;++i){uint64_t n=run_case(i);if(n>maximum)maximum=n;}
    scenario=0;br_wd_lab_reset_once();struct br_wd_config c=config();struct br_wd_handle h;
    c.reviewed_direct_boot=0;T(br_wd_arm(&c,&h)==EINVAL&&h.pid==-1);
    br_wd_lab_reset_once();c=config();c.terminal=NULL;T(br_wd_arm(&c,&h)==EINVAL&&h.pid==-1);
    br_wd_lab_reset_once();c=config();c.absolute_deadline_ns=br_wd_now_ns()-1;T(br_wd_arm(&c,&h)==EINVAL&&h.pid==-1);
    br_wd_lab_reset_once();c=config();c.absolute_deadline_ns=br_wd_now_ns()+7000000000;T(br_wd_arm(&c,&h)==EINVAL&&h.pid==-1);
    br_wd_lab_reset_once();c=config();c.ready_deadline_ns=c.absolute_deadline_ns;T(br_wd_arm(&c,&h)==EINVAL&&h.pid==-1);
    T(munmap(shared,sizeof(*shared))==0);
    printf("{\"scope\":\"LOCAL_REAL_PROCESS_LAB_CALLBACK_ONLY\",\"checks\":%u,\"scenarios\":12,\"children_reaped\":%u,\"max_deadline_lateness_ns\":%llu,\"real_reboots\":0,\"policy_loads\":0,\"privilege_preparation_mocked\":true}\n",checks,reaped,(unsigned long long)maximum);
    return 0;
}
