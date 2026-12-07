// SPDX-License-Identifier: Apache-2.0
// Copyright The bb2droid Authors

/*
 * BlackBerry Classic (Q20) — q20-gltest: check the GPU driver from a shell.
 *
 * Does the Adreno 225 user-space driver bring up EGL / GLES 2.0 on this
 * kernel's kgsl, without SurfaceFlinger and without Android's EGL wrapper?
 * The driver libraries are opened by path, so the answer does not depend on
 * ro.hardware.egl or on which mode (androidboot.q20.gfx) the system booted in.
 *
 *   stage "gralloc"  gralloc.q20ion alone: ION allocation, lock, cache ops
 *   stage "gles"     pbuffer context, strings, shaders, triangle, texture,
 *                    FBO, glReadPixels, a short 720x720 fill timing
 *   stage "image"    EGLImage of a gralloc.q20ion buffer: sampled by the GPU
 *                    after a CPU write, and rendered by the GPU then read by
 *                    the CPU. This is what SurfaceFlinger and HWUI need.
 *                    Skipped unless ro.hardware.gralloc is q20ion (the driver
 *                    opens the gralloc module by that name) or -I is given.
 *
 * The last line is always
 *   Q20-GLTEST RESULT: PASS|FAIL gralloc=.. gles=.. image=.. [step=<name> reason=...]
 * also on a crash inside the driver and on timeout. Exit status 0 means that
 * no stage failed.
 *
 * Usage: q20-gltest [-n adreno|swiftshader] [-w] [-g module.so] [-t seconds]
 *                   [-k] [-I] [-G] [-b frames]
 *   -n  driver suffix under /vendor/lib/egl (default adreno). "-n swiftshader"
 *       checks the tool itself against the software renderer.
 *   -w  go through Android's libEGL.so / libGLESv2.so instead (the driver the
 *       system chose)
 *   -g  gralloc module (default /vendor/lib/hw/gralloc.q20ion.so)
 *   -t  give up after this many seconds (default 90)
 *   -k  copy every line to /dev/kmsg (ram_console keeps it across a reset)
 *   -I  run stage "image" whatever ro.hardware.gralloc says
 *   -G  skip the gralloc and image stages
 *   -b  frames of the fill timing (default 60, 0 = skip)
 */

#define LOG_TAG "q20-gltest"
#define EGL_EGLEXT_PROTOTYPES 1
#define GL_GLEXT_PROTOTYPES 1

#include <dlfcn.h>
#include <errno.h>
#include <fcntl.h>
#include <pthread.h>
#include <signal.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <sys/sysmacros.h>
#include <time.h>
#include <unistd.h>

#include <EGL/egl.h>
#include <EGL/eglext.h>
#include <GLES2/gl2.h>
#include <GLES2/gl2ext.h>

#include <cutils/properties.h>
#include <hardware/gralloc.h>
#include <hardware/hardware.h>
#include <log/log.h>
#include <nativebase/nativebase.h>

#include "gralloc_priv.h"

/* ------------------------------------------------------------------------- */
/* Output                                                                    */

static int g_kmsg = -1;
static struct timespec g_t0;
static volatile const char* g_step = "start";
static const char* g_res_gralloc = "SKIP";
static const char* g_res_gles = "NOTRUN";
static const char* g_res_image = "SKIP";
static char g_fail_step[64] = "";
static char g_fail_reason[256] = "";

static long ms_now()
{
    struct timespec t;
    clock_gettime(CLOCK_MONOTONIC, &t);
    return (t.tv_sec - g_t0.tv_sec) * 1000 + (t.tv_nsec - g_t0.tv_nsec) / 1000000;
}

static void emit(const char* line)
{
    printf("%s\n", line);
    fflush(stdout);
    ALOGI("%s", line);
    if (g_kmsg >= 0) {
        char buf[600];
        int n = snprintf(buf, sizeof(buf), "q20-gltest: %s\n", line);
        if (n > (int)sizeof(buf) - 1) n = sizeof(buf) - 1;
        if (write(g_kmsg, buf, n) < 0) { /* best effort */ }
    }
}

static void say(const char* fmt, ...) __attribute__((format(printf, 1, 2)));
static void say(const char* fmt, ...)
{
    char msg[900], line[1000];
    va_list ap;
    va_start(ap, fmt);
    vsnprintf(msg, sizeof(msg), fmt, ap);
    va_end(ap);
    snprintf(line, sizeof(line), "[%6ld ms] %s", ms_now(), msg);
    emit(line);
}

static void step(const char* name)
{
    g_step = name;
    say("step %s", name);
}

static bool fail(const char* fmt, ...) __attribute__((format(printf, 1, 2)));
static bool fail(const char* fmt, ...)
{
    char msg[256];
    va_list ap;
    va_start(ap, fmt);
    vsnprintf(msg, sizeof(msg), fmt, ap);
    va_end(ap);
    say("FAIL at step %s: %s", (const char*)g_step, msg);
    if (!g_fail_step[0]) {
        snprintf(g_fail_step, sizeof(g_fail_step), "%s", (const char*)g_step);
        snprintf(g_fail_reason, sizeof(g_fail_reason), "%s", msg);
    }
    return false;
}

