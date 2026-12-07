/* SPDX-License-Identifier: Apache-2.0 */
/* Copyright The bb2droid Authors */
/*
 * Autostart hook: makes the boot chooser start at every BB10 boot without the user opening an app.
 *
 * Installed as
 *   /apps/sys.smartcardnfcdriver.<id>/native/lib/libslog2.so.1
 * BB10 starts the stock headless entry `sc-pluggable-nfc-driver` on bb.action.system.STARTED with
 * LD_LIBRARY_PATH=app/native/lib, so that process loads this file instead of
 * /proc/boot/libslog2.so.1. No stock file is overwritten: the hook is an added file that shadows
 * the system library for that one process. Every slog2 call is forwarded to the real library, so
 * the driver keeps logging as before.
 *
 * Once per boot a detached child invokes the headless target sys.appworld.push. That starts
 * AppWorldService, and with it the boot chain of the root tool the phone was rooted with
 * (/var/rootdata/install.sh), which runs the installed add-on start scripts as root. The boot
 * chooser is one of those add-ons. Without the hook that chain only runs after BlackBerry World
 * has been opened by hand.
 *
 * The hook itself runs unprivileged (as the stock app's user) and decides nothing about Android:
 * whether the phone stays in BB10 or hands off is the boot chooser's decision. What it does decide
 * is whether to start the chain at all (failsafe.c): not after three starts in a row that were not
 * followed by a healthy one, and not while the skip key is held. A boot chain that keeps BB10 from
 * staying up therefore runs at most three times before BB10 comes up without it.
 */
#include <dlfcn.h>
#include <fcntl.h>
#include <stdarg.h>
#include <stdio.h>
#include <string.h>
#include <sys/slog2.h>
#include <time.h>
#include <unistd.h>

#include "failsafe.h"

#define REAL "/proc/boot/libslog2.so.1"
#define LOCK "/tmp/bb2droid-autostart-hook.lock"
#define LOG "/accounts/1000/shared/downloads/bb2droid-autostart-hook.log"

static void *real, *self_base;

static void *sym(const char *name)
{
    if (!real) real = dlopen(REAL, RTLD_NOW | RTLD_LOCAL);
    if (!real) return NULL;
    void *found = dlsym(real, name);
    /* If the loader handed this library back for the same SONAME, forwarding would recurse. */
    Dl_info info;
    if (found && dladdr(found, &info) && info.dli_fbase == self_base) return NULL;
    return found;
}

int vslog2f(slog2_buffer_t b, _Uint16t code, _Uint8t sev, const char *fmt, va_list ap)
{
    int (*f)(slog2_buffer_t, _Uint16t, _Uint8t, const char *, va_list) = sym("vslog2f");
    return f ? f(b, code, sev, fmt, ap) : -1;
}
int slog2f(slog2_buffer_t b, _Uint16t code, _Uint8t sev, const char *fmt, ...)
{
    va_list ap;
    va_start(ap, fmt);
    int r = vslog2f(b, code, sev, fmt, ap);
    va_end(ap);
    return r;
}
int vslog2fa(slog2_buffer_t b, _Uint16t code, _Uint8t sev, const char *fmt, va_list ap)
{
    int (*f)(slog2_buffer_t, _Uint16t, _Uint8t, const char *, va_list) = sym("vslog2fa");
    return f ? f(b, code, sev, fmt, ap) : -1;
}
int slog2fa(slog2_buffer_t b, _Uint16t code, _Uint8t sev, const char *fmt, ...)
{
    va_list ap;
    va_start(ap, fmt);
    int r = vslog2fa(b, code, sev, fmt, ap);
    va_end(ap);
    return r;
}
int slog2c(slog2_buffer_t b, _Uint16t code, _Uint8t sev, const char *data)
{
    int (*f)(slog2_buffer_t, _Uint16t, _Uint8t, const char *) = sym("slog2c");
    return f ? f(b, code, sev, data) : -1;
}
int slog2_set_verbosity(slog2_buffer_t b, _Uint8t v)
{
    int (*f)(slog2_buffer_t, _Uint8t) = sym("slog2_set_verbosity");
    return f ? f(b, v) : -1;
}
_Uint8t slog2_get_verbosity(slog2_buffer_t b)
{
    _Uint8t (*f)(slog2_buffer_t) = sym("slog2_get_verbosity");
    return f ? f(b) : 0;
}
int slog2_register(const slog2_buffer_set_config_t *config, slog2_buffer_t *handles, _Uint32t flags)
{
    int (*f)(const slog2_buffer_set_config_t *, slog2_buffer_t *, _Uint32t) = sym("slog2_register");
    return f ? f(config, handles, flags) : -1;
}
/* Variadic in the header; callers pass at most a few word-sized extras. */
int slog2_dump_logs_to_file(FILE *file, _Uint32t flags, ...)
{
    int (*f)(FILE *, _Uint32t, long, long, long, long) = sym("slog2_dump_logs_to_file");
    va_list ap;
    va_start(ap, flags);
    long a = va_arg(ap, long), b = va_arg(ap, long), c = va_arg(ap, long), d = va_arg(ap, long);
    va_end(ap);
    return f ? f(file, flags, a, b, c, d) : -1;
}
slog2_buffer_t slog2_set_default_buffer(slog2_buffer_t b)
{
    slog2_buffer_t (*f)(slog2_buffer_t) = sym("slog2_set_default_buffer");
    return f ? f(b) : NULL;
}
int slog2_reset(void)
{
    int (*f)(void) = sym("slog2_reset");
    return f ? f() : -1;
}
int slog2_hash(slog2_hash_expiry_t expiry, const char *in, size_t size, char *out)
{
    int (*f)(slog2_hash_expiry_t, const char *, size_t, char *) = sym("slog2_hash");
    return f ? f(expiry, in, size, out) : -1;
}
int slog2_obfuscate(slog2_obf_t type, char c, _Uint32t flags, const char *in, size_t size, char *out)
{
    int (*f)(slog2_obf_t, char, _Uint32t, const char *, size_t, char *) = sym("slog2_obfuscate");
    return f ? f(type, c, flags, in, size, out) : -1;
}
slog2_buffer_t slog2_find_buffer(const char *name, const char *set)
{
    slog2_buffer_t (*f)(const char *, const char *) = sym("slog2_find_buffer");
    return f ? f(name, set) : NULL;
}

