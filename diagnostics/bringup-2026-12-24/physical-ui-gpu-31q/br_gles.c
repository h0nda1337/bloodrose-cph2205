/* SPDX-License-Identifier: MIT
 * EGL 1.5 + GLES 2 compositor for the #31 recovery overlay.
 * Top-left Android rows are deliberately mapped to the first GL readback row.
 * Do not install this as the system EGL implementation.
 */
#include <EGL/egl.h>
#include <EGL/eglext.h>
#include <GLES2/gl2.h>
#include <pthread.h>
#include <string.h>
#include <stdlib.h>
#include <unistd.h>
#include <sys/stat.h>
#if defined(__ANDROID__)
#include <sys/sysmacros.h>
#include <sys/utsname.h>
#include "br_gpu_diag.h"
#endif
#include "br_bounds.h"

/* The previous readback is private to this serialized EGL context. Never
 * infer unchanged pixels from a gralloc address, buffer age or a hash.
 * Pack the logical crop only, comparing every byte before skipping an
 * upload. No borrowed addresses survive the call. */
#define BR_PIXEL_BUDGET (24u*1024u*1024u)
struct br_band { int lo,hi; const uint8_t *packed; };
struct br_match {
    size_t offset;
    int x,y,w,h,sw,sh,format,blend,transform,visible;
    float rgba[4],opacity;
};
struct br_history {
    struct br_match layout[BR_LIMIT];
    int width,height;
    unsigned count;
    size_t capacity;
    uint8_t *pixels;
};
#ifdef BR_HOST_TEST
static size_t test_row_uploads,test_row_reads;
void br_test_cost(size_t *writes,size_t *reads) {
    *writes=test_row_uploads; *reads=test_row_reads;
}
#endif
struct br_texture {
    GLuint handle;
    int w,h,kind;
};
struct br_state {
    struct br_history prev;
    struct br_band ready_rows;
    uint64_t serial;
    int output_pitch;
    EGLDisplay display;
    EGLSurface surface;
    EGLContext context;
    EGLConfig config;
    GLuint program,vbo,white;
    GLint tint,force_opaque,multiply;
    struct br_texture texture[BR_LIMIT];
    int width,height,max_size,max_x,max_y;
    int ready,checked,disabled;
    uint8_t *input,*output;
    size_t in_cap,out_cap;
};
static pthread_mutex_t mutex=PTHREAD_MUTEX_INITIALIZER;
static struct br_state state;
/* Reserved serial 0 forbids partial commit. Never recycle identifiers on a
 * close, resize or an intervening v1 (non-retained) submission. */
static uint64_t last_serial;