static void result_and_exit(int forced_code, const char* forced_reason) __attribute__((noreturn));
static void result_and_exit(int forced_code, const char* forced_reason)
{
    char line[700];
    bool failed = forced_code != 0 || g_fail_step[0] ||
                  !strcmp(g_res_gles, "FAIL") || !strcmp(g_res_gralloc, "FAIL") ||
                  !strcmp(g_res_image, "FAIL");
    if (forced_reason) {
        snprintf(line, sizeof(line),
                 "Q20-GLTEST RESULT: FAIL gralloc=%s gles=%s image=%s step=%s reason=%s",
                 g_res_gralloc, g_res_gles, g_res_image, (const char*)g_step, forced_reason);
    } else if (failed) {
        snprintf(line, sizeof(line),
                 "Q20-GLTEST RESULT: FAIL gralloc=%s gles=%s image=%s step=%s reason=%s",
                 g_res_gralloc, g_res_gles, g_res_image, g_fail_step, g_fail_reason);
    } else {
        snprintf(line, sizeof(line), "Q20-GLTEST RESULT: PASS gralloc=%s gles=%s image=%s",
                 g_res_gralloc, g_res_gles, g_res_image);
    }
    emit(line);
    // No destructors of a 2014 driver on the way out.
    _exit(forced_code ? forced_code : (failed ? 1 : 0));
}

static void on_signal(int sig)
{
    char reason[64];
    snprintf(reason, sizeof(reason), "signal %d (%s)", sig, strsignal(sig));
    // Mark the stage that was running.
    if (!strcmp(g_res_gles, "RUNNING")) g_res_gles = "FAIL";
    if (!strcmp(g_res_gralloc, "RUNNING")) g_res_gralloc = "FAIL";
    if (!strcmp(g_res_image, "RUNNING")) g_res_image = "FAIL";
    result_and_exit(3, reason);
}

static int g_timeout = 90;
static void* watchdog(void*)
{
    sleep(g_timeout);
    char reason[64];
    snprintf(reason, sizeof(reason), "timeout after %d s", g_timeout);
    if (!strcmp(g_res_gles, "RUNNING")) g_res_gles = "FAIL";
    if (!strcmp(g_res_gralloc, "RUNNING")) g_res_gralloc = "FAIL";
    if (!strcmp(g_res_image, "RUNNING")) g_res_image = "FAIL";
    result_and_exit(4, reason);
}

/* ------------------------------------------------------------------------- */
/* EGL / GLES entry points, resolved with dlsym                              */

#define EGL_FUNCS(X) \
    X(GetDisplay) X(Initialize) X(QueryString) X(ChooseConfig) X(GetConfigAttrib) \
    X(CreatePbufferSurface) X(BindAPI) X(CreateContext) X(MakeCurrent) X(GetError) \
    X(DestroySurface) X(DestroyContext) X(Terminate)
#define EGL_OPT_FUNCS(X) X(CreateImageKHR) X(DestroyImageKHR)

#define GL_FUNCS(X) \
    X(GetString) X(GetError) X(Viewport) X(ClearColor) X(Clear) X(ReadPixels) \
    X(CreateShader) X(ShaderSource) X(CompileShader) X(GetShaderiv) X(GetShaderInfoLog) \
    X(CreateProgram) X(AttachShader) X(BindAttribLocation) X(LinkProgram) X(GetProgramiv) \
    X(GetProgramInfoLog) X(UseProgram) X(GetUniformLocation) X(Uniform4f) X(Uniform1i) \
    X(VertexAttribPointer) X(EnableVertexAttribArray) X(DrawArrays) X(GenTextures) \
    X(BindTexture) X(TexParameteri) X(TexImage2D) X(ActiveTexture) X(GenFramebuffers) \
    X(BindFramebuffer) X(FramebufferTexture2D) X(CheckFramebufferStatus) X(Finish) \
    X(PixelStorei) X(GetIntegerv) X(GetShaderPrecisionFormat) X(Disable)
#define GL_OPT_FUNCS(X) X(EGLImageTargetTexture2DOES)

static struct {
#define X(n) decltype(&::egl##n) n;
    EGL_FUNCS(X) EGL_OPT_FUNCS(X)
#undef X
} E;

static struct {
#define X(n) decltype(&::gl##n) n;
    GL_FUNCS(X) GL_OPT_FUNCS(X)
#undef X
} G;

static bool load_api(const char* eglPath, const char* glPath)
{
    void* he = dlopen(eglPath, RTLD_NOW | RTLD_LOCAL);
    if (!he) return fail("dlopen %s: %s", eglPath, dlerror());
    say("loaded %s", eglPath);
    void* hg = dlopen(glPath, RTLD_NOW | RTLD_LOCAL);
    if (!hg) return fail("dlopen %s: %s", glPath, dlerror());
    say("loaded %s", glPath);

    const char* missing = nullptr;
#define X(n) E.n = (decltype(E.n))dlsym(he, "egl" #n); if (!E.n && !missing) missing = "egl" #n;
    EGL_FUNCS(X)
#undef X
#define X(n) G.n = (decltype(G.n))dlsym(hg, "gl" #n); if (!G.n && !missing) missing = "gl" #n;
    GL_FUNCS(X)
#undef X
#define X(n) E.n = (decltype(E.n))dlsym(he, "egl" #n);
    EGL_OPT_FUNCS(X)
#undef X
#define X(n) G.n = (decltype(G.n))dlsym(hg, "gl" #n);
    GL_OPT_FUNCS(X)
#undef X
    if (missing) return fail("symbol %s not found", missing);
    return true;
}

/* ------------------------------------------------------------------------- */
/* GL helpers                                                                */

static bool gl_ok(const char* what)
{
    GLenum e = G.GetError();
    if (e != GL_NO_ERROR) return fail("%s: glGetError 0x%x", what, e);
    return true;
}

static bool near(int a, int b, int tol) { return a - b <= tol && b - a <= tol; }

static bool check_px(const uint8_t* buf, int stridePx, int x, int y,
                     int r, int g, int b, int tol, const char* what)
{
    const uint8_t* p = buf + (size_t(y) * stridePx + x) * 4;
    if (near(p[0], r, tol) && near(p[1], g, tol) && near(p[2], b, tol)) return true;
    return fail("%s: pixel (%d,%d) is %u,%u,%u,%u, expected %d,%d,%d", what, x, y,
                p[0], p[1], p[2], p[3], r, g, b);
}