static void note(const char *fmt, ...)
{
    FILE *f = fopen(LOG, "a");
    va_list ap;
    if (!f) return;
    fprintf(f, "%ld pid=%d ", (long)time(NULL), (int)getpid());
    va_start(ap, fmt);
    vfprintf(f, fmt, ap);
    va_end(ap);
    fputc('\n', f);
    fclose(f);
}

static void wake_appworld_service(void)
{
    void *bps = dlopen("libbps.so.3", RTLD_NOW);
    if (!bps) { note("dlopen libbps failed: %s", dlerror()); return; }
    int (*init)(void) = dlsym(bps, "bps_initialize");
    int (*create)(void **) = dlsym(bps, "navigator_invoke_invocation_create");
    int (*target)(void *, const char *) = dlsym(bps, "navigator_invoke_invocation_set_target");
    int (*action)(void *, const char *) = dlsym(bps, "navigator_invoke_invocation_set_action");
    int (*type)(void *, const char *) = dlsym(bps, "navigator_invoke_invocation_set_type");
    int (*send)(const void *) = dlsym(bps, "navigator_invoke_invocation_send");
    if (!init || !create || !target || !action || !type || !send) { note("bps symbols missing"); return; }
    void *inv = NULL;
    int r0 = init(), r1 = create(&inv);
    int r2 = target(inv, "sys.appworld.push");
    int r3 = action(inv, "bb.action.PUSH");
    int r4 = type(inv, "application/vnd.push");
    int r5 = send(inv);
    note("invoke sys.appworld.push init=%d create=%d target=%d action=%d type=%d send=%d", r0, r1, r2, r3, r4, r5);
    sleep(5); /* let the navigator take the request before this helper exits */
}

/* The skip key from the stock button object: 1 held, 0 not, -1 the object cannot be read by this user. */
static int skip_key_down(void *ctx)
{
    char object[2048];
    (void)ctx;
    int fd = open(FAILSAFE_KEYS, O_RDONLY);
    if (fd == -1) return -1;
    ssize_t n = read(fd, object, sizeof(object));
    close(fd);
    if (n < 0) return -1;
    return failsafe_key_in(object, (size_t)n, FAILSAFE_KEY);
}

static void wait_1s(void *ctx)
{
    (void)ctx;
    sleep(1);
}

__attribute__((constructor)) static void autostart_hook(void)
{
    Dl_info self;
    if (dladdr((void *)autostart_hook, &self)) self_base = self.dli_fbase;
    char exe[256] = "";
    int fd = open("/proc/self/exefile", O_RDONLY);
    if (fd != -1) {
        ssize_t n = read(fd, exe, sizeof(exe) - 1);
        close(fd);
        if (n > 0) exe[n] = 0;
    }
    size_t len = strlen(exe);
    /* Only the headless driver, not its -ui twin. */
    if (!strstr(exe, "sc-pluggable-nfc-driver") || (len >= 3 && !strcmp(exe + len - 3, "-ui"))) return;
    int lock = open(LOCK, O_WRONLY | O_CREAT | O_EXCL, 0644);
    if (lock == -1) return; /* already ran this boot (/tmp is RAM) */
    close(lock);
    note("hook start exe=%s uid=%d", exe, (int)getuid());
    pid_t child = fork();
    if (child != 0) return;
    if (fork() != 0) _exit(0);
    setsid();
    /* The window lets the navigator and launcher finish their own boot work; the failsafe reads the skip key
     * meanwhile and raises the start count only when it is about to start the chain. */
    struct failsafe guard = {
        .count_path = FAILSAFE_COUNT, .limit = FAILSAFE_LIMIT, .window_s = FAILSAFE_WINDOW_S, .uid = getuid(),
        .key_down = skip_key_down, .wait_1s = wait_1s, .ctx = NULL,
    };
    unsigned count = 0;
    char why[160];
    enum failsafe_verdict verdict = failsafe_start(&guard, &count, why, sizeof(why));
    note("failsafe: %s", why);
    if (verdict == FAILSAFE_START) wake_appworld_service();
    _exit(0);
}
