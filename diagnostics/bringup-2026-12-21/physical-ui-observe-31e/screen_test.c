/* Linux harness for the actual screen decision and wire encoder. */
#define _GNU_SOURCE
#include <assert.h>
#include <errno.h>
#include <fcntl.h>
#include <inttypes.h>
#include <stdlib.h>
#include <string.h>
#include <stdio.h>
#include <unistd.h>
#include <sys/xattr.h>
#include <sys/stat.h>
#include <sys/statfs.h>
static unsigned calls, mock_race;
static ssize_t read_label(int fd, const char *name, void *buf, size_t size);
#define fgetxattr read_label
#include "handoff/supervisor.h"
#undef fgetxattr

static ssize_t read_label(int fd, const char *name, void *buf, size_t size)
{
    const char value[]="u:object_r:bloodrose_recovery_cadence:s0";
    assert(fd==brcad.attr && !strcmp(name,"security.selinux") && size>sizeof(value));
    ++calls;
    if (mock_race && calls==1) {
        uint32_t version=4;
        assert(pwrite(brcad.policy,&version,sizeof(version),4)==4);
    }
    memcpy(buf,value,sizeof(value));
    return sizeof(value);
}

int main(void)
{
    char raw[128] = {0};
    int channel[2];
    assert(pipe(channel)==0);
    FILE *attr=tmpfile(), *policy=tmpfile();
    assert(attr && policy);
    brcad.attr=fileno(attr);
    brcad.policy=fileno(policy);
    brcad.usb=channel[1];
    brcad.authorized=1;
    brcad.barrier=42;
    uint32_t good[]={1,2,1,3,1};
    uint32_t input[]={BR_INPUT_MAGIC,0x80000081U,0,7,26,0,3,3};
    const uint64_t min=42+BR_TCH_AFTER_NS, max=42+BR_SCREEN_REPORT_NS;
    assert(min<max && BR_SCREEN_REPORT_NS<UINT64_C(410000000000));
    assert(pwrite(brcad.policy,good,sizeof(good),0)==sizeof(good));
    assert(br_screen_finish(1,0) && br_screen_finish(0,41));
    assert(!br_screen_finish(0,min-1) && !calls);
    assert(!br_screen_finish(0,min)); /* no snapshot */
    assert(pwrite(brcad.attr,input,sizeof(input),BR_INPUT_OFFSET)==sizeof(input));
    assert(!br_screen_finish(0,min) && !br_screen_finish(0,max-1));
    assert(br_screen_finish(0,max) && br_screen_finish(0,UINT64_MAX));
    input[2]=0x90000001U; /* extra bit cannot be valid */
    assert(pwrite(brcad.attr,input,sizeof(input),BR_INPUT_OFFSET)==sizeof(input));
    assert(!br_screen_finish(0,min));
    input[2]=0x80000105U;
    assert(pwrite(brcad.attr,input,sizeof(input),BR_INPUT_OFFSET)==sizeof(input));
    assert(!br_screen_finish(0,min-1) && br_screen_finish(0,min));
    calls=0;
    mock_race=1;
    assert(!br_screen_finish(0,min) && calls==2);
    mock_race=0;
    assert(br_screen_finish(0,min));
    brcad.authorized=0;
    assert(!br_screen_finish(0,min));
    brcad.authorized=1;
    br_input_send(brcad_now()+1000000000u);
    close(channel[1]);
    ssize_t n=read(channel[0],raw,sizeof(raw));
    assert(n>0 && n<128);
    fwrite(raw,1,n,stdout);
    fclose(attr);
    fclose(policy);
    close(channel[0]);
    return 0;
}
