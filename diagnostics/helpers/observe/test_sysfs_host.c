// SPDX-License-Identifier: BSD-2-Clause
/* All filesystem and process APIs below are mocked; no physical device access. */
#define main audited_observe_main
#define open fake_open
#define read fake_read
#define close fake_close
#define geteuid fake_geteuid
#define getppid fake_getppid
#define uname fake_uname
#define clock_gettime fake_clock_gettime
#define statfs(...) fake_statfs(__VA_ARGS__)
#define fstat fake_fstat
#define opendir fake_opendir
#define readdir fake_readdir
#define closedir fake_closedir
#define realpath fake_realpath
#include "mt6360_observe.c"
#undef main
#undef open
#undef read
#undef close
#undef geteuid
#undef getppid
#undef uname
#undef clock_gettime
#undef statfs
#undef fstat
#undef opendir
#undef readdir
#undef closedir
#undef realpath
#include <assert.h>
#include <stdarg.h>

#define PARENT_PATH "/sys/devices/platform/soc/11016000.i2c/i2c-0/0-0034"
#define CHILD_PATH PARENT_PATH "/bloodrose-mt6360-observe.0.auto"
static const char *scenario;
static char opened[PATH_MAX],preflight[512];
static size_t preflight_size;
static int dir_cursor[4],read_calls,open_calls,clock_calls,policy_reads,snapshot_reads;
static struct dirent entry;
static int is_case(const char *s) {return !strcmp(scenario,s);}
static void replace(char *s,const char *from,const char *to) {
    char tmp[4096],*p=strstr(s,from);assert(p);size_t head=(size_t)(p-s);
    assert(head+strlen(to)+strlen(p+strlen(from))<sizeof(tmp));
    memcpy(tmp,s,head);strcpy(tmp+head,to);strcpy(tmp+head+strlen(to),p+strlen(from));strcpy(s,tmp);
}
static void fixture(void) {
    /* Build the private positive preflight from the exact guard prefix. */
    const char *source_prefix = "BLOODROSE_HOST_PREFLIGHT_V1\nmodel=CPH2205\nserial=";
    FILE *unused=NULL;(void)unused;(void)source_prefix;
    /* PREFLIGHT_PRIVATE_INSERTED */
    if(is_case("wrong-serial"))replace(preflight,"serial=", "serial=WRONG");
    if(is_case("battery-low"))replace(preflight,"battery_percent=80", "battery_percent=19");
    if(is_case("battery-high"))replace(preflight,"battery_percent=80", "battery_percent=101");
    if(is_case("bad-timestamp"))replace(preflight,"observed_utc=2026", "observed_utc=XXXX");
    if(is_case("duplicate-preflight"))strcat(preflight,"normal_boot_completed=0\n");
    preflight_size=strlen(preflight);
}
int fake_open(const char *path,int flags,...) {
    assert((flags&O_ACCMODE)==O_RDONLY);assert(strncmp(path,"/dev/",5));open_calls++;
    if(is_case("missing-optin")&&strstr(path,"bloodrose,observe-only")){errno=ENOENT;return -1;}
    if(is_case("missing-policy")&&strstr(path,"/policy")){errno=ENOENT;return -1;}
    if(is_case("missing-snapshot")&&strstr(path,"/snapshot")){errno=ENOENT;return -1;}
    assert(strlen(path)<sizeof(opened));strcpy(opened,path);return 90;
}
static size_t cell(unsigned char *raw,uint32_t v) {for(unsigned j=0;j<4;j++)raw[j]=(unsigned char)(v>>(24-j*8));return 4;}
ssize_t fake_read(int fd,void *buffer,size_t capacity) {
    unsigned char raw[4096];const void *data=raw;size_t size=0;read_calls++;assert(fd==90);
    if(!strcmp(opened,"/host-preflight.txt")){data=preflight;size=preflight_size;}
    else if(!strcmp(opened,DT_BUS "/compatible")){data="mediatek,mt6779-i2c";size=sizeof("mediatek,mt6779-i2c");}
    else if(!strcmp(opened,"/sys/firmware/devicetree/base/compatible")){data="mediatek,MT6779";size=sizeof("mediatek,MT6779");}
    else if(!strcmp(opened,DT_PARENT "/compatible")){data=is_case("wrong-compatible")?"mediatek,mt6360":"bloodrose,cph2205-mt6360-observe";size=strlen(data)+1;}
    else if(!strcmp(opened,DT_BUS "/reg")) {
        static const uint32_t r[]={0,0x11016000,0,0x1000,0,0x11000500,0,0x80};
        for(size_t i=0;i<ARRAY_SIZE(r);i++)cell(raw+4*i,r[i]);size=sizeof(r);
        if(is_case("wrong-mmio-reg"))raw[7]^=4;
    } else if(!strcmp(opened,DT_BUS "/clock-frequency"))size=cell(raw,is_case("wrong-speed")?400000:100000);
    else if(!strcmp(opened,DT_PARENT "/bloodrose,observe-only"))size=is_case("nonempty-optin")?cell(raw,1):0;
    else if(!strcmp(opened,DT_PARENT "/reg"))size=cell(raw,0x34);
    else if(strstr(opened,"/status")) {
        if(!strcmp(opened,DT_PARENT "/status")||strstr(opened,DT_REGULATORS "/")){data="okay";size=5;}
        else {data="disabled";size=9;}
        if(is_case("mmc-enabled")&&!strcmp(opened,DT_MMC "/status")){data="okay";size=5;}
        if(is_case("sibling-enabled")&&strstr(opened,"subpmic_ldo@64")){data="okay";size=5;}
    } else if(strstr(opened,"/phandle"))size=cell(raw,strstr(opened,"/ldo3/")?98:97);
    else if(strstr(opened,"/regulator-min-microvolt"))size=cell(raw,strstr(opened,"/ldo3/")?1200000:2700000);
    else if(strstr(opened,"/regulator-max-microvolt"))size=cell(raw,3600000);
    else if(!strcmp(opened,DT_MMC "/vmmc-supply"))size=cell(raw,is_case("wrong-supply")?98:97);
    else if(!strcmp(opened,DT_MMC "/vqmmc-supply"))size=cell(raw,98);
    else if(strstr(opened,ADAPTER_CLASS)&&strstr(opened,"/dev")){data=is_case("wrong-minor")?"89:2\n":"89:0\n";size=strlen(data);}
    else if(strstr(opened,"0-0064/name")){data="dummy\n";size=6;}
    else if(strstr(opened,"/policy")) {
        policy_reads++;strcpy((char*)raw,expected_policy);
        if(is_case("policy-reads"))replace((char*)raw,"read_transactions=5", "read_transactions=4");
        if(is_case("policy-writes")||(is_case("changed-policy")&&policy_reads>1))replace((char*)raw,"denied_writes=0", "denied_writes=1");
        if(is_case("policy-irq"))replace((char*)raw,"irq_policy=none", "irq_policy=active");
        if(is_case("policy-extra"))strcat((char*)raw,"read_transactions=5\n");
        size=strlen((char*)raw);
    } else if(strstr(opened,"/snapshot")) {
        snapshot_reads++;unsigned int v[]={0x53,0,0x80,1,0x2d,0xb0,0x80,0x25};
        if(is_case("pmuid-decimal-confusion"))v[0]=53; /* decimal53 != hex53 */
        if(is_case("oem-divergent-selector"))v[5]=0x70;
        snprintf((char*)raw,sizeof(raw),snapshot_format,v[0],v[1],v[2],v[3],v[4],v[5],v[6],v[7]);
        if(is_case("snapshot-provider-count"))replace((char*)raw,"provider_count=2", "provider_count=8");
        if(is_case("snapshot-denied")||(is_case("changed-snapshot")&&snapshot_reads>1))replace((char*)raw,"denied_changes=0", "denied_changes=1");
        if(is_case("snapshot-live"))replace((char*)raw,"sample=probe-cached", "sample=live");
        if(is_case("snapshot-uppercase"))replace((char*)raw,"ldo_09=b0", "ldo_09=B0");
        if(is_case("snapshot-shorthex"))replace((char*)raw,"ldo_09=b0", "ldo_09=b");
        if(is_case("snapshot-extra"))strcat((char*)raw,"provider_count=2\n");
        size=strlen((char*)raw);
    } else if(strstr(opened,REGULATOR_CLASS "/regulator.10/")) {
        if(strstr(opened,"/name")){data="VMC\n";size=4;}
        else if(strstr(opened,"/state")){data=is_case("wrong-state")?"enabled\n":"disabled\n";size=strlen(data);}
        else if(strstr(opened,"/microvolts")){data=is_case("oem-divergent-selector")?"2200000\n":"3000000\n";size=8;}
        else assert(!"unexpected LDO3 attr");
    } else if(strstr(opened,REGULATOR_CLASS "/regulator.11/")) {
        if(strstr(opened,"/name")){data="VMCH\n";size=5;}
        else if(strstr(opened,"/state")){data="disabled\n";size=9;}
        else if(strstr(opened,"/microvolts")){data=is_case("wrong-voltage")?"3000000\n":"2950000\n";size=8;}
        else assert(!"unexpected LDO5 attr");
    } else {assert(!"unexpected mocked file read");}
    if(size>capacity)size=capacity;memcpy(buffer,data,size);return (ssize_t)size;
}
int fake_close(int fd){assert(fd==90);return 0;}
uid_t fake_geteuid(void){return is_case("nonroot")?1000:0;}
pid_t fake_getppid(void){return is_case("wrong-parent")?2:1;}
int fake_uname(struct utsname *u){memset(u,0,sizeof(*u));strcpy(u->release,is_case("wrong-kernel")?"4.19.191+":"6.6.89-cph2205-lab-gebbf6177d5ae-dirty");return 0;}
int fake_clock_gettime(clockid_t id,struct timespec *t){assert(id==CLOCK_MONOTONIC);clock_calls++;t->tv_sec=is_case("expired")||(is_case("deadline-after")&&clock_calls>3)?45:1;t->tv_nsec=clock_calls*1000000;if(is_case("clock-error"))return -1;return 0;}
int fake_statfs(const char *p,struct statfs *s){memset(s,0,sizeof(*s));s->f_type=is_case("wrong-filesystem")?0:!strcmp(p,"/dev")?TMPFS_MAGIC:SYSFS_MAGIC;return 0;}
int fake_fstat(int fd,struct stat *s){assert(fd==90);memset(s,0,sizeof(*s));s->st_mode=is_case("bad-preflight-type")?S_IFDIR:S_IFREG;s->st_size=(off_t)preflight_size;return 0;}
DIR *fake_opendir(const char *p){int id=!strcmp(p,ADAPTER_CLASS)?1:!strcmp(p,PARENT_PATH)?2:!strcmp(p,REGULATOR_CLASS)?3:0;assert(id);dir_cursor[id]=0;if(is_case("missing-adapter")&&id==1)return NULL;return (DIR*)(uintptr_t)id;}
struct dirent *fake_readdir(DIR *d){int id=(int)(uintptr_t)d,n=dir_cursor[id]++;const char *name=NULL;
    if(id==1){if(n==0)name="i2c-0";else if(n==1&&is_case("duplicate-adapter"))name="i2c-1";}
    if(id==2){if(n==0&&!is_case("missing-child"))name="bloodrose-mt6360-observe.0.auto";else if(n==1&&is_case("duplicate-child"))name="bloodrose-mt6360-observe.1.auto";}
    if(id==3){if(n==0)name="regulator.10";if(n==1&&!is_case("missing-rdev"))name="regulator.11";if(n==2)name="regulator.12";}
    if(!name)return NULL;strcpy(entry.d_name,name);return &entry;
}
int fake_closedir(DIR *d){assert((uintptr_t)d<=3);return 0;}
char *fake_realpath(const char *p,char *r){
    if(strstr(p,ADAPTER_CLASS)&&strstr(p,"of_node"))strcpy(r,is_case("wrong-adapter-node")?"/sys/wrong":DT_BUS);
    else if(strstr(p,"0-0034/driver"))strcpy(r,is_case("wrong-parent-driver")?"/sys/bus/i2c/drivers/other":"/sys/bus/i2c/drivers/mt6360");
    else if(strstr(p,"0-0034/of_node"))strcpy(r,DT_PARENT);
    else if(strstr(p,"0-0064/driver"))strcpy(r,is_case("wrong-dummy-driver")?"/sys/bus/i2c/drivers/other":"/sys/bus/i2c/drivers/dummy");
    else if(!strcmp(p,"/sys/bus/i2c/devices/0-0034"))strcpy(r,PARENT_PATH);
    else if(strstr(p,CHILD_NAME)&&strstr(p,"/driver"))strcpy(r,is_case("wrong-child-driver")?"/sys/bus/platform/drivers/other":"/sys/bus/platform/drivers/" CHILD_NAME);
    else if(strstr(p,PARENT_PATH "/" CHILD_NAME))strcpy(r,p);
    else if(strstr(p,REGULATOR_CLASS "/regulator.")) {
        int which=strstr(p,"regulator.10")?0:strstr(p,"regulator.11")?1:2;
        if(strstr(p,"/of_node")){
            if(which==2&&!is_case("third-rdev")){errno=ENOENT;return NULL;}
            strcpy(r,which==0?DT_REGULATORS "/ldo3":which==1?DT_REGULATORS "/ldo5":DT_REGULATORS "/ldo1");
        } else if(which<2)snprintf(r,PATH_MAX,is_case("wrong-rdev-parent")?"/sys/devices/other/regulator/regulator.%d":CHILD_PATH "/regulator/regulator.%d",which+10);
        else strcpy(r,is_case("third-rdev")?CHILD_PATH "/regulator/regulator.12":"/sys/devices/other/regulator/regulator.12");
    } else {assert(!"unexpected realpath");}
    return r;
}
int main(int argc,char **argv){
    assert(argc==2);scenario=argv[1];fixture();
    if(is_case("parser-unit")) {
        char text[1024],truncated[1024];struct cached_sample sample;
        snprintf(text,sizeof(text),snapshot_format,0x53,0,0x80,1,0x2d,0xb0,0x80,0x25);
        assert(parse_snapshot(text,&sample)&&sample.bytes[0]==0x53);
        for(size_t len=0;len<strlen(text);len++){memcpy(truncated,text,len);truncated[len]='\0';assert(!parse_snapshot(truncated,&sample));}
        assert(child_name_valid("bloodrose-mt6360-observe.0.auto"));
        assert(!child_name_valid("bloodrose-mt6360-observe.0/auto"));
        assert(!child_name_valid("bloodrose-mt6360-observe.99999.auto"));
        assert(nominal_voltage(0,0x70)==2200000&&nominal_voltage(0,0x7f)==2300000&&nominal_voltage(0,0x46)==1860000);
        puts("HOST_CASE_PASS=parser-unit");return 0;
    }
    int rc=audited_observe_main();
    if(is_case("good")||is_case("oem-divergent-selector"))assert(rc==0);else assert(rc!=0);
    assert(open_calls>0||rc==77);printf("HOST_CASE_PASS=%s rc=%d mocked_readonly_opens=%d\n",scenario,rc,open_calls);return 0;
}