static GLuint compile(GLenum type, const char* src, const char* name)
{
    GLuint s = G.CreateShader(type);
    if (!s) { fail("glCreateShader(%s) returned 0, error 0x%x", name, G.GetError()); return 0; }
    G.ShaderSource(s, 1, &src, nullptr);
    G.CompileShader(s);
    GLint ok = 0;
    G.GetShaderiv(s, GL_COMPILE_STATUS, &ok);
    if (!ok) {
        char log[400] = "";
        G.GetShaderInfoLog(s, sizeof(log), nullptr, log);
        fail("shader %s does not compile: %s", name, log);
        return 0;
    }
    return s;
}

static GLuint link_program(GLuint vs, GLuint fs, const char* name)
{
    GLuint p = G.CreateProgram();
    G.AttachShader(p, vs);
    G.AttachShader(p, fs);
    G.BindAttribLocation(p, 0, "aPos");
    G.BindAttribLocation(p, 1, "aTex");
    G.LinkProgram(p);
    GLint ok = 0;
    G.GetProgramiv(p, GL_LINK_STATUS, &ok);
    if (!ok) {
        char log[400] = "";
        G.GetProgramInfoLog(p, sizeof(log), nullptr, log);
        fail("program %s does not link: %s", name, log);
        return 0;
    }
    return p;
}

static const char* kVs =
    "attribute vec4 aPos;\nattribute vec2 aTex;\nvarying vec2 vTex;\n"
    "void main() { gl_Position = aPos; vTex = aTex; }\n";
static const char* kFsColor =
    "precision mediump float;\nuniform vec4 uColor;\n"
    "void main() { gl_FragColor = uColor; }\n";
static const char* kFsTex =
    "precision mediump float;\nuniform sampler2D uTex;\nvarying vec2 vTex;\n"
    "void main() { gl_FragColor = texture2D(uTex, vTex); }\n";
static const char* kFsExt =
    "#extension GL_OES_EGL_image_external : require\n"
    "precision mediump float;\nuniform samplerExternalOES uTex;\nvarying vec2 vTex;\n"
    "void main() { gl_FragColor = texture2D(uTex, vTex); }\n";

static const GLfloat kQuadPos[] = { -1, -1, 1, -1, -1, 1, 1, 1 };
static const GLfloat kQuadTex[] = { 0, 0, 1, 0, 0, 1, 1, 1 };
static const GLfloat kTriPos[] = { -1, -1, 1, -1, -1, 1 };

static void draw_quad()
{
    G.VertexAttribPointer(0, 2, GL_FLOAT, GL_FALSE, 0, kQuadPos);
    G.EnableVertexAttribArray(0);
    G.VertexAttribPointer(1, 2, GL_FLOAT, GL_FALSE, 0, kQuadTex);
    G.EnableVertexAttribArray(1);
    G.DrawArrays(GL_TRIANGLE_STRIP, 0, 4);
}

/* ------------------------------------------------------------------------- */
/* Stage "gralloc"                                                           */

static const hw_module_t* g_gmod = nullptr;
static alloc_device_t* g_galloc = nullptr;
static const int kBufW = 720, kBufH = 720;
static const int kBufUsage = GRALLOC_USAGE_HW_RENDER | GRALLOC_USAGE_HW_TEXTURE |
                             GRALLOC_USAGE_HW_COMPOSER | GRALLOC_USAGE_SW_READ_OFTEN |
                             GRALLOC_USAGE_SW_WRITE_OFTEN;

static void show_node(const char* path)
{
    struct stat st;
    if (stat(path, &st) < 0) {
        say("node %s: %s", path, strerror(errno));
        return;
    }
    say("node %s: mode %o uid %u gid %u dev %u,%u%s%s", path, st.st_mode & 07777,
        st.st_uid, st.st_gid, major(st.st_rdev), minor(st.st_rdev),
        access(path, R_OK) ? " NOT-READABLE" : "", access(path, W_OK) ? " not-writable" : "");
}

