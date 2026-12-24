/* SPDX-License-Identifier: MIT
 * Bounded, non-interactive Vulkan stage. The host receives counts only.
 * Require the complete deterministic readback transcript from a process whose
 * binary, HAL and library closure were checked before it was executed.
 */
#include "vk_runtime.h"
#define BR_GOOD "BR_VK status=offscreen-gm9446 verified=1 vendor=0x1010 device=0x24208504 driver=5776728 frames=2 pixels=24576 bad=0\n"
static const char *const milestones[]={
    "BR_STAGE 1\n","BR_STAGE 2\n","BR_STAGE 3\n","BR_STAGE 4\n","BR_STAGE 5\n",
    "BR_STAGE 6\n","BR_STAGE 7\n","BR_STAGE 8\n","BR_STAGE 9\n","BR_STAGE 10\n"
};
enum { BR_VK_LIMIT=8192 };
struct vk_result {
    int setup, status, sig, stage, err, result, valid, log_size, log_error;
};

static void parse_vk(char *out,size_t size,struct vk_result *x)
{
    if (size>=BR_VK_LIMIT || memchr(out,'\0',size)) {
        x->log_error=1;
        return;
    }
    out[size]=0;
    x->log_size=(int)size;
    const char *p=out;
    for (unsigned i=0; i<sizeof(milestones)/sizeof(milestones[0]); ++i) {
        size_t n=strlen(milestones[i]);
        if (strncmp(p,milestones[i],n)) break;
        p+=n;
        ++x->stage;
    }
    if (x->stage==10 && !strcmp(p,BR_GOOD) && !x->sig && !x->status && !x->setup) {
        x->valid=1;
        return;
    }
    static const char *const tags[]={
        "kernel-or-render-node","dlopen","hal-module","hal-open","hal-device","hal-api",
        "vkCreateInstance","vkGetDeviceProcAddr","vkEnumeratePhysicalDevices","expected-renderer-not-present",
        "graphics-queue","vkCreateDevice","vkAllocateMemory","memory_type","vkMapMemory",
        "vkCreateShaderModule","vkCreateGraphicsPipelines","vkQueueSubmit","vkWaitForFences",
        "vkInvalidateMappedMemoryRanges","wrong-rgba","stale-frame-not-detected","hal-close",
        "vkCreateImage","vkBindImageMemory","vkCreateBuffer","vkBindBufferMemory","vkCreateFence",
        "vkCreateRenderPass","vkCreateCommandPool","CANNOT LINK EXECUTABLE","Fatal signal",
    };
    for (size_t i=0; i<sizeof(tags)/sizeof(tags[0]); ++i)
        if (strstr(p,tags[i])) {x->err=(int)i+1;break;}
    const char *result=strstr(p," result=");
    if (result) {
        char *end;
        errno=0;
        long n=strtol(result+8,&end,10);
        if (end>result+8 && !errno && n>=INT32_MIN && n<=INT32_MAX) x->result=(int)n;
    }
    if (!x->err) x->err=99;
}

static int vk_run(struct vk_result *x)
{
    unsigned minor_num=0;
    if (!phase_guard() || bootstrap_verify_disk_inventory()) return 11;
    int setup=vk_unpack();
    if (setup) return setup;
    if (!phase_guard() || bootstrap_verify_disk_inventory()) return 12;
    if (read_devid(SYNC,10,-1,&minor_num) || vk_grant(NODE,226,128) ||
        vk_grant("/dev/pvr_sync",10,minor_num) || vk_stddev()) return 13;
    int pipefd[2];
    if (pipe2(pipefd,O_CLOEXEC)) return 14;
    if (pipefd[1]<3 || fcntl(pipefd[0],F_SETFL,O_NONBLOCK)==-1) {
        close(pipefd[0]);close(pipefd[1]); return 15;
    }
    pid_t child=fork();
    if (!child) vk_exec("/system/bin/br_vk",pipefd[1]);
    close(pipefd[1]);
    if (child<0) {close(pipefd[0]); return 16;}
    int64_t start=monotonic_ms();
    int status=0, rc=0;
    size_t used=0;
    char raw[BR_VK_LIMIT];
    for (;;) {
        ssize_t n=read(pipefd[0],raw+used,sizeof(raw)-used);
        if (n>0) used+=(size_t)n;
        else if (n<0 && errno!=EINTR && errno!=EAGAIN) {rc=17;break;}
        if (used==sizeof(raw)) {rc=18;break;}
        pid_t got=waitpid(child,&status,WNOHANG);
        if (got==child) {
            if (WIFEXITED(status)) x->status=WEXITSTATUS(status);
            else { x->status=128; x->sig=WIFSIGNALED(status)?WTERMSIG(status):0; }
            do {
                n=read(pipefd[0],raw+used,sizeof(raw)-used);
                if (n>0) used+=(size_t)n;
            } while (n>0 && used<sizeof(raw));
            if (n!=0 || used==sizeof(raw)) rc=19;
            else parse_vk(raw,used,x);
            break;
        }
        if (got<0 && errno!=EINTR) {rc=20;break;}
        int64_t now=monotonic_ms();
        if (start<0 || now<start || now-start>24000 || !phase_guard()) {rc=21;break;}
        lab_pause(15);
    }
    if (rc && rc!=19 && rc!=20) {
        kill(child,SIGKILL);
        for (unsigned i=0;i<50 && !waitpid(child,&status,WNOHANG);i++) lab_pause(10);
    }
    close(pipefd[0]);
    return rc;
}

static int after_open(const char *data)
{
    return ready(data) && strstr(data,"\nfw_started=1\n") &&
           strstr(data,"\nfw_start=1\n") && strstr(data,"\ninitialise=1\n") &&
           strstr(data,"\npower_step=110\n");
}

static int vk_report(int attempted,const struct vk_result *x)
{
    return report("vk_attempt=%d\nvk_setup=%d\nvk_status=%d\nvk_signal=%d\n"
                  "vk_stage=%d\nvk_err=%d\nvk_result=%d\nvk_log_size=%d\nvk_log_error=%d\n"
                  "vk_completed=%d\nvk_probe=%s\nvk_archive=%s\n",
                  attempted,x->setup,x->status,x->sig,x->stage,x->err,x->result,
                  x->log_size,x->log_error,x->valid,VK_PROBE_SHA,VK_ARCHIVE_SHA);
}