static int br_hardware(void) {
#ifdef __ANDROID__
    struct utsname u;
    struct stat st;
    const char *z=getenv("MESA_LOADER_DRIVER_OVERRIDE");
    const char *path=getenv("LIBGL_DRIVERS_PATH");
    const char *thread=getenv("GALLIUM_THREAD");
    return getuid()==1000 && geteuid()==1000 && getgid()==1003 && getegid()==1003 &&
        z && !strcmp(z,"zink") && path && !strcmp(path,"/vendor/lib64") &&
        thread && !strcmp(thread,"0") && !uname(&u) &&
        !strncmp(u.release,"6.6.89-cph2205-lab",sizeof("6.6.89-cph2205-lab")-1) &&
        !lstat("/dev/dri/renderD128",&st) && S_ISCHR(st.st_mode) &&
        st.st_rdev==makedev(226,128);
#elif defined(BR_HOST_TEST)
    return 1;
#else
#error A host test must be built explicitly
#endif
}
static int br_grow(uint8_t **p,size_t *cap,size_t needed) {
    if (needed<=*cap) return 1;
    void *v=realloc(*p,needed);
    if (!v) return 0;
    *p=v;
    *cap=needed;
    return 1;
}
static GLuint br_shader(GLenum type,const char *s) {
    GLuint id=glCreateShader(type);
    if (!id) return 0;
    glShaderSource(id,1,&s,NULL);
    glCompileShader(id);
    GLint ok=0;
    glGetShaderiv(id,GL_COMPILE_STATUS,&ok);
    if (ok) return id;
    glDeleteShader(id);
    return 0;
}
static void br_filter(GLint mode) {
    glTexParameteri(GL_TEXTURE_2D,GL_TEXTURE_WRAP_S,GL_CLAMP_TO_EDGE);
    glTexParameteri(GL_TEXTURE_2D,GL_TEXTURE_WRAP_T,GL_CLAMP_TO_EDGE);
    glTexParameteri(GL_TEXTURE_2D,GL_TEXTURE_MAG_FILTER,mode);
    glTexParameteri(GL_TEXTURE_2D,GL_TEXTURE_MIN_FILTER,mode);
}
static int br_pipeline(struct br_state *s) {
    static const char vertex[]=
        "attribute vec4 point;\n"
        "varying highp vec2 uv;\n"
        "void main() { uv=point.zw; gl_Position=vec4(point.xy,0.,1.); }\n";
    static const char fragment[]=
        "precision highp float;\n"
        "uniform highp sampler2D image;\n"
        "uniform vec4 tint;\n"
        "uniform float force_opaque, multiply;\n"
        "varying highp vec2 uv;\n"
        "void main() {\n"
        " vec4 c=texture2D(image,uv);\n"
        " c.a=mix(c.a,1.,force_opaque);\n"
        " c.rgb*=mix(1.,c.a,multiply);\n"
        " gl_FragColor=c*tint;\n"
        "}\n";
    const char *renderer=(const char *)glGetString(GL_RENDERER);
    const char *version=(const char *)glGetString(GL_VERSION);
    if (!renderer || !version) return BR_ID;
#ifdef __ANDROID__
    if (strcmp(renderer,"zink (PowerVR Rogue GM9446)") ||
        !strstr(version,"OpenGL ES 2.0 Mesa 22.1.7")) return BR_ID;
#else
    if (!strstr(renderer,"llvmpipe")) return BR_ID;
#endif
    GLint viewport[2]={0},range[2]={0},bits=0;
    glGetShaderPrecisionFormat(GL_FRAGMENT_SHADER,GL_HIGH_FLOAT,range,&bits);
    glGetIntegerv(GL_MAX_TEXTURE_SIZE,&s->max_size);
    glGetIntegerv(GL_MAX_VIEWPORT_DIMS,viewport);
    s->max_x=viewport[0]; s->max_y=viewport[1];
    if (glGetError()!=GL_NO_ERROR || bits<16 || s->max_size<64 ||
        s->max_x<64 || s->max_y<64) return BR_LIMITS;
    GLuint v=br_shader(GL_VERTEX_SHADER,vertex),f=br_shader(GL_FRAGMENT_SHADER,fragment);
    if (!v || !f) {
        if (v) glDeleteShader(v);
        if (f) glDeleteShader(f);
        return BR_SHADER;
    }
    s->program=glCreateProgram();
    glAttachShader(s->program,v); glAttachShader(s->program,f);
    glBindAttribLocation(s->program,0,"point");
    glLinkProgram(s->program);
    glDeleteShader(v); glDeleteShader(f);
    GLint ok=0;
    glGetProgramiv(s->program,GL_LINK_STATUS,&ok);
    if (!ok) return BR_SHADER;
    glUseProgram(s->program);
    s->force_opaque=glGetUniformLocation(s->program,"force_opaque");
    s->multiply=glGetUniformLocation(s->program,"multiply");
    s->tint=glGetUniformLocation(s->program,"tint");
    GLint image=glGetUniformLocation(s->program,"image");
    if (image<0 || s->force_opaque<0 || s->multiply<0 || s->tint<0) return BR_SHADER;
    glUniform1i(image,0);
    glActiveTexture(GL_TEXTURE0);
    glPixelStorei(GL_PACK_ALIGNMENT,1);
    glPixelStorei(GL_UNPACK_ALIGNMENT,1);
    glGenTextures(1,&s->white);
    glBindTexture(GL_TEXTURE_2D,s->white);
    br_filter(GL_NEAREST);
    const uint8_t white[4]={255,255,255,255};
    glTexImage2D(GL_TEXTURE_2D,0,GL_RGBA,1,1,0,GL_RGBA,GL_UNSIGNED_BYTE,white);
    glGenBuffers(1,&s->vbo);
    glBindBuffer(GL_ARRAY_BUFFER,s->vbo);
    glVertexAttribPointer(0,4,GL_FLOAT,GL_FALSE,0,0);
    glEnableVertexAttribArray(0);
    glDisable(GL_DITHER);
    glDisable(GL_DEPTH_TEST);
    glDisable(GL_CULL_FACE);
    glBlendFunc(GL_ONE,GL_ONE_MINUS_SRC_ALPHA);
    if (glGetError()!=GL_NO_ERROR) return BR_SHADER;
    s->ready=1;
    return BR_DONE;
}
#ifdef __ANDROID__
static unsigned (*br_ahb_status)(void);
#endif
static int br_open(struct br_state *s,int w,int h) {
    if (!s->display) {
        if (!br_hardware()) return BR_NO_DEVICE;
#ifdef __ANDROID__
        /* Hold the exact same private DRI object over a failed eglInitialize.
         * Mesa unloads the object on failure, which would lose the phase. */
        static void *dri;
        if (!dri) dri=dlopen("/vendor/lib64/zink_dri.so",RTLD_NOW|RTLD_LOCAL);
        if (!dri) return br_egl_fallback(br_info(BS_DRI,br_link_detail(dlerror())),0);
        br_ahb_status=(unsigned (*)(void))dlsym(dri,"br_zink_ahb_status_v1");
        unsigned (*progress)(void)=(unsigned (*)(void))dlsym(dri,"br_zink_status_v1");
        if (!progress || !dlsym(dri,"__driDriverGetExtensions_zink"))
            return br_egl_fallback(br_info(BS_DRI_SYMBOL,0),0);
        (void)eglGetError();
#endif
        s->display=eglGetPlatformDisplay(EGL_PLATFORM_SURFACELESS_MESA,NULL,NULL);
        EGLint a=0,b=0;
#ifdef __ANDROID__
        if (!s->display) return br_egl_fallback(br_info(BS_DISPLAY,0),(unsigned)eglGetError());
        if (!eglInitialize(s->display,&a,&b))
            return br_egl_fallback(progress(),(unsigned)eglGetError());
        if (a!=1 || b<5) return br_egl_fallback(br_info(BS_EGL_VERSION,(unsigned)(a*10+b)),0);
#else
        if (!s->display || !eglInitialize(s->display,&a,&b) || a!=1 || b<5) return BR_EGL;
#endif
        const char *vendor=eglQueryString(s->display,EGL_VENDOR);
        if (!vendor || !strstr(vendor,"Mesa") || !eglBindAPI(EGL_OPENGL_ES_API)) return BR_DRIVER;
        EGLint attrs[]={EGL_SURFACE_TYPE,EGL_PBUFFER_BIT,EGL_RENDERABLE_TYPE,EGL_OPENGL_ES2_BIT,
            EGL_RED_SIZE,8,EGL_GREEN_SIZE,8,EGL_BLUE_SIZE,8,EGL_ALPHA_SIZE,8,EGL_NONE};
        EGLint count=0;
        if (!eglChooseConfig(s->display,attrs,&s->config,1,&count) || count!=1) return BR_CONFIG;
        EGLint ver[]={EGL_CONTEXT_CLIENT_VERSION,2,EGL_NONE};
        s->context=eglCreateContext(s->display,s->config,EGL_NO_CONTEXT,ver);
        if (!s->context) return BR_CONFIG;
    }
    if (w!=s->width || h!=s->height) {
        if (s->surface && !eglDestroySurface(s->display,s->surface)) return BR_CONFIG;
        EGLint attrs[]={EGL_WIDTH,w,EGL_HEIGHT,h,EGL_NONE};
        s->surface=eglCreatePbufferSurface(s->display,s->config,attrs);
        if (!s->surface) return BR_CONFIG;
        s->width=w; s->height=h;
    }
    if (!eglBindAPI(EGL_OPENGL_ES_API) ||
        !eglMakeCurrent(s->display,s->surface,s->surface,s->context)) return BR_CURRENT;
    return s->ready?BR_DONE:br_pipeline(s);
}
static int br_visible(const struct br_target *t,const struct br_layer *l) {
    return l->opacity && l->x<t->width && l->y<t->height && l->x+l->w>0 && l->y+l->h>0;
}
static struct br_match br_stamp(const struct br_layer *l) {
    struct br_match d={.x=l->x,.y=l->y,.w=l->w,.h=l->h,.format=l->format,
        .blend=l->blend,.transform=l->transform,.opacity=l->opacity};
    if (l->format==BR_SOLID) memcpy(d.rgba,l->rgba,sizeof(d.rgba));
    else { d.sw=l->sw; d.sh=l->sh; }
    return d;
}
static void br_region(struct br_band *changed,int y,int bottom) {
    if (y<changed->lo) changed->lo=y;
    if (bottom>changed->hi) changed->hi=bottom;
}
static struct br_band br_changes(struct br_history *prev,const struct br_target *t,
                                  struct br_band *bands) {
    const struct br_band full={0,t->height,NULL};
    struct br_match next[BR_LIMIT]={0};
    const int same_size=prev->count && prev->width==t->width && prev->height==t->height;
    struct br_band changed={t->height,0,NULL};
    size_t size=0;
    for (unsigned i=0;i<t->count;++i) {
        const struct br_layer *l=&t->layers[i];
        next[i]=br_stamp(l);
        next[i].visible=br_visible(t,l);
        if (!next[i].visible || l->format==BR_SOLID) continue;
        next[i].offset=size;
        size+=(size_t)l->sw*l->sh*(l->format==BR_565?2:4);
    }
    if (!size || size>BR_PIXEL_BUDGET || !br_grow(&prev->pixels,&prev->capacity,size)) {
        prev->count=0;
        return full;
    }
    /* Both footprints can contribute damage when a layer moves. A
     * disappearing cursor, for example, must reveal its old background.
     * The source texture itself remains valid across a pure translation. */
    for (unsigned i=0;i<prev->count || i<t->count;++i) {
        const struct br_match *old=i<prev->count?prev->layout+i:NULL;
        const struct br_match *now=i<t->count?next+i:NULL;
        if (now && old && !memcmp(now,old,sizeof(*old))) continue;
        if (old && old->visible) br_region(&changed,old->y,old->y+old->h);
        if (now && now->visible) br_region(&changed,now->y,now->y+now->h);
    }
    for (unsigned i=0;i<t->count;++i) {
        const struct br_layer *l=&t->layers[i];
        if (l->format==BR_SOLID || !next[i].visible) continue;
        const size_t bpp=l->format==BR_565?2:4,row=(size_t)l->sw*bpp;
        const uint8_t *src=(const uint8_t *)l->base+(size_t)l->sy*l->stride+l->sx*bpp;
        uint8_t *dst=prev->pixels+next[i].offset;
        const struct br_match *old=prev->layout+i;
        int lo=0,hi=l->sh;
        /* Packed slots are traversed in increasing offset order. Only
         * compare against an old slot when earlier writes cannot overlap
         * it, the GLES texture still has the same shape and the previous
         * draw actually uploaded this slot. */
        if (same_size && i<prev->count && old->visible && old->format==l->format &&
            old->sw==l->sw && old->sh==l->sh && old->offset==next[i].offset) {
            while (lo<hi && !memcmp(dst+lo*row,src+(size_t)lo*l->stride,row)) ++lo;
            while (hi>lo && !memcmp(dst+(hi-1)*row,src+(size_t)(hi-1)*l->stride,row)) --hi;
        }
        bands[i]=(struct br_band){lo,hi,dst};
        if (hi==lo) continue;
        if (row==(size_t)l->stride) memcpy(dst+lo*row,src+lo*row,row*(hi-lo));
        else for (int y=lo;y<hi;++y) memcpy(dst+y*row,src+(size_t)y*l->stride,row);
        int exact=!l->transform && l->sw==l->w && l->sh==l->h;
        br_region(&changed,l->y+(exact?lo:0),l->y+(exact?hi:l->h));
    }
    prev->width=t->width;
    prev->height=t->height;
    prev->count=t->count;
    memcpy(prev->layout,next,sizeof(next));
    if (changed.lo<0) changed.lo=0;
    if (changed.hi>t->height) changed.hi=t->height;
    /* Retain a real draw on unchanged submissions. */
    return same_size && changed.lo<changed.hi ? changed : full;
}
static int br_upload(struct br_state *s,const struct br_layer *l,unsigned index,const struct br_band *band) {
    if (l->format==BR_SOLID) {
        glBindTexture(GL_TEXTURE_2D,s->white);
        return BR_DONE;
    }
    int w=l->sw,h=l->sh;
    if (w>s->max_size || h>s->max_size) return BR_LIMITS;
    int bpp=l->format==BR_565?2:4;
    const uint8_t *p=(const uint8_t *)l->base+(size_t)l->sy*l->stride+(size_t)l->sx*bpp;
    const size_t row=(size_t)w*bpp;
    if (band->packed) p=band->packed;
    else if (row!=(size_t)l->stride || (bpp==2 && ((uintptr_t)p&1))) {
        if (!br_grow(&s->input,&s->in_cap,row*h)) return BR_STORAGE;
        for (int k=0;k<h;k++) memcpy(s->input+k*row,p+(size_t)k*l->stride,row);
        p=s->input;
    }
    struct br_texture *tex=s->texture+index;
    if (!tex->handle) glGenTextures(1,&tex->handle);
    glBindTexture(GL_TEXTURE_2D,tex->handle);
    const int rotated=l->transform&4;
    br_filter((rotated?h:w)==l->w && (rotated?w:h)==l->h?GL_NEAREST:GL_LINEAR);
    GLenum format=bpp==2?GL_RGB:GL_RGBA;
    GLenum type=bpp==2?GL_UNSIGNED_SHORT_5_6_5:GL_UNSIGNED_BYTE;
    if (tex->w==w && tex->h==h && tex->kind==bpp) {
        const int lo=band->packed?band->lo:0,hi=band->packed?band->hi:h;
        if (hi>lo) glTexSubImage2D(GL_TEXTURE_2D,0,0,lo,w,hi-lo,format,type,p+row*lo);
#ifdef BR_HOST_TEST
        test_row_uploads+=(size_t)(hi-lo);
#endif
    } else {
#ifdef BR_HOST_TEST
        test_row_uploads+=(size_t)h;
#endif
        glTexImage2D(GL_TEXTURE_2D,0,format,w,h,0,format,type,p);
        tex->w=w; tex->h=h; tex->kind=bpp;
    }
    return glGetError()==GL_NO_ERROR?BR_DONE:BR_STORAGE;
}
/* Durations only. The readback interval includes time waiting for GPU
 * completion. These counters never include the calibration submission. */