static bool stage_gralloc(const char* modulePath)
{
    step("gralloc-load");
    void* h = dlopen(modulePath, RTLD_NOW | RTLD_LOCAL);
    if (!h) return fail("dlopen %s: %s", modulePath, dlerror());
    g_gmod = (const hw_module_t*)dlsym(h, HAL_MODULE_INFO_SYM_AS_STR);
    if (!g_gmod || strcmp(g_gmod->id, GRALLOC_HARDWARE_MODULE_ID))
        return fail("%s has no gralloc HMI", modulePath);
    say("gralloc module: %s", g_gmod->name);
    hw_device_t* dev = nullptr;
    int err = g_gmod->methods->open(g_gmod, GRALLOC_HARDWARE_GPU0, &dev);
    if (err || !dev) return fail("open(%s): %d", GRALLOC_HARDWARE_GPU0, err);
    g_galloc = (alloc_device_t*)dev;

    step("gralloc-alloc");
    buffer_handle_t handle = nullptr;
    int stride = 0;
    err = g_galloc->alloc(g_galloc, kBufW, kBufH, HAL_PIXEL_FORMAT_RGBA_8888, kBufUsage,
                          &handle, &stride);
    if (err || !handle) return fail("alloc %dx%d RGBA_8888: %d (%s)", kBufW, kBufH, err,
                                    strerror(-err));
    const private_handle_t* ph = (const private_handle_t*)handle;
    say("handle: fds %d ints %d fd %d fd_metadata %d magic 0x%x flags 0x%x size %d "
        "type %d base 0x%x format %d aligned %dx%d stride %d",
        handle->numFds, handle->numInts, ph->fd, ph->fd_metadata, ph->magic, ph->flags,
        ph->size, ph->bufferType, ph->base, ph->format, ph->width, ph->height, stride);
    if (stride < kBufW || ph->size < stride * kBufH * 4)
        return fail("stride %d or size %d too small", stride, ph->size);

    step("gralloc-lock");
    const gralloc_module_t* gm = (const gralloc_module_t*)g_gmod;
    void* vaddr = nullptr;
    err = gm->lock(gm, handle, GRALLOC_USAGE_SW_WRITE_OFTEN, 0, 0, kBufW, kBufH, &vaddr);
    if (err || !vaddr) return fail("lock for write: %d", err);
    uint32_t* px = (uint32_t*)vaddr;
    for (int y = 0; y < kBufH; y++)
        for (int x = 0; x < kBufW; x++)
            px[y * stride + x] = 0xff000000u | (uint32_t(y & 0xff) << 8) | uint32_t(x & 0xff);
    err = gm->unlock(gm, handle);
    if (err) return fail("unlock after write: %d", err);
    vaddr = nullptr;
    err = gm->lock(gm, handle, GRALLOC_USAGE_SW_READ_OFTEN, 0, 0, kBufW, kBufH, &vaddr);
    if (err || !vaddr) return fail("lock for read: %d", err);
    px = (uint32_t*)vaddr;
    for (int y = 0; y < kBufH; y += 7)
        for (int x = 0; x < kBufW; x += 5)
            if (px[y * stride + x] !=
                (0xff000000u | (uint32_t(y & 0xff) << 8) | uint32_t(x & 0xff)))
                return fail("read back differs at (%d,%d): 0x%08x", x, y, px[y * stride + x]);
    gm->unlock(gm, handle);
    err = g_galloc->free(g_galloc, handle);
    if (err) return fail("free: %d", err);
    say("gralloc: alloc, write, flush, read back, free ok");
    return true;
}

/* ------------------------------------------------------------------------- */
/* Stage "gles"                                                              */

static EGLDisplay g_dpy = EGL_NO_DISPLAY;
static EGLSurface g_surf = EGL_NO_SURFACE;
static EGLContext g_ctx = EGL_NO_CONTEXT;
static GLuint g_progColor = 0, g_progTex = 0, g_vs = 0;
static const char* g_eglExt = "";
static const char* g_glExt = "";
static const int kPb = 256;

