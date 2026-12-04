/* SPDX-License-Identifier: BSD-2-Clause
 * Independent pre-policy fork guardian. No exec, mount, relabel or policy write.
 * After READY+EOF child has no FDs and only sleeps/calls terminal callback.
 */
#ifndef _GNU_SOURCE
#define _GNU_SOURCE 1
#endif
#include "watchdog.h"
#include <sys/syscall.h>
#include <sys/prctl.h>
#include <sys/wait.h>
#include <linux/capability.h>
#include <unistd.h>
#include <fcntl.h>
#include <time.h>
#include <signal.h>
#include <poll.h>
#include <errno.h>
#include <string.h>
#include <limits.h>
#include <stdatomic.h>
#define WD_MAGIC UINT64_C(0x4252574452445931)
#define WD_FLAGS UINT64_C(7)
_Static_assert(sizeof(struct br_wd_ready)==56,"ready pipe ABI");
_Static_assert(CAP_SYS_BOOT==22,"Linux capability ABI");
static atomic_flag attempted=ATOMIC_FLAG_INIT;
uint64_t br_wd_now_ns(void){struct timespec t;if(clock_gettime(CLOCK_MONOTONIC,&t)||t.tv_sec<0)return UINT64_MAX;return(uint64_t)t.tv_sec*1000000000+(uint64_t)t.tv_nsec;}
static int close_except(int keep){
    if(keep>0&&syscall(SYS_close_range,0,(unsigned)keep-1,0))return errno;
    if(syscall(SYS_close_range,(unsigned)keep+1,UINT_MAX,0))return errno;
    return 0;
}
#ifdef BR_WD_LAB_HOOKS
void br_wd_lab_reset_once(void){atomic_flag_clear(&attempted);} /* Never present in production objects. */
extern int br_wd_lab_parent_guard(void);
extern int br_wd_lab_child_prepare(void);
extern int br_wd_lab_before_close(void);
extern ssize_t br_wd_lab_ready_write(int,struct br_wd_ready *,size_t);
extern void br_wd_lab_after_ready_write(void);
#endif
#ifndef BR_WD_LAB_HOOKS
static int exact_text(const char *path,const char *wanted){
    char b[128];int f=open(path,O_RDONLY|O_CLOEXEC|O_NOFOLLOW);if(f<0)return 0;
    ssize_t n=read(f,b,sizeof(b));int c=close(f);size_t k=strlen(wanted);
    return !c&&((n==(ssize_t)k&&!memcmp(b,wanted,k))||(n==(ssize_t)k+1&&!memcmp(b,wanted,k)&&(b[k]=='\n'||b[k]=='\0')));
}
static int parent_guard(void){
    if(getpid()!=1||getuid()!=0||geteuid()!=0)return EPERM;
    if(prctl(PR_GET_NO_NEW_PRIVS,0,0,0,0)!=0||prctl(PR_GET_SECCOMP,0,0,0,0)!=0)return EPERM;
    struct __user_cap_header_struct h={.version=_LINUX_CAPABILITY_VERSION_3};struct __user_cap_data_struct d[2]={{0},{0}};
    if(syscall(SYS_capget,&h,&d))return errno;
    if(!(d[0].effective&(1U<<CAP_SYS_BOOT))||!(d[0].permitted&(1U<<CAP_SYS_BOOT)))return EPERM;
    if(!exact_text("/proc/self/attr/current","kernel")||!exact_text("/sys/fs/selinux/enforce","1"))return EPERM;
    errno=0;int fd=open("/sys/fs/selinux/policy",O_RDONLY|O_CLOEXEC|O_NOFOLLOW);int e=errno;
    if(fd>=0){close(fd);return EBUSY;}return e==EINVAL?0:EPERM;
}
static int child_prepare(void){
    struct __user_cap_header_struct h={.version=_LINUX_CAPABILITY_VERSION_3};
    struct __user_cap_data_struct d[2]={{.effective=1U<<CAP_SYS_BOOT,.permitted=1U<<CAP_SYS_BOOT},{0}};
    if(prctl(PR_CAP_AMBIENT,PR_CAP_AMBIENT_CLEAR_ALL,0,0,0))return errno;
    if(syscall(SYS_capset,&h,&d))return errno;
    memset(d,0,sizeof(d));if(syscall(SYS_capget,&h,&d))return errno;
    if(d[0].effective!=(1U<<CAP_SYS_BOOT)||d[0].permitted!=(1U<<CAP_SYS_BOOT)||d[0].inheritable||
       d[1].effective||d[1].permitted||d[1].inheritable)return EPERM;
    if(prctl(PR_SET_NO_NEW_PRIVS,1,0,0,0)||prctl(PR_GET_NO_NEW_PRIVS,0,0,0,0)!=1)return EPERM;
    return 0;
}
#endif
static _Noreturn void terminate_child(const struct br_wd_config *c,enum br_wd_reason why,int e){
    c->terminal(c->context,why,e);
    _exit(BR_WD_CALLBACK_RETURNED); /* Returned reset callback is failure, not a healthy guardian. */
}
static _Noreturn void guardian(const struct br_wd_config *c,int writefd,pid_t parent){
    sigset_t all;sigfillset(&all);
    if(sigprocmask(SIG_SETMASK,&all,NULL))terminate_child(c,BR_WD_CHILD_SETUP,errno);
#ifdef BR_WD_LAB_HOOKS
    int error=br_wd_lab_child_prepare();
#else
    int error=child_prepare();
#endif
    if(error)terminate_child(c,BR_WD_CHILD_SETUP,error);
#ifdef BR_WD_LAB_HOOKS
    error=br_wd_lab_before_close();
    if(error)terminate_child(c,BR_WD_FD_CLOSE,error);
#endif
    error=close_except(writefd);
    if(error)terminate_child(c,BR_WD_FD_CLOSE,error);
    struct br_wd_ready r={.magic=WD_MAGIC,.version=1,.bytes=sizeof(r),.child=(uint32_t)getpid(),
        .parent=(uint32_t)parent,.absolute_deadline_ns=c->absolute_deadline_ns,.flags=WD_FLAGS};
    memcpy(r.nonce,c->nonce,sizeof(r.nonce));
#ifdef BR_WD_LAB_HOOKS
    ssize_t sent=br_wd_lab_ready_write(writefd,&r,sizeof(r));
    int ready_error=sent==(ssize_t)sizeof(r)?0:(sent<0?errno:EIO);
    br_wd_lab_after_ready_write();
#else
    ssize_t sent=write(writefd,&r,sizeof(r));
    int ready_error=sent==(ssize_t)sizeof(r)?0:(sent<0?errno:EIO);
#endif
    /* Parent requires EOF as well as READY: this closes the final child FD.
     * EPIPE/SIGPIPE is blocked and cannot cancel the absolute guardian. */
    close(writefd);
    struct timespec end={.tv_sec=(time_t)(c->absolute_deadline_ns/1000000000),.tv_nsec=(long)(c->absolute_deadline_ns%1000000000)};
    for(;;){int e=clock_nanosleep(CLOCK_MONOTONIC,TIMER_ABSTIME,&end,NULL);
        if(!e)break;
        if(e!=EINTR)terminate_child(c,BR_WD_CLOCK_FAILURE,e);
    }
    terminate_child(c,BR_WD_DEADLINE,ready_error);
}
int br_wd_health(const struct br_wd_handle *h){
    if(!h||h->pid<=1||!h->ready_confirmed)return EINVAL;
    uint64_t now=br_wd_now_ns();if(now==UINT64_MAX)return EIO;if(now>=h->absolute_deadline_ns)return ETIMEDOUT;
    siginfo_t info={0};if(waitid(P_PID,(id_t)h->pid,&info,WEXITED|WNOHANG|WNOWAIT))return errno;
    return info.si_pid?ECHILD:0;
}
static int receive_ready(int fd,const struct br_wd_config *c,struct br_wd_handle *h){
    unsigned char buf[sizeof(struct br_wd_ready)+1];size_t used=0;int eof=0;
    while(!eof){
        uint64_t now=br_wd_now_ns();if(now==UINT64_MAX)return EIO;if(now>=c->ready_deadline_ns)return ETIMEDOUT;
        uint64_t left=c->ready_deadline_ns-now;int ms=(int)((left+999999)/1000000);
        struct pollfd p={.fd=fd,.events=POLLIN};int n=poll(&p,1,ms);
        if(n<0){if(errno==EINTR)continue;return errno;}
        if(!n)continue;
        if(p.revents&(POLLERR|POLLNVAL))return EIO;
        if(!(p.revents&(POLLIN|POLLHUP)))return EIO;
        ssize_t k=read(fd,buf+used,sizeof(buf)-used);
        if(k<0){if(errno==EINTR||errno==EAGAIN)continue;return errno;}
        if(!k){eof=1;break;}used+=(size_t)k;
        if(used>sizeof(struct br_wd_ready))return EPROTO;
    }
    if(used!=sizeof(struct br_wd_ready))return EPROTO;
    uint64_t now=br_wd_now_ns();if(now==UINT64_MAX)return EIO;if(now>=c->ready_deadline_ns)return ETIMEDOUT;
    struct br_wd_ready r;memcpy(&r,buf,sizeof(r));
    if(r.magic!=WD_MAGIC||r.version!=1||r.bytes!=sizeof(r)||r.child!=(uint32_t)h->pid||r.parent!=(uint32_t)getpid()||
       r.absolute_deadline_ns!=h->absolute_deadline_ns||r.flags!=WD_FLAGS||memcmp(r.nonce,h->nonce,sizeof(r.nonce)))return EPROTO;
    h->ready_confirmed=1;return br_wd_health(h);
}
int br_wd_arm(const struct br_wd_config *c,struct br_wd_handle *h){
    if(!h)return EINVAL;
    if(atomic_flag_test_and_set(&attempted))return EALREADY;
    memset(h,0,sizeof(*h));h->pid=-1;
    if(!c)return EINVAL;
    struct br_wd_config snapshot=*c;c=&snapshot; /* Freeze deadline/nonce even if caller input is MAP_SHARED. */
    if(!c->terminal||c->reviewed_direct_boot!=1)return EINVAL;
    uint64_t now=br_wd_now_ns();if(now==UINT64_MAX)return EIO;
    if(c->absolute_deadline_ns<=now||c->absolute_deadline_ns-now>UINT64_C(6000000000)||
       c->ready_deadline_ns<=now||c->ready_deadline_ns>=c->absolute_deadline_ns)return EINVAL;
#ifdef BR_WD_LAB_HOOKS
    int e=br_wd_lab_parent_guard();
#else
    int e=parent_guard();
#endif
    if(e)return e;
    int pipefd[2];if(pipe2(pipefd,O_CLOEXEC|O_NONBLOCK))return errno;
    pid_t parent=getpid(),pid=fork();
    if(pid<0){e=errno;close(pipefd[0]);close(pipefd[1]);return e;}
    if(!pid)guardian(c,pipefd[1],parent);
    h->pid=pid;h->absolute_deadline_ns=c->absolute_deadline_ns;memcpy(h->nonce,c->nonce,sizeof(h->nonce));
    if(close(pipefd[1])){e=errno;close(pipefd[0]);return e;}
    e=receive_ready(pipefd[0],c,h);int closed=close(pipefd[0]);if(!e&&closed)e=errno;
    if(e)h->ready_confirmed=0;
    return e;
}
