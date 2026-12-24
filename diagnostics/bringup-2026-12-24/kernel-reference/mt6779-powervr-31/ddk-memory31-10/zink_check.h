/* SPDX-License-Identifier: MIT
 * Account only for incremental GPU work after a valid two-frame control.
 * No raw output from the Android process is returned to the host.
 */
static const char *const zink_lines[]={
    "stage=start frontend=egl driver=zink mesa=22.1.7\n",
    "BR_MESA hal=1\n",
    "BR_MESA instance=1\n",
    "BR_MESA device=1\n",
    "stage=egl version=1.5 vendor=Mesa Project\n",
    "stage=context renderer=zink (PowerVR Rogue GM9446) version=OpenGL ES 2.0 Mesa 22.1.7\n",
    "stage=draw shader=GLSL_ES_100 texture=RGBA8_2x2\n",
    "stage=gles frame=0 pixels=4096 mismatches=0\n",
    "stage=gles frame=1 pixels=4096 mismatches=0\n",
    "stage=gles frame=2 pixels=4096 mismatches=0\n",
    "stage=gles frame=3 pixels=4096 mismatches=0\n",
    "result=gm9446_egl_gles_ok\n",
};
/* check_base_requirements() in Mesa 22.1.7 prints "%s " for each missing item.
 * The original host summary used strip(). The last space is part of raw stderr. */
static const char zink_warning[]="WARNING: Some incorrect rendering might occur because the selected Vulkan device (PowerVR Rogue GM9446) doesn't support base Zink requirements: feats.features.fillModeNonSolid have_EXT_custom_border_color have_EXT_line_rasterization \n";
enum { ZINK_STEPS=sizeof(zink_lines)/sizeof(zink_lines[0]) };

static void parse_zink(char *out,size_t size,struct vk_result *x)
{
    if (size>=BR_VK_LIMIT || memchr(out,'\0',size)) { x->log_error=1; return; }
    out[size]=0;
    struct hash256 digest;
    hash_init(&digest);
    hash_update(&digest,(const unsigned char *)out,size);
    hash_final(&digest,x->mesa_sha);
    x->log_size=(int)size;
    const char *p=out;
    while (*p) {
        if (x->stage==4 && !x->um[0] && !strncmp(p,zink_warning,sizeof(zink_warning)-1)) {
            x->um[0]=1;
            p+=sizeof(zink_warning)-1;
            continue;
        }
        if (x->stage==ZINK_STEPS) {x->log_error=2; break;}
        const size_t n=strlen(zink_lines[x->stage]);
        if (strncmp(p,zink_lines[x->stage],n)) {
            x->log_error=3;
            break;
        }
        ++x->stage;
        p+=n;
    }
    x->valid=x->stage==ZINK_STEPS && !x->log_error && !x->sig && !x->status && !x->setup;
}

static int count_before(const char *str,const char *tag,unsigned *n)
{
    const char *s=strstr(str,tag);
    if (!s) return -1;
    s+=strlen(tag);
    size_t len=strspn(s,"0123456789");
    if (!len || len>7 || s[len]!='\n' || strstr(s,tag)) return -1;
    *n=(unsigned)strtoul(s,NULL,10);
    return 0;
}
static int zink_gate(const struct vk_result *v,unsigned *calls,unsigned *jobs,unsigned *ctx)
{
    if (!v->valid || v->setup || v->status || v->sig || v->log_error ||
        v->stage!=10 || v->log_size!=287 || !phase_guard() ||
        bootstrap_verify_disk_inventory()) return 0;
    char buf[1024];
    if (bootstrap_read_small("/sys/module/pvrsrvkm/parameters/br_memory",buf,sizeof(buf),0) ||
        !strstr(buf,"\nbr_rejects=0\n") || !strstr(buf,"\nsvc_fail=0\n") ||
        !strstr(buf,"\nsvc_cpuerr=0\n") || !strstr(buf,"\nerr_ta3d=0\n") ||
        count_before(buf,"\nbr_calls=",calls) || count_before(buf,"\nop_ta3d=",jobs) ||
        count_before(buf,"\nop_context=",ctx)) return 0;
    return *jobs==2 && *ctx==1 && *calls>0;
}
static int zink_report(int attempted,const struct vk_result *x,unsigned calls,unsigned jobs,unsigned ctx)
{
    if (report("zink_hash=%s\n",*x->mesa_sha?x->mesa_sha:"none")) return -1;
    if (report("zink_dri=%s\n",ZINK_DRIVER_SHA)) return -1;
    return report("zink_attempt=%d\nzink_setup=%d\nzink_status=%d\nzink_signal=%d\n"
                  "zink_stage=%d\nzink_completed=%d\nzink_log_size=%d\nzink_log_error=%d\n"
                  "zink_warning=%u\nzink_probe=%s\nzink_base_calls=%u\nzink_base_jobs=%u\nzink_base_ctx=%u\n",
                  attempted,x->setup,x->status,x->sig,x->stage,x->valid,x->log_size,
                  x->log_error,x->um[0],ZINK_PROGRAM_SHA,calls,jobs,ctx);
}