#if defined(__ANDROID__)
#include <time.h>
#include <android/log.h>
static uint64_t br_now(void) {
    struct timespec t;
    if (clock_gettime(CLOCK_MONOTONIC,&t)) return 0;
    return (uint64_t)t.tv_sec*1000000000u+(uint64_t)t.tv_nsec;
}
static void br_costs(uint64_t upload_ns,uint64_t read_ns) {
    static unsigned count;
    (void)upload_ns;
    (void)read_ns;
    if (count>=1000000) return;
    ++count;
    if (count<8 || (count%8)==0)
        __android_log_print(ANDROID_LOG_INFO,"BloodRoseGLES","br31p %u %u",count,
            br_ahb_status?br_ahb_status():0u);
}
#else
static uint64_t br_now(void) {return 0;}
static void br_costs(uint64_t upload_ns,uint64_t read_ns) {(void)upload_ns;(void)read_ns;}
#endif
static int br_draw(struct br_state *s,const struct br_target *t) {
    const size_t row=(size_t)t->width*4;
    if (!br_grow(&s->output,&s->out_cap,row*t->height)) return BR_STORAGE;
    struct br_band bands[BR_LIMIT]={0};
    uint64_t stamp=br_now();
    struct br_band region=br_changes(&s->prev,t,bands);
    uint64_t upload=br_now()-stamp;
    int partial=region.lo!=0 || region.hi!=t->height;
    if (partial) {
        glEnable(GL_SCISSOR_TEST);
        glScissor(0,region.lo,t->width,region.hi-region.lo);
    }
    glClearColor(0,0,0,1);
    glClear(GL_COLOR_BUFFER_BIT);
    for (unsigned i=0;i<t->count;i++) {
        const struct br_layer *l=t->layers+i;
        if (l->x>=t->width || l->y>=t->height || l->x+l->w<=0 || l->y+l->h<=0 ||
            !l->opacity) continue;
        if (l->w>s->max_x || l->h>s->max_y) return BR_LIMITS;
        stamp=br_now();
        int err=br_upload(s,l,i,bands+i);
        upload+=br_now()-stamp;
        if (err) return err;
        GLfloat v[16];
        for (int j=0;j<4;j++) {
            int x=j&1, y=j>>1;
            int u=(l->transform&4)?y:x;
            int tcoord=(l->transform&4)?1-x:y;
            v[j*4]=x?1.f:-1.f;
            v[j*4+1]=y?1.f:-1.f;
            v[j*4+2]=(float)(u^(l->transform&1));
            v[j*4+3]=(float)(tcoord^((l->transform>>1)&1));
        }
        glViewport(l->x,l->y,l->w,l->h);
        glBufferData(GL_ARRAY_BUFFER,sizeof(v),v,GL_STREAM_DRAW);
        if (l->blend==BR_REPLACE && l->opacity==1.f) glDisable(GL_BLEND);
        else glEnable(GL_BLEND);
        glUniform1f(s->force_opaque,l->blend==BR_REPLACE || l->format!=BR_RGBA?1.f:0.f);
        glUniform1f(s->multiply,l->blend==BR_COVERAGE?1.f:0.f);
        if (l->format==BR_SOLID) {
            const float alpha=(l->blend==BR_REPLACE?1.f:l->rgba[3])*l->opacity;
            glUniform4f(s->tint,l->rgba[0]*alpha,l->rgba[1]*alpha,l->rgba[2]*alpha,alpha);
        } else {
            glUniform4f(s->tint,l->opacity,l->opacity,l->opacity,l->opacity);
        }
        glDrawArrays(GL_TRIANGLE_STRIP,0,4);
    }
    if (glGetError()!=GL_NO_ERROR) return BR_DRAW;
    /* Rebuild all layers of the damaged band. Keep the last validated
     * readback outside this band, independent of pbuffer preservation. */
    if (partial) glDisable(GL_SCISSOR_TEST);
    stamp=br_now();
    glReadPixels(0,region.lo,t->width,region.hi-region.lo,GL_RGBA,GL_UNSIGNED_BYTE,
                 s->output+row*region.lo);
#ifdef BR_HOST_TEST
    test_row_reads+=(size_t)(region.hi-region.lo);
#endif
    uint64_t read_ns=br_now()-stamp;
    if (glGetError()!=GL_NO_ERROR) return BR_READ;
    s->ready_rows=region;
    if (s->checked) br_costs(upload,read_ns);
    return BR_DONE;
}
/* One deterministic calibration submission, excluded from UI evidence.
 * Use a textured base and a second translucent layer. Reject wrong colors,
 * swapped rows and wrong blend mode before touching the scanout. */