static bool stage_gles(int benchFrames)
{
    step("egl-init");
    g_dpy = E.GetDisplay(EGL_DEFAULT_DISPLAY);
    if (g_dpy == EGL_NO_DISPLAY) return fail("eglGetDisplay: EGL_NO_DISPLAY, error 0x%x", E.GetError());
    EGLint major = 0, minor = 0;
    if (!E.Initialize(g_dpy, &major, &minor)) return fail("eglInitialize: error 0x%x", E.GetError());
    const char* s;
    say("EGL %d.%d", major, minor);
    s = E.QueryString(g_dpy, EGL_VENDOR);      say("EGL_VENDOR: %s", s ? s : "(null)");
    s = E.QueryString(g_dpy, EGL_VERSION);     say("EGL_VERSION: %s", s ? s : "(null)");
    s = E.QueryString(g_dpy, EGL_CLIENT_APIS); say("EGL_CLIENT_APIS: %s", s ? s : "(null)");
    s = E.QueryString(g_dpy, EGL_EXTENSIONS);  say("EGL_EXTENSIONS: %s", s ? s : "(null)");
    if (s) g_eglExt = s;

    step("egl-config");
    EGLConfig cfg = nullptr;
    EGLint n = 0;
    const EGLint want8888[] = { EGL_SURFACE_TYPE, EGL_PBUFFER_BIT,
                                EGL_RENDERABLE_TYPE, EGL_OPENGL_ES2_BIT,
                                EGL_RED_SIZE, 8, EGL_GREEN_SIZE, 8, EGL_BLUE_SIZE, 8,
                                EGL_ALPHA_SIZE, 8, EGL_NONE };
    if (!E.ChooseConfig(g_dpy, want8888, &cfg, 1, &n) || n < 1)
        return fail("eglChooseConfig(pbuffer, ES2, RGBA8888): %d configs, error 0x%x", n, E.GetError());
    EGLint id = 0, r = 0, g = 0, b = 0, a = 0, d = 0;
    E.GetConfigAttrib(g_dpy, cfg, EGL_CONFIG_ID, &id);
    E.GetConfigAttrib(g_dpy, cfg, EGL_RED_SIZE, &r);
    E.GetConfigAttrib(g_dpy, cfg, EGL_GREEN_SIZE, &g);
    E.GetConfigAttrib(g_dpy, cfg, EGL_BLUE_SIZE, &b);
    E.GetConfigAttrib(g_dpy, cfg, EGL_ALPHA_SIZE, &a);
    E.GetConfigAttrib(g_dpy, cfg, EGL_DEPTH_SIZE, &d);
    say("config id %d: R%d G%d B%d A%d depth %d", id, r, g, b, a, d);

    step("egl-surface");
    const EGLint pb[] = { EGL_WIDTH, kPb, EGL_HEIGHT, kPb, EGL_NONE };
    g_surf = E.CreatePbufferSurface(g_dpy, cfg, pb);
    if (g_surf == EGL_NO_SURFACE) return fail("eglCreatePbufferSurface: error 0x%x", E.GetError());

    step("egl-context");
    E.BindAPI(EGL_OPENGL_ES_API);
    const EGLint ca[] = { EGL_CONTEXT_CLIENT_VERSION, 2, EGL_NONE };
    g_ctx = E.CreateContext(g_dpy, cfg, EGL_NO_CONTEXT, ca);
    if (g_ctx == EGL_NO_CONTEXT) return fail("eglCreateContext(ES 2): error 0x%x", E.GetError());
    if (!E.MakeCurrent(g_dpy, g_surf, g_surf, g_ctx))
        return fail("eglMakeCurrent: error 0x%x", E.GetError());

    step("gl-strings");
    const char* ren = (const char*)G.GetString(GL_RENDERER);
    const char* ver = (const char*)G.GetString(GL_VERSION);
    say("GL_VENDOR: %s", (const char*)G.GetString(GL_VENDOR));
    say("GL_RENDERER: %s", ren ? ren : "(null)");
    say("GL_VERSION: %s", ver ? ver : "(null)");
    say("GL_SHADING_LANGUAGE_VERSION: %s", (const char*)G.GetString(GL_SHADING_LANGUAGE_VERSION));
    s = (const char*)G.GetString(GL_EXTENSIONS);
    say("GL_EXTENSIONS: %s", s ? s : "(null)");
    if (s) g_glExt = s;
    if (!ren || !ver) return fail("glGetString returned null");
    GLint maxTex = 0, range[2] = { 0, 0 }, prec = 0;
    G.GetIntegerv(GL_MAX_TEXTURE_SIZE, &maxTex);
    G.GetShaderPrecisionFormat(GL_FRAGMENT_SHADER, GL_HIGH_FLOAT, range, &prec);
    say("GL_MAX_TEXTURE_SIZE %d, fragment highp float range %d..%d precision %d%s", maxTex,
        range[0], range[1], prec, prec == 0 ? " (no highp in fragment shaders)" : "");
    G.GetError();   // the queries above are informational

    static uint8_t buf[kPb * kPb * 4];
    G.PixelStorei(GL_PACK_ALIGNMENT, 1);
    G.PixelStorei(GL_UNPACK_ALIGNMENT, 1);
    G.Disable(GL_DITHER);

    step("gl-clear");
    G.Viewport(0, 0, kPb, kPb);
    G.ClearColor(0.25f, 0.5f, 0.75f, 1.0f);
    G.Clear(GL_COLOR_BUFFER_BIT);
    memset(buf, 0x5a, sizeof(buf));
    G.ReadPixels(0, 0, kPb, kPb, GL_RGBA, GL_UNSIGNED_BYTE, buf);
    if (!gl_ok("clear + glReadPixels")) return false;
    if (!check_px(buf, kPb, kPb / 2, kPb / 2, 64, 128, 191, 3, "clear") ||
        !check_px(buf, kPb, 1, 1, 64, 128, 191, 3, "clear") ||
        !check_px(buf, kPb, kPb - 2, kPb - 2, 64, 128, 191, 3, "clear"))
        return false;

    step("gl-shader");
    g_vs = compile(GL_VERTEX_SHADER, kVs, "vertex");
    GLuint fsColor = compile(GL_FRAGMENT_SHADER, kFsColor, "fragment-color");
    GLuint fsTex = compile(GL_FRAGMENT_SHADER, kFsTex, "fragment-texture");
    if (!g_vs || !fsColor || !fsTex) return false;
    g_progColor = link_program(g_vs, fsColor, "color");
    g_progTex = link_program(g_vs, fsTex, "texture");
    if (!g_progColor || !g_progTex) return false;

    step("gl-triangle");
    G.ClearColor(1, 0, 0, 1);
    G.Clear(GL_COLOR_BUFFER_BIT);
    G.UseProgram(g_progColor);
    G.Uniform4f(G.GetUniformLocation(g_progColor, "uColor"), 0, 1, 0, 1);
    G.VertexAttribPointer(0, 2, GL_FLOAT, GL_FALSE, 0, kTriPos);
    G.EnableVertexAttribArray(0);
    G.DrawArrays(GL_TRIANGLES, 0, 3);
    G.ReadPixels(0, 0, kPb, kPb, GL_RGBA, GL_UNSIGNED_BYTE, buf);
    if (!gl_ok("triangle")) return false;
    if (!check_px(buf, kPb, 16, 16, 0, 255, 0, 3, "inside the triangle") ||
        !check_px(buf, kPb, kPb - 16, kPb - 16, 255, 0, 0, 3, "outside the triangle"))
        return false;

    step("gl-texture");
    static const uint8_t tex2x2[] = { 255, 0, 0, 255,  0, 255, 0, 255,
                                      0, 0, 255, 255,  255, 255, 255, 255 };
    GLuint tex = 0;
    G.GenTextures(1, &tex);
    G.ActiveTexture(GL_TEXTURE0);
    G.BindTexture(GL_TEXTURE_2D, tex);
    G.TexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MIN_FILTER, GL_NEAREST);
    G.TexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MAG_FILTER, GL_NEAREST);
    G.TexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_S, GL_CLAMP_TO_EDGE);
    G.TexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_T, GL_CLAMP_TO_EDGE);
    G.TexImage2D(GL_TEXTURE_2D, 0, GL_RGBA, 2, 2, 0, GL_RGBA, GL_UNSIGNED_BYTE, tex2x2);
    G.UseProgram(g_progTex);
    G.Uniform1i(G.GetUniformLocation(g_progTex, "uTex"), 0);
    draw_quad();
    G.ReadPixels(0, 0, kPb, kPb, GL_RGBA, GL_UNSIGNED_BYTE, buf);
    if (!gl_ok("textured quad")) return false;
    const int q = kPb / 4;
    if (!check_px(buf, kPb, q, q, 255, 0, 0, 3, "texel 0,0") ||
        !check_px(buf, kPb, 3 * q, q, 0, 255, 0, 3, "texel 1,0") ||
        !check_px(buf, kPb, q, 3 * q, 0, 0, 255, 3, "texel 0,1") ||
        !check_px(buf, kPb, 3 * q, 3 * q, 255, 255, 255, 3, "texel 1,1"))
        return false;

    step("gl-fbo");
    GLuint fboTex = 0, fbo = 0;
    G.GenTextures(1, &fboTex);
    G.BindTexture(GL_TEXTURE_2D, fboTex);
    G.TexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MIN_FILTER, GL_NEAREST);
    G.TexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MAG_FILTER, GL_NEAREST);
    G.TexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_S, GL_CLAMP_TO_EDGE);
    G.TexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_T, GL_CLAMP_TO_EDGE);
    G.TexImage2D(GL_TEXTURE_2D, 0, GL_RGBA, 720, 720, 0, GL_RGBA, GL_UNSIGNED_BYTE, nullptr);
    G.GenFramebuffers(1, &fbo);
    G.BindFramebuffer(GL_FRAMEBUFFER, fbo);
    G.FramebufferTexture2D(GL_FRAMEBUFFER, GL_COLOR_ATTACHMENT0, GL_TEXTURE_2D, fboTex, 0);
    GLenum st = G.CheckFramebufferStatus(GL_FRAMEBUFFER);
    if (st != GL_FRAMEBUFFER_COMPLETE) return fail("720x720 RGBA FBO status 0x%x", st);
    G.Viewport(0, 0, 720, 720);
    G.ClearColor(0, 0, 1, 1);
    G.Clear(GL_COLOR_BUFFER_BIT);
    G.ReadPixels(350, 350, 4, 4, GL_RGBA, GL_UNSIGNED_BYTE, buf);
    if (!gl_ok("FBO clear")) return false;
    if (!check_px(buf, 4, 1, 1, 0, 0, 255, 3, "FBO clear")) return false;

    if (benchFrames > 0) {
        step("gl-fill-timing");
        G.BindTexture(GL_TEXTURE_2D, tex);
        G.UseProgram(g_progTex);
        long t0 = ms_now();
        for (int i = 0; i < benchFrames; i++) {
            G.Clear(GL_COLOR_BUFFER_BIT);
            draw_quad();
            G.Finish();
        }
        long dt = ms_now() - t0;
        if (!gl_ok("fill timing")) return false;
        say("fill timing: %d frames of clear + one textured 720x720 quad + glFinish in %ld ms "
            "(%.2f ms a frame)", benchFrames, dt, double(dt) / benchFrames);
    }

    G.BindFramebuffer(GL_FRAMEBUFFER, 0);
    G.Viewport(0, 0, kPb, kPb);
    return gl_ok("end of gles");
}

