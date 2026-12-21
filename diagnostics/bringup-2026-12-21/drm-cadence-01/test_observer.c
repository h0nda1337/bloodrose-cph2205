/* Host fixture only. Simulate security labels and kernel snapshot/status bytes. */
#define _GNU_SOURCE
#include <assert.h>
#include <stdlib.h>
#include <string.h>
#include <sys/xattr.h>
static const char *mode;
static ssize_t test_label(int fd, const char *key, void *buf, size_t cap) {
    (void)fd;
    assert(!strcmp(key,"security.selinux"));
    const char *label=!strcmp(mode,"label") ? "u:object_r:sysfs:s0" : "u:object_r:bloodrose_recovery_cadence:s0";
    assert(strlen(label)+1 <= cap);
    memcpy(buf,label,strlen(label)+1);
    return (ssize_t)strlen(label)+1;
}
#define fgetxattr test_label
#include "observer.h"

int main(int argc,char **argv) {
    assert(argc == 5);
    mode = argv[1]; brcad.usb = atoi(argv[2]);
    assert(fcntl(brcad.usb,F_SETFL,O_NONBLOCK) == 0);
    brcad.attr = open(argv[3], O_RDWR|O_TRUNC|O_CREAT,0600);
    brcad.policy = open(argv[4], O_RDWR|O_TRUNC|O_CREAT,0600);
    assert(brcad.attr >= 0 && brcad.policy >= 0);
    brcad_send("BRCAD/1 BEGIN cap=128 clock=monotonic event=simpledrm_blit_complete\n");
    uint32_t state[5] = {1,0,1,0,1};
    assert(write(brcad.policy,state,sizeof(state))==sizeof(state));
    assert(write(brcad.attr,"0\n",2)==2);
    brcad_tick(0);
    assert(!brcad.authorized && !brcad.emitted && !brcad.stopped);
    state[3]=1;
    if (!strcmp(mode,"permissive")) state[2]=0;
    assert(pwrite(brcad.policy,state,sizeof(state),0)==sizeof(state));
    brcad_tick(0);
    if (!strcmp(mode,"permissive") || !strcmp(mode,"label")) return !brcad.stopped;
    assert(brcad.authorized);
    const unsigned cap= !strcmp(mode,"partial") ? 14 : 128;
    for(unsigned n=1;n<=cap;++n) {
        char text[3072];
        size_t used=(size_t)snprintf(text,sizeof(text),"%u",n);
        for(unsigned i=0;i<n;++i) {
            uint64_t t=brcad.barrier-100000000ULL + i*25000000ULL;
            if(!strcmp(mode,"reset") && n==9 && !i) t--;
            used+=(size_t)snprintf(text+used,sizeof(text)-used," %" PRIu64,t);
        }
        text[used++]='\n';
        assert(ftruncate(brcad.attr,0)==0 && pwrite(brcad.attr,text,used,0)==(ssize_t)used);
        brcad_tick(0);
        if(brcad.stopped) break;
    }
    brcad_tick(1); brcad_end("deadline");
    return 0;
}