static int br_calibrate(struct br_state *s) {
    uint8_t sample[2][2][4]={{{0,0,200,255},{100,0,0,255}},
                             {{0,150,0,255},{60,60,60,255}}};
    struct br_target t={.width=2,.height=2,.count=2,
        .layers={{.base=sample,.width=2,.height=2,.stride=8,.length=sizeof(sample),
                   .sw=2,.sh=2,.w=2,.h=2,.format=BR_RGBA,.blend=BR_REPLACE,.opacity=1.f},
                  {.x=0,.y=0,.w=1,.h=1,.opacity=.5f,.rgba={1,0,0,1},
                   .format=BR_SOLID,.blend=BR_PREMULT}}};
    const uint8_t expect[16]={128,0,100,255,100,0,0,255,0,150,0,255,60,60,60,255};
    int e=br_draw(s,&t);
    if (e) return e;
    for (int i=0;i<16;i++) if (abs((int)s->output[i]-expect[i])>1) return BR_CHECK;
    s->checked=1;
    return BR_DONE;
}
static void br_close(struct br_state *s) {
    if (s->display) {
        if (eglGetCurrentContext()==s->context)
            eglMakeCurrent(s->display,EGL_NO_SURFACE,EGL_NO_SURFACE,EGL_NO_CONTEXT);
        if (s->surface) eglDestroySurface(s->display,s->surface);
        if (s->context) eglDestroyContext(s->display,s->context);
        eglTerminate(s->display);
    }
    free(s->prev.pixels); free(s->input); free(s->output);
    memset(s,0,sizeof(*s));
}
#ifdef BR_HOST_TEST
void br_test_end(void) { br_close(&state); }
#endif
int br_compose_retained_v2(const struct br_target *t,struct br_retained *out) {
    const uint64_t offered=out?out->serial:0;
    if (out) *out=(struct br_retained){0};
    if (!br_validate(t) || t->width<2 || t->height<2) return BR_BAD;
    if (pthread_mutex_lock(&mutex)) return BR_REJECTED;
    struct br_state *s=&state;
    int rc=s->disabled;
    const int retained=offered && offered==s->serial && t->width==s->width &&
        t->height==s->height && t->stride==s->output_pitch;
    s->serial=0;
    if (!rc && eglGetCurrentContext()!=EGL_NO_CONTEXT) rc=BR_REJECTED;
    if (!rc) {
        rc=br_open(s,t->width,t->height);
        if (!rc && !s->checked) rc=br_calibrate(s);
        if (!rc) rc=br_draw(s,t);
        if (!rc && !eglMakeCurrent(s->display,EGL_NO_SURFACE,EGL_NO_SURFACE,EGL_NO_CONTEXT))
            rc=BR_DETACH;
        if (rc) {
            br_close(s);
            s->disabled=rc;
        } else {
            const size_t row=(size_t)t->width*4;
            int first=0,limit=t->height;
            if (retained && s->ready_rows.lo>=0 && s->ready_rows.hi<=t->height &&
                s->ready_rows.lo<s->ready_rows.hi) {
                first=s->ready_rows.lo;
                limit=s->ready_rows.hi;
            }
            if ((size_t)t->stride==row) {
                size_t offset=(size_t)first*row;
                memcpy((uint8_t *)t->base+offset,s->output+offset,row*(limit-first));
            } else for (int y=first;y<limit;y++)
                memcpy((uint8_t *)t->base+(size_t)y*t->stride,s->output+(size_t)y*row,row);
            if (out) {
                s->output_pitch=t->stride;
                if (last_serial<UINT64_MAX) s->serial=++last_serial;
                *out=(struct br_retained){s->serial,first,limit};
            }
        }
    }
    pthread_mutex_unlock(&mutex);
    return rc;
}
int br_compose_v1(const struct br_target *t) {
    return br_compose_retained_v2(t,NULL);
}