/* ------------------------------------------------------------------------- */
/* Stage "image"                                                             */

static void anb_ref(struct android_native_base_t*) {}

static bool make_anb(ANativeWindowBuffer* anb, buffer_handle_t* outHandle, int* outStride)
{
    int err = g_galloc->alloc(g_galloc, kBufW, kBufH, HAL_PIXEL_FORMAT_RGBA_8888, kBufUsage,
                              outHandle, outStride);
    if (err || !*outHandle) return fail("alloc: %d", err);
    anb->common.incRef = anb_ref;
    anb->common.decRef = anb_ref;
    anb->width = kBufW;
    anb->height = kBufH;
    anb->stride = *outStride;
    anb->format = HAL_PIXEL_FORMAT_RGBA_8888;
    anb->usage_deprecated = kBufUsage;
    anb->usage = kBufUsage;
    anb->handle = *outHandle;
    return true;
}

static bool stage_image()
{
    step("image-ext");
    const bool eglImg = strstr(g_eglExt, "EGL_KHR_image_base") || strstr(g_eglExt, "EGL_KHR_image");
    const bool eglAnb = strstr(g_eglExt, "EGL_ANDROID_image_native_buffer");
    const bool glImg = strstr(g_glExt, "GL_OES_EGL_image") != nullptr;
    const bool glExt = strstr(g_glExt, "GL_OES_EGL_image_external");
    say("EGL_KHR_image_base %d, EGL_ANDROID_image_native_buffer %d, GL_OES_EGL_image %d, "
        "GL_OES_EGL_image_external %d, eglCreateImageKHR %p, glEGLImageTargetTexture2DOES %p",
        eglImg, eglAnb, glImg, glExt, (void*)E.CreateImageKHR,
        (void*)G.EGLImageTargetTexture2DOES);
    if (!E.CreateImageKHR || !G.EGLImageTargetTexture2DOES)
        return fail("the driver does not export the EGLImage entry points");
    if (!eglAnb) say("warning: EGL_ANDROID_image_native_buffer is not in the driver's own "
                     "extension string (the sub-driver may add it); trying anyway");

    const gralloc_module_t* gm = (const gralloc_module_t*)g_gmod;
    const EGLint ia[] = { EGL_IMAGE_PRESERVED_KHR, EGL_TRUE, EGL_NONE };
    static uint8_t buf[kPb * kPb * 4];

    /* CPU writes, GPU samples: what composing a software-rendered layer needs. */
    step("image-sample");
    static ANativeWindowBuffer anbA;
    buffer_handle_t hA = nullptr;
    int strideA = 0;
    if (!make_anb(&anbA, &hA, &strideA)) return false;
    void* vaddr = nullptr;
    if (gm->lock(gm, hA, GRALLOC_USAGE_SW_WRITE_OFTEN, 0, 0, kBufW, kBufH, &vaddr) || !vaddr)
        return fail("lock for write");
    uint32_t* px = (uint32_t*)vaddr;
    for (int y = 0; y < kBufH; y++)
        for (int x = 0; x < kBufW; x++)   // bytes R,G,B,A: left half red, right half blue
            px[y * strideA + x] = x < kBufW / 2 ? 0xff0000ffu : 0xffff0000u;
    gm->unlock(gm, hA);
    EGLImageKHR imgA = E.CreateImageKHR(g_dpy, EGL_NO_CONTEXT, EGL_NATIVE_BUFFER_ANDROID,
                                        (EGLClientBuffer)&anbA, ia);
    if (imgA == EGL_NO_IMAGE_KHR)
        return fail("eglCreateImageKHR(native buffer): error 0x%x", E.GetError());
    GLuint texA = 0;
    G.GenTextures(1, &texA);
    GLenum target = glExt ? GL_TEXTURE_EXTERNAL_OES : GL_TEXTURE_2D;
    G.BindTexture(target, texA);
    G.TexParameteri(target, GL_TEXTURE_MIN_FILTER, GL_NEAREST);
    G.TexParameteri(target, GL_TEXTURE_MAG_FILTER, GL_NEAREST);
    G.TexParameteri(target, GL_TEXTURE_WRAP_S, GL_CLAMP_TO_EDGE);
    G.TexParameteri(target, GL_TEXTURE_WRAP_T, GL_CLAMP_TO_EDGE);
    G.EGLImageTargetTexture2DOES(target, (GLeglImageOES)imgA);
    if (!gl_ok("glEGLImageTargetTexture2DOES (sample)")) return false;
    GLuint prog = g_progTex;
    if (glExt) {
        GLuint fsExt = compile(GL_FRAGMENT_SHADER, kFsExt, "fragment-external");
        if (!fsExt) return false;
        prog = link_program(g_vs, fsExt, "external");
        if (!prog) return false;
    }
    G.UseProgram(prog);
    G.Uniform1i(G.GetUniformLocation(prog, "uTex"), 0);
    G.Viewport(0, 0, kPb, kPb);
    G.ClearColor(0, 1, 0, 1);
    G.Clear(GL_COLOR_BUFFER_BIT);
    draw_quad();
    G.ReadPixels(0, 0, kPb, kPb, GL_RGBA, GL_UNSIGNED_BYTE, buf);
    if (!gl_ok("draw from a gralloc buffer")) return false;
    if (!check_px(buf, kPb, kPb / 4, kPb / 2, 255, 0, 0, 3, "left half of the gralloc texture") ||
        !check_px(buf, kPb, 3 * kPb / 4, kPb / 2, 0, 0, 255, 3, "right half of the gralloc texture"))
        return false;
    say("image-sample ok (%s)", glExt ? "samplerExternalOES" : "sampler2D");

    /* GPU renders, CPU reads: what the fb0 copy of SurfaceFlinger's target needs. */
    step("image-render");
    static ANativeWindowBuffer anbB;
    buffer_handle_t hB = nullptr;
    int strideB = 0;
    if (!make_anb(&anbB, &hB, &strideB)) return false;
    EGLImageKHR imgB = E.CreateImageKHR(g_dpy, EGL_NO_CONTEXT, EGL_NATIVE_BUFFER_ANDROID,
                                        (EGLClientBuffer)&anbB, ia);
    if (imgB == EGL_NO_IMAGE_KHR)
        return fail("eglCreateImageKHR(render target): error 0x%x", E.GetError());
    GLuint texB = 0, fbo = 0;
    G.GenTextures(1, &texB);
    G.BindTexture(GL_TEXTURE_2D, texB);
    G.EGLImageTargetTexture2DOES(GL_TEXTURE_2D, (GLeglImageOES)imgB);
    if (!gl_ok("glEGLImageTargetTexture2DOES (render)")) return false;
    G.GenFramebuffers(1, &fbo);
    G.BindFramebuffer(GL_FRAMEBUFFER, fbo);
    G.FramebufferTexture2D(GL_FRAMEBUFFER, GL_COLOR_ATTACHMENT0, GL_TEXTURE_2D, texB, 0);
    GLenum st = G.CheckFramebufferStatus(GL_FRAMEBUFFER);
    if (st != GL_FRAMEBUFFER_COMPLETE) return fail("FBO on a gralloc buffer: status 0x%x", st);
    G.Viewport(0, 0, kBufW, kBufH);
    G.ClearColor(0.25f, 0.5f, 0.75f, 1.0f);
    G.Clear(GL_COLOR_BUFFER_BIT);
    G.UseProgram(g_progColor);
    G.Uniform4f(G.GetUniformLocation(g_progColor, "uColor"), 0, 1, 0, 1);
    G.VertexAttribPointer(0, 2, GL_FLOAT, GL_FALSE, 0, kTriPos);
    G.EnableVertexAttribArray(0);
    G.DrawArrays(GL_TRIANGLES, 0, 3);
    G.Finish();
    if (!gl_ok("render into a gralloc buffer")) return false;
    vaddr = nullptr;
    if (gm->lock(gm, hB, GRALLOC_USAGE_SW_READ_OFTEN, 0, 0, kBufW, kBufH, &vaddr) || !vaddr)
        return fail("lock for read");
    const uint8_t* rb = (const uint8_t*)vaddr;
    // The triangle covers GL's lower left (x + y < 720). Two probes that fall on different
    // sides of its edge tell which buffer row GL's row 0 is.
    const uint8_t* lowRow = rb + (size_t(200) * strideB + 400) * 4;    // inside iff GL row 0 is buffer row 0
    const uint8_t* highRow = rb + (size_t(520) * strideB + 400) * 4;   // inside iff GL row 0 is buffer row 719
    say("gralloc buffer after rendering: (400,200) = %u,%u,%u,%u  (400,520) = %u,%u,%u,%u",
        lowRow[0], lowRow[1], lowRow[2], lowRow[3], highRow[0], highRow[1], highRow[2], highRow[3]);
    bool ok = check_px(rb, strideB, kBufW - 20, kBufH / 2, 64, 128, 191, 3,
                       "clear colour in the gralloc buffer");
    const bool greenFirst = near(lowRow[1], 255, 3) && near(lowRow[0], 0, 3);
    const bool greenLast = near(highRow[1], 255, 3) && near(highRow[0], 0, 3);
    if (ok && greenFirst == greenLast)
        ok = fail("the triangle is not where it should be in the gralloc buffer");
    gm->unlock(gm, hB);
    if (!ok) return false;
    say("image-render ok (GL row 0 is buffer row %s)", greenFirst ? "0" : "719");

    G.BindFramebuffer(GL_FRAMEBUFFER, 0);
    if (E.DestroyImageKHR) {
        E.DestroyImageKHR(g_dpy, imgA);
        E.DestroyImageKHR(g_dpy, imgB);
    }
    return true;
}

/* ------------------------------------------------------------------------- */

int main(int argc, char** argv)
{
    clock_gettime(CLOCK_MONOTONIC, &g_t0);

    const char* suffix = "adreno";
    const char* gmodPath = "/vendor/lib/hw/gralloc.q20ion.so";
    bool wrapper = false, kmsg = false, forceImage = false, noGralloc = false;
    int bench = 60;
    int c;
    while ((c = getopt(argc, argv, "n:wg:t:kIGb:")) != -1) {
        switch (c) {
            case 'n': suffix = optarg; break;
            case 'w': wrapper = true; break;
            case 'g': gmodPath = optarg; break;
            case 't': g_timeout = atoi(optarg); break;
            case 'k': kmsg = true; break;
            case 'I': forceImage = true; break;
            case 'G': noGralloc = true; break;
            case 'b': bench = atoi(optarg); break;
            default:
                fprintf(stderr, "usage: q20-gltest [-n adreno|swiftshader] [-w] [-g module.so] "
                                "[-t seconds] [-k] [-I] [-G] [-b frames]\n");
                return 2;
        }
    }
    if (g_timeout < 5) g_timeout = 5;
    if (kmsg) g_kmsg = open("/dev/kmsg", O_WRONLY | O_CLOEXEC);

    struct sigaction sa;
    memset(&sa, 0, sizeof(sa));
    sa.sa_handler = on_signal;
    sa.sa_flags = SA_RESETHAND;
    const int sigs[] = { SIGSEGV, SIGBUS, SIGILL, SIGABRT, SIGFPE, SIGPIPE };
    for (int s : sigs) sigaction(s, &sa, nullptr);
    pthread_t wd;
    pthread_create(&wd, nullptr, watchdog, nullptr);

    char eglPath[128], glPath[128];
    if (wrapper) {
        snprintf(eglPath, sizeof(eglPath), "libEGL.so");
        snprintf(glPath, sizeof(glPath), "libGLESv2.so");
    } else {
        snprintf(eglPath, sizeof(eglPath), "/vendor/lib/egl/libEGL_%s.so", suffix);
        snprintf(glPath, sizeof(glPath), "/vendor/lib/egl/libGLESv2_%s.so", suffix);
    }

    char egl[PROPERTY_VALUE_MAX], gr[PROPERTY_VALUE_MAX], gfx[PROPERTY_VALUE_MAX],
         es[PROPERTY_VALUE_MAX];
    property_get("ro.hardware.egl", egl, "");
    property_get("ro.hardware.gralloc", gr, "");
    property_get("ro.boot.q20.gfx", gfx, "");
    property_get("ro.opengles.version", es, "");
    say("q20-gltest: driver %s%s, gralloc module %s, timeout %d s, uid %d", eglPath,
        wrapper ? " (Android wrapper)" : "", noGralloc ? "(skipped)" : gmodPath, g_timeout,
        getuid());
    say("properties: ro.boot.q20.gfx='%s' ro.hardware.egl='%s' ro.hardware.gralloc='%s' "
        "ro.opengles.version='%s'", gfx, egl, gr, es);

    step("nodes");
    show_node("/dev/kgsl-3d0");
    show_node("/dev/ion");

    bool grallocOk = false;
    if (!noGralloc) {
        g_res_gralloc = "RUNNING";
        grallocOk = stage_gralloc(gmodPath);
        g_res_gralloc = grallocOk ? "PASS" : "FAIL";
    }

    g_res_gles = "RUNNING";
    step("load");
    bool gles = load_api(eglPath, glPath) && stage_gles(bench);
    g_res_gles = gles ? "PASS" : "FAIL";
    say("stage gles: %s", g_res_gles);

    if (gles && grallocOk) {
        // eglsubAndroid.so opens the gralloc module by name (hw_get_module). With another
        // module behind that name the buffers of gralloc.q20ion are foreign to it.
        if (forceImage || !strcmp(gr, "q20ion")) {
            g_res_image = "RUNNING";
            g_res_image = stage_image() ? "PASS" : "FAIL";
        } else {
            g_res_image = "SKIP(ro.hardware.gralloc-is-not-q20ion,-use--I-or-boot-gfx=sw-ion)";
        }
    }

    step("teardown");
    if (g_dpy != EGL_NO_DISPLAY) {
        E.MakeCurrent(g_dpy, EGL_NO_SURFACE, EGL_NO_SURFACE, EGL_NO_CONTEXT);
        if (g_ctx != EGL_NO_CONTEXT) E.DestroyContext(g_dpy, g_ctx);
        if (g_surf != EGL_NO_SURFACE) E.DestroySurface(g_dpy, g_surf);
        E.Terminate(g_dpy);
    }
    result_and_exit(0, nullptr);
}
