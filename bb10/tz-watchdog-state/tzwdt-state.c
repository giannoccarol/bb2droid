/* SPDX-License-Identifier: Apache-2.0 */
/* Copyright The bb2droid Authors */

/*
 * tzwdt-state — reads, and only reads, the state the TrustZone watchdog depends on.
 *
 * On stock BB10 the daemon bide-msm8x60 pets the TrustZone watchdog every 480 s through the
 * resource manager trustzone-msm8x60. Each pet carries a token: SHA-256 of a counter and of a
 * hash H over the daemon's own read-only memory. After the handoff nothing of BB10 runs, so the
 * payload and then Linux must send the same pets or TrustZone resets the phone. This tool works
 * out the counter and H on the running phone, checks them against the token the daemon really
 * sent last, and exports the next tokens for the loader.
 *
 *   tzwdt-state [-l logfile] [--full] <command>
 *     status                     pid, watchdog on/off, counter, timer, H, token cross-checks
 *     maps                       status plus every address range that goes into H
 *     watch <period s> [<duration s>]   poll; report each pet (counter change) with the checks
 *     export <file> [<tokens>]   write counter, H, timer and the next <tokens> tokens (default 16)
 *     selftest                   SHA-256 standard vectors only (touches nothing)
 *
 * What it reads: /proc (directory), /proc/<pid>/as of bide-msm8x60 and trustzone-msm8x60 opened
 * O_RDONLY, and the two executables under /proc/boot. Three devctl commands, all "from device"
 * queries: DCMD_PROC_MAPDEBUG_BASE, DCMD_PROC_PAGEDATA, DCMD_PROC_TIMERS.
 * What it writes: stdout, the -l log file and the export file; both files must be under
 * /var/rootdata/bb2droid/ and be regular files.
 * What it never does: no SCM, no /dev/trustzone, no signal, no write to any process or device,
 * no writable open of /proc/<pid>/as.
 *
 * The offsets it uses belong to one build of each binary (tzwdt-firmware-profile.h of the device profile). The tool hashes
 * the files, compares the mapped text with the file, and refuses to interpret anything on a
 * mismatch.
 *
 * Exit: 0 ok, 1 usage, 2 a call failed, 3 negative result (watchdog off, mismatch, unstable),
 * 6 refused by a guard (other binary, path outside the output folder).
 */
#ifndef _LARGEFILE64_SOURCE
#define _LARGEFILE64_SOURCE 1
#endif
#include <dirent.h>
#include <errno.h>
#include <fcntl.h>
#include <stdarg.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <time.h>
#include <unistd.h>
#ifdef __QNXNTO__
#include <devctl.h>
#include <sys/procfs.h>
#endif

#ifndef HOSTPATH /* the host test maps absolute paths into a fake root */
#define HOSTPATH(path) (path)
#define HOST_NOTE_FD(fd, path) ((void)0)
#endif
#ifndef OUT_PREFIX
#define OUT_PREFIX "/var/rootdata/bb2droid/"
#endif

/* Everything that belongs to one firmware build (file sizes and SHA-256 of the two stock
 * executables, offsets of the watchdog state inside them, the pet period and command id) is in
 * the per-firmware profile. */
#include "tzwdt-firmware-profile.h" /* devices/<device>/bb10, chosen by the build (DEVICE) */

/* ---- QNX procfs wire formats (checked against the SDK types in the BB10 build) ---- */
struct q_mapinfo {
    uint64_t vaddr, size;
    uint32_t flags, dev;
    uint64_t offset, ino, paddr;
};
struct q_timer {
    int32_t id;
    uint32_t spare;
    uint64_t itime_nsec, itime_interval; /* next expiry (clock time) and period */
    uint64_t otime_nsec, otime_interval; /* time left until the next expiry */
    uint32_t flags;
    int32_t tid, notify, clockid;
    uint32_t overruns;
    int32_t ev_notify, ev_coid, ev_value;
    int16_t ev_code, ev_priority;
    uint32_t pad;
};
struct q_debuginfo {
    uint64_t vaddr;
    char path[1024];
};
_Static_assert(sizeof(struct q_mapinfo) == 0x30, "procfs_mapinfo is 0x30 bytes");
_Static_assert(sizeof(struct q_timer) == 80, "debug_timer_t is 80 bytes");

#define Q_DCMD_MAPDEBUG_BASE 0x40100803u /* __DIOF(_DCMD_PROC, 3, procfs_debuginfo), sizeof 16 */
#define Q_DCMD_PAGEDATA 0x40300814u      /* __DIOF(_DCMD_PROC, 20, procfs_mapinfo); the query bide uses */
#define Q_DCMD_TIMERS 0x40500817u        /* __DIOF(_DCMD_PROC, 23, procfs_timer) */
#ifdef __QNXNTO__
_Static_assert(sizeof(procfs_mapinfo) == sizeof(struct q_mapinfo), "mapinfo size");
_Static_assert(offsetof(procfs_mapinfo, flags) == offsetof(struct q_mapinfo, flags), "mapinfo flags");
_Static_assert(sizeof(procfs_timer) == sizeof(struct q_timer), "timer size");
_Static_assert(offsetof(procfs_timer, info.otime) == offsetof(struct q_timer, otime_nsec), "otime");
_Static_assert(offsetof(procfs_timer, info.clockid) == offsetof(struct q_timer, clockid), "clockid");
_Static_assert(offsetof(procfs_timer, info.event) == offsetof(struct q_timer, ev_notify), "event");
_Static_assert(offsetof(struct sigevent, sigev_code) == 12, "sigev_code");
_Static_assert((uint32_t)DCMD_PROC_MAPDEBUG_BASE == Q_DCMD_MAPDEBUG_BASE, "mapdebug devctl");
_Static_assert((uint32_t)DCMD_PROC_PAGEDATA == Q_DCMD_PAGEDATA, "pagedata devctl");
_Static_assert((uint32_t)DCMD_PROC_TIMERS == Q_DCMD_TIMERS, "timers devctl");
#endif

/* Which address ranges bide's memory hash takes, as mapinfo flag bits: MAP_ELF 0x20,
 * PROT_READ 0x100, PROT_WRITE 0x200, PROT_EXEC 0x400, PG_REFERENCED 0x200000. */
#define HASH_REJECT_MASK 0x00200620u /* referenced, writable and executable ELF pages: bide gives up */
#define HASH_TAKE_MASK 0x00200320u
#define HASH_TAKE_VALUE 0x00200120u  /* referenced, readable, not writable ELF pages are hashed */

#define MAPS_MAX 4096
#define TIMERS_MAX 64

enum { RC_OK = 0, RC_USAGE = 1, RC_FAIL = 2, RC_NEGATIVE = 3, RC_REFUSED = 6 };

/* ------------------------------------------------------------------------------------------ */
/* output */

static int g_log = -1;
static int g_full;
static const char *g_vh_path; /* --verified-h: H that an earlier export saw MATCH (fork) */

static void put(const char *text, size_t size)
{
    size_t done = 0;

    while (done < size) {
        ssize_t n = write(STDOUT_FILENO, text + done, size - done);
        if (n <= 0)
            break;
        done += (size_t)n;
    }
    if (g_log >= 0)
        (void)!write(g_log, text, size);
}

static void out(const char *format, ...)
{
    char line[1400];
    va_list args;
    int n = snprintf(line, sizeof line, "TZWDT ");

    va_start(args, format);
    n += vsnprintf(line + n, sizeof line - (size_t)n - 2, format, args);
    va_end(args);
    if (n > (int)sizeof line - 2)
        n = (int)sizeof line - 2;
    line[n++] = '\n';
    put(line, (size_t)n);
}

static const char *hex(const uint8_t *bytes, size_t count, char *text)
{
    static const char digits[] = "0123456789abcdef";
    size_t i;

    for (i = 0; i < count; i++) {
        text[2 * i] = digits[bytes[i] >> 4];
        text[2 * i + 1] = digits[bytes[i] & 15];
    }
    text[2 * count] = 0;
    return text;
}

/* 8 bytes unless --full. Two rotating buffers so one out() call can print two digests. */
static const char *dg(const uint8_t digest[32])
{
    static char text[2][65];
    static int turn;

    turn ^= 1;
    return hex(digest, g_full ? 32 : 8, text[turn]);
}

static uint64_t mono_ns(void)
{
    struct timespec now;

    if (clock_gettime(CLOCK_MONOTONIC, &now) != 0)
        return 0;
    return (uint64_t)now.tv_sec * 1000000000ull + (uint64_t)now.tv_nsec;
}

/* 64-bit divide by shift and subtract: the device libc has no __aeabi_uldivmod. */
static uint64_t udiv64(uint64_t n, uint64_t d)
{
    uint64_t q = 0, r = 0;
    int i;

    if (d == 0)
        return 0;
    for (i = 0; i < 64; i++) {
        r = (r << 1) | (n >> 63);
        n <<= 1, q <<= 1;
        if (r >= d)
            r -= d, q |= 1;
    }
    return q;
}

static int64_t ns_to_ms(uint64_t ns)
{
    return (int64_t)udiv64(ns, 1000000u);
}

/* "12.345" from milliseconds; negative values keep their sign. Four rotating buffers. */
static const char *sec(int64_t ms)
{
    static char text[4][24];
    static int turn;
    uint64_t a = ms < 0 ? (uint64_t)-ms : (uint64_t)ms;
    uint32_t whole = (uint32_t)udiv64(a, 1000u), frac = (uint32_t)(a - (uint64_t)whole * 1000u);

    turn = (turn + 1) & 3;
    snprintf(text[turn], sizeof text[turn], "%s%u.%03u", ms < 0 ? "-" : "", whole, frac);
    return text[turn];
}

static void sleep_ms(unsigned ms)
{
    struct timespec t;

    t.tv_sec = (time_t)(ms / 1000u);
    t.tv_nsec = (long)(ms % 1000u) * 1000000l;
    (void)nanosleep(&t, NULL);
}

/* ------------------------------------------------------------------------------------------ */
/* SHA-256 (FIPS 180-4) */

struct sha256 {
    uint32_t h[8];
    uint64_t bytes;
    uint8_t block[64];
};

static const uint32_t sha_k[64] = {
    0x428a2f98, 0x71374491, 0xb5c0fbcf, 0xe9b5dba5, 0x3956c25b, 0x59f111f1, 0x923f82a4, 0xab1c5ed5,
    0xd807aa98, 0x12835b01, 0x243185be, 0x550c7dc3, 0x72be5d74, 0x80deb1fe, 0x9bdc06a7, 0xc19bf174,
    0xe49b69c1, 0xefbe4786, 0x0fc19dc6, 0x240ca1cc, 0x2de92c6f, 0x4a7484aa, 0x5cb0a9dc, 0x76f988da,
    0x983e5152, 0xa831c66d, 0xb00327c8, 0xbf597fc7, 0xc6e00bf3, 0xd5a79147, 0x06ca6351, 0x14292967,
    0x27b70a85, 0x2e1b2138, 0x4d2c6dfc, 0x53380d13, 0x650a7354, 0x766a0abb, 0x81c2c92e, 0x92722c85,
    0xa2bfe8a1, 0xa81a664b, 0xc24b8b70, 0xc76c51a3, 0xd192e819, 0xd6990624, 0xf40e3585, 0x106aa070,
    0x19a4c116, 0x1e376c08, 0x2748774c, 0x34b0bcb5, 0x391c0cb3, 0x4ed8aa4a, 0x5b9cca4f, 0x682e6ff3,
    0x748f82ee, 0x78a5636f, 0x84c87814, 0x8cc70208, 0x90befffa, 0xa4506ceb, 0xbef9a3f7, 0xc67178f2};

#define ROR(x, n) (((x) >> (n)) | ((x) << (32 - (n))))

static void sha_block(struct sha256 *s, const uint8_t *p)
{
    uint32_t w[64], a, b, c, d, e, f, g, h, t1, t2;
    int i;

    for (i = 0; i < 16; i++)
        w[i] = (uint32_t)p[4 * i] << 24 | (uint32_t)p[4 * i + 1] << 16 | (uint32_t)p[4 * i + 2] << 8 | p[4 * i + 3];
    for (; i < 64; i++) {
        uint32_t s0 = ROR(w[i - 15], 7) ^ ROR(w[i - 15], 18) ^ (w[i - 15] >> 3);
        uint32_t s1 = ROR(w[i - 2], 17) ^ ROR(w[i - 2], 19) ^ (w[i - 2] >> 10);
        w[i] = w[i - 16] + s0 + w[i - 7] + s1;
    }
    a = s->h[0], b = s->h[1], c = s->h[2], d = s->h[3], e = s->h[4], f = s->h[5], g = s->h[6], h = s->h[7];
    for (i = 0; i < 64; i++) {
        t1 = h + (ROR(e, 6) ^ ROR(e, 11) ^ ROR(e, 25)) + ((e & f) ^ (~e & g)) + sha_k[i] + w[i];
        t2 = (ROR(a, 2) ^ ROR(a, 13) ^ ROR(a, 22)) + ((a & b) ^ (a & c) ^ (b & c));
        h = g, g = f, f = e, e = d + t1, d = c, c = b, b = a, a = t1 + t2;
    }
    s->h[0] += a, s->h[1] += b, s->h[2] += c, s->h[3] += d, s->h[4] += e, s->h[5] += f, s->h[6] += g, s->h[7] += h;
}

static void sha_init(struct sha256 *s)
{
    static const uint32_t iv[8] = {0x6a09e667, 0xbb67ae85, 0x3c6ef372, 0xa54ff53a,
                                   0x510e527f, 0x9b05688c, 0x1f83d9ab, 0x5be0cd19};

    memcpy(s->h, iv, sizeof iv);
    s->bytes = 0;
}

static void sha_update(struct sha256 *s, const void *data, size_t size)
{
    const uint8_t *p = data;
    size_t fill = (size_t)(s->bytes & 63);

    s->bytes += size;
    if (fill) {
        size_t take = 64 - fill < size ? 64 - fill : size;

        memcpy(s->block + fill, p, take);
        p += take, size -= take;
        if (fill + take < 64)
            return;
        sha_block(s, s->block);
    }
    for (; size >= 64; p += 64, size -= 64)
        sha_block(s, p);
    memcpy(s->block, p, size);
}

static void sha_final(struct sha256 *s, uint8_t digest[32])
{
    uint64_t bits = s->bytes * 8;
    uint8_t tail[72];
    size_t fill = (size_t)(s->bytes & 63), pad = (fill < 56 ? 56 : 120) - fill;
    int i;

    memset(tail, 0, sizeof tail);
    tail[0] = 0x80;
    for (i = 0; i < 8; i++)
        tail[pad + (size_t)i] = (uint8_t)(bits >> (56 - 8 * i));
    sha_update(s, tail, pad + 8);
    for (i = 0; i < 8; i++) {
        digest[4 * i] = (uint8_t)(s->h[i] >> 24), digest[4 * i + 1] = (uint8_t)(s->h[i] >> 16);
        digest[4 * i + 2] = (uint8_t)(s->h[i] >> 8), digest[4 * i + 3] = (uint8_t)s->h[i];
    }
}

static void sha_once(const void *data, size_t size, uint8_t digest[32])
{
    struct sha256 s;

    sha_init(&s);
    sha_update(&s, data, size);
    sha_final(&s, digest);
}

/* FIPS 180-4 / NIST CAVP example vectors. quick=1 skips the million-'a' vector. */
static int sha_selftest(int quick, int verbose)
{
    static const struct {
        const char *text;
        const char *want;
    } v[] = {
        {"", "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"},
        {"abc", "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"},
        {"abcdbcdecdefdefgefghfghighijhijkijkljklmklmnlmnomnopnopq",
         "248d6a61d20638b8e5c026930c3e6039a33ce45964ff2167f6ecedd419db06c1"},
        {"abcdefghbcdefghicdefghijdefghijkefghijklfghijklmghijklmnhijklmnoijklmnopjklmnopqklmnopqrlmnopqrsmnopqrstnopqrstu",
         "cf5b16a778af8380036ce59e7b0492370b249b11e8f07a51afac45037afee9d1"},
    };
    uint8_t digest[32];
    char text[65];
    unsigned i;
    int bad = 0;

    for (i = 0; i < sizeof v / sizeof v[0]; i++) {
        sha_once(v[i].text, strlen(v[i].text), digest);
        if (strcmp(hex(digest, 32, text), v[i].want) != 0)
            bad++;
        if (verbose)
            out("selftest sha256 len=%u %s %s", (unsigned)strlen(v[i].text), text,
                strcmp(text, v[i].want) == 0 ? "ok" : "BAD");
    }
    if (!quick) {
        struct sha256 s;
        uint8_t chunk[1000];

        memset(chunk, 'a', sizeof chunk);
        sha_init(&s);
        for (i = 0; i < 1000; i++) /* split unevenly to exercise the buffering */
            sha_update(&s, chunk, 7), sha_update(&s, chunk + 7, sizeof chunk - 7);
        sha_final(&s, digest);
        if (strcmp(hex(digest, 32, text), "cdc76e5c9914fb9281a1c7e284d73e67f1809a48a497200e046d39ccc7112cd0") != 0)
            bad++;
        if (verbose)
            out("selftest sha256 len=1000000 %s %s", text, bad ? "BAD" : "ok");
    }
    return bad;
}

/* token = SHA-256( LE32(counter) || H ): what bide sends with a pet (it hashes the 0x24 bytes
 * of its state block that hold the counter followed by H) */
static void make_token(uint32_t counter, const uint8_t h[32], uint8_t token[32])
{
    uint8_t in[36];

    in[0] = (uint8_t)counter, in[1] = (uint8_t)(counter >> 8);
    in[2] = (uint8_t)(counter >> 16), in[3] = (uint8_t)(counter >> 24);
    memcpy(in + 4, h, 32);
    sha_once(in, sizeof in, token);
}

/* ------------------------------------------------------------------------------------------ */
/* the only open, devctl and seek call sites */

static __attribute__((noinline)) int ro_open(const char *path)
{
    int fd = open(HOSTPATH(path), O_RDONLY);

    if (fd >= 0)
        HOST_NOTE_FD(fd, path);
    return fd;
}

/* Output files: under OUT_PREFIX, no "..", regular file. */
static __attribute__((noinline)) int out_open(const char *path, int append)
{
    struct stat st;
    int fd;

    if (strncmp(path, OUT_PREFIX, strlen(OUT_PREFIX)) != 0 || strstr(path, "..") != NULL ||
        path[strlen(path) - 1] == '/') {
        errno = EPERM;
        return -2;
    }
    fd = open(path, O_WRONLY | O_CREAT | (append ? O_APPEND : O_TRUNC), 0600);
    if (fd < 0)
        return -1;
    if (fstat(fd, &st) != 0 || !S_ISREG(st.st_mode)) {
        close(fd);
        errno = EPERM;
        return -2;
    }
    return fd;
}

/* Query-only devctl. Returns 0 or the errno value devctl() reports. */
static __attribute__((noinline)) int proc_query(int fd, uint32_t cmd, void *data, size_t bytes, int *info)
{
    if (cmd != Q_DCMD_MAPDEBUG_BASE && cmd != Q_DCMD_PAGEDATA && cmd != Q_DCMD_TIMERS)
        return EPERM;
    return devctl(fd, (int)cmd, data, bytes, info);
}

/* Read process memory through an O_RDONLY /proc/<pid>/as descriptor. */
static __attribute__((noinline)) int mem_read(int fd, uint32_t vaddr, void *data, size_t bytes)
{
    size_t done = 0;

    if (lseek64(fd, (off64_t)vaddr, SEEK_SET) == (off64_t)-1)
        return -1;
    while (done < bytes) {
        ssize_t n = read(fd, (char *)data + done, bytes - done);
        if (n < 0)
            return -1;
        if (n == 0) {
            errno = ENXIO; /* nothing mapped there */
            return -1;
        }
        done += (size_t)n;
    }
    return 0;
}

/* ------------------------------------------------------------------------------------------ */
/* address-space list */

#define MAP_ELF_FLAG 0x00000020u
#define PROT_EXEC_FLAG 0x00000400u
#define PG_REFERENCED_FLAG 0x00200000u
#define PG_ANY (0x00100000u | 0x00200000u | 0x00400000u) /* modified, referenced, hw-mapped */

static struct q_mapinfo g_maps[MAPS_MAX];
static int g_map_count;

/* DCMD_PROC_PAGEDATA the way bide asks: count first, then fetch with 20 spare
 * entries, again while the list grows. Returns 0, -1 with errno set, or bide's code 6. */
static int maps_load(int fd)
{
    int n = 0, got = 0, tries;

    g_map_count = 0;
    if ((errno = proc_query(fd, Q_DCMD_PAGEDATA, NULL, 0, &n)) != 0)
        return -1;
    for (tries = 20; tries; tries--) {
        n += 20;
        if (n > MAPS_MAX) {
            errno = E2BIG;
            return -1;
        }
        if ((errno = proc_query(fd, Q_DCMD_PAGEDATA, g_maps, (size_t)n * sizeof g_maps[0], &got)) != 0)
            return -1;
        if (got <= n)
            break;
        n = got;
        sleep_ms(100);
    }
    if (!tries)
        return 6;
    g_map_count = got;
    return 0;
}

/* Is every byte of [vaddr, vaddr+bytes) in a listed range that carries one of the mask bits?
 * The tool reads another process's memory only where this holds, so that a read can never be
 * the first touch of a page: bide's own hash covers "referenced" pages only, and a page
 * that became present because of us would change what bide hashes next. */
static int present(uint32_t vaddr, uint32_t bytes, uint32_t mask)
{
    uint64_t at = vaddr, end = (uint64_t)vaddr + bytes;
    int i, moved = 1;

    while (at < end && moved) {
        moved = 0;
        for (i = 0; i < g_map_count; i++) {
            const struct q_mapinfo *m = &g_maps[i];

            if (at >= m->vaddr && at < m->vaddr + m->size && (m->flags & mask)) {
                at = m->vaddr + m->size, moved = 1;
                break;
            }
        }
    }
    return at >= end;
}

/* ------------------------------------------------------------------------------------------ */
/* processes and images */

struct proc {
    const char *name;
    int pid;
    int fd;        /* /proc/<pid>/as, O_RDONLY */
    uint32_t base; /* load address */
    int matches;   /* processes with this name */
    int unopened, unopened_errno;
    uint32_t buf_va, buf_pa; /* trustzone-msm8x60 only: the SCM buffer */
    char path[128];
};

static const char *base_name(const char *path)
{
    const char *slash = strrchr(path, '/');

    return slash ? slash + 1 : path;
}

/* Scans /proc for processes whose executable is called name. Leaves the as descriptor open. */
static int find_proc(struct proc *p)
{
    DIR *dir = opendir(HOSTPATH("/proc"));
    struct dirent *entry;
    static struct q_debuginfo info;

    p->pid = 0, p->fd = -1, p->base = 0, p->matches = 0, p->unopened = 0, p->unopened_errno = 0;
    if (!dir) {
        out("error: opendir /proc: errno=%d (%s)", errno, strerror(errno));
        return RC_FAIL;
    }
    while ((entry = readdir(dir)) != NULL) {
        char path[64];
        char *end;
        long pid = strtol(entry->d_name, &end, 10);
        int fd;

        if (end == entry->d_name || *end || pid <= 0)
            continue;
        snprintf(path, sizeof path, "/proc/%ld/as", pid);
        fd = ro_open(path);
        if (fd < 0) { /* gone, or not ours to read */
            p->unopened++, p->unopened_errno = errno;
            continue;
        }
        memset(&info, 0, sizeof info);
        if (proc_query(fd, Q_DCMD_MAPDEBUG_BASE, &info, sizeof info - 1, NULL) == 0 &&
            strcmp(base_name(info.path), p->name) == 0) {
            if (p->matches++ == 0) {
                p->pid = (int)pid, p->fd = fd, p->base = (uint32_t)info.vaddr;
                snprintf(p->path, sizeof p->path, "%s", info.path);
                continue;
            }
        }
        close(fd);
    }
    closedir(dir);
    if (p->matches == 0) {
        out("%s: no such process (%d /proc entries could not be opened, last errno=%d)", p->name, p->unopened,
            p->unopened_errno);
        return RC_NEGATIVE;
    }
    if (p->matches > 1) {
        out("%s: %d processes with this name, refusing to pick one", p->name, p->matches);
        close(p->fd), p->fd = -1;
        return RC_REFUSED;
    }
    return RC_OK;
}

/* Compares the mapped text at base with the file, page by page, on present pages only.
 * 0 equal, 1 differs (*where = offset), 2 the first page is not present there, -1 read error. */
static int compare_text(const struct proc *p, int file, uint32_t base, uint32_t text_bytes, uint32_t *compared,
                        uint32_t *skipped, uint32_t *where)
{
    static uint8_t a[4096], b[4096];
    uint32_t off;

    *compared = *skipped = 0;
    for (off = 0; off < text_bytes; off += sizeof a) {
        size_t n = text_bytes - off < sizeof a ? text_bytes - off : sizeof a;

        *where = off;
        if (!present(base + off, (uint32_t)n, PG_REFERENCED_FLAG)) {
            if (off == 0)
                return 2;
            *skipped += (uint32_t)n;
            continue;
        }
        if (lseek(file, (off_t)off, SEEK_SET) == (off_t)-1 || read(file, a, n) != (ssize_t)n)
            return -1;
        if (mem_read(p->fd, base + off, b, n) != 0)
            return -1;
        if (memcmp(a, b, n) != 0)
            return 1;
        *compared += (uint32_t)n;
    }
    return 0;
}

/* The file must be the build the firmware profile describes, and the mapped text must equal the file's text. Needs the
 * process's address-space list (maps_load). May correct p->base. */
static int check_image(struct proc *p, const char *file, uint32_t size, const uint8_t want[32], uint32_t text_bytes)
{
    static uint8_t a[4096];
    struct sha256 s;
    uint8_t digest[32], head[64], there[64];
    uint32_t total = 0, compared = 0, skipped = 0, where = 0;
    int fd = ro_open(file), r, i;

    if (fd < 0) {
        out("error: open %s: errno=%d (%s)", file, errno, strerror(errno));
        return RC_FAIL;
    }
    sha_init(&s);
    for (;;) {
        ssize_t n = read(fd, a, sizeof a);
        if (n < 0) {
            out("error: read %s: errno=%d (%s)", file, errno, strerror(errno));
            close(fd);
            return RC_FAIL;
        }
        if (n == 0)
            break;
        if (total < sizeof head)
            memcpy(head, a, sizeof head);
        sha_update(&s, a, (size_t)n), total += (uint32_t)n;
    }
    sha_final(&s, digest);
    if (total != size || memcmp(digest, want, 32) != 0) {
        out("%s file size=%u sha256=%s REFUSED: not the profiled firmware (want size=%u sha256=%s)", p->name, total,
            dg(digest), size, dg(want));
        close(fd);
        return RC_REFUSED;
    }
    out("%s file size=%u sha256=%s known-firmware=yes", p->name, total, dg(digest));
    r = compare_text(p, fd, p->base, text_bytes, &compared, &skipped, &where);
    if (r == 2 || (r == 1 && where == 0)) {
        /* the address MAPDEBUG_BASE gave is not where the image starts: look for the ELF header
         * at the start of each referenced executable ELF range */
        out("%s base=0x%08x from MAPDEBUG_BASE does not hold the image start; searching the list", p->name, p->base);
        for (i = 0; i < g_map_count && r != 0; i++) {
            const struct q_mapinfo *m = &g_maps[i];
            uint32_t need = MAP_ELF_FLAG | PROT_EXEC_FLAG | PG_REFERENCED_FLAG;

            if ((m->flags & need) != need || m->size < sizeof there || (uint32_t)m->vaddr == p->base)
                continue;
            if (mem_read(p->fd, (uint32_t)m->vaddr, there, sizeof there) != 0 || memcmp(there, head, sizeof head) != 0)
                continue;
            r = compare_text(p, fd, (uint32_t)m->vaddr, text_bytes, &compared, &skipped, &where);
            if (r == 0) {
                out("%s base corrected 0x%08x -> 0x%08x", p->name, p->base, (uint32_t)m->vaddr);
                p->base = (uint32_t)m->vaddr;
            }
        }
        if (r != 0)
            r = 2;
    }
    close(fd);
    if (r == -1) {
        out("error: compare %s text at base+0x%x: errno=%d (%s)", p->name, where, errno, strerror(errno));
        return RC_FAIL;
    }
    if (r == 1) {
        out("%s text differs from the file near base+0x%x REFUSED (patched text or another image)", p->name, where);
        return RC_REFUSED;
    }
    if (r == 2) {
        out("%s image start not found among the present ranges REFUSED", p->name);
        return RC_REFUSED;
    }
    out("%s pid=%d base=0x%08x text==file compared=0x%x skipped_not_present=0x%x", p->name, p->pid, p->base, compared,
        skipped);
    return RC_OK;
}

/* ------------------------------------------------------------------------------------------ */
/* H: the value bide's memory hash produces for its own process. The steps below follow bide's
 * own procedure one for one, including its quirks, because TrustZone compares the result. */

struct hstat {
    int entries, hashed, seek_skipped, code;
    uint64_t bytes;
};

static uint8_t g_digests[MAPS_MAX][32];
static uint32_t g_hashed_index[MAPS_MAX];

/* Returns 0 and fills h, or bide's own failure code (2, 4, 6, 8) / -1 for a devctl error. */
static int bide_hash(int fd, uint8_t h[32], struct hstat *st)
{
    static uint8_t page[65536];
    int n, i, j, count = 0;
    long pagesz = sysconf(_SC_PAGESIZE);
    struct sha256 s;

    memset(st, 0, sizeof *st);
    if (pagesz <= 0 || pagesz > (long)sizeof page) {
        st->code = -1;
        errno = EINVAL;
        return -1;
    }
    if ((n = maps_load(fd)) != 0)
        return st->code = n;
    n = g_map_count;
    st->entries = n;
    for (i = 0; i < n; i++) {
        const struct q_mapinfo *m = &g_maps[i];
        uint32_t done = 0;
        uint64_t off = 0;
        int code = 0;

        if ((m->flags & HASH_REJECT_MASK) == HASH_REJECT_MASK) /* writable and executable ELF pages: bide gives up */
            return st->code = 2;
        if ((m->flags & HASH_TAKE_MASK) != HASH_TAKE_VALUE)
            continue;
        /* bide seeks with lseek(fd, (off_t)vaddr, SEEK_SET) and a 32-bit off_t; on failure it logs
         * and skips the range. Same call here so that the same ranges drop out. */
        if (lseek(fd, (off_t)(uint32_t)m->vaddr, SEEK_SET) == (off_t)-1) {
            st->seek_skipped++;
            continue;
        }
        sha_init(&s);
        while (off < m->size) { /* one digest per range, read a page at a time */
            uint64_t left = m->size - off;
            size_t want = (uint64_t)pagesz >= left ? (size_t)((uint32_t)m->size - done) : (size_t)pagesz;
            ssize_t r = read(fd, page, want);

            if (r == -1) {
                code = 4;
                break;
            }
            if (left < (uint64_t)(uint32_t)r) {
                code = 8;
                break;
            }
            sha_update(&s, page, (size_t)r);
            st->bytes += (uint64_t)r;
            done += (uint32_t)pagesz, off = done;
        }
        sha_final(&s, g_digests[count]);
        g_hashed_index[count] = (uint32_t)i;
        count++;
        if (code)
            return st->code = code;
    }
    st->hashed = count;
    if (count == 0)
        return st->code = 2;
    /* bide sorts the digests in ascending memcmp order (a selection sort) */
    for (i = 0; i < count; i++) {
        int low = i;
        uint8_t swap[32];
        uint32_t index;

        for (j = i + 1; j < count; j++)
            if (memcmp(g_digests[low], g_digests[j], 32) > 0)
                low = j;
        if (low != i) {
            memcpy(swap, g_digests[i], 32), memcpy(g_digests[i], g_digests[low], 32), memcpy(g_digests[low], swap, 32);
            index = g_hashed_index[i], g_hashed_index[i] = g_hashed_index[low], g_hashed_index[low] = index;
        }
    }
    sha_init(&s); /* H = SHA-256 of the sorted digests, concatenated */
    for (i = 0; i < count; i++)
        sha_update(&s, g_digests[i], 32);
    sha_final(&s, h);
    return 0;
}

static void print_maps(const struct hstat *st)
{
    int i;

    for (i = 0; i < st->hashed; i++) {
        const struct q_mapinfo *m = &g_maps[g_hashed_index[i]];

        out("map sorted=%d vaddr=0x%08x size=0x%x flags=0x%08x digest=%s", i, (uint32_t)m->vaddr, (uint32_t)m->size,
            m->flags, dg(g_digests[i]));
    }
}

/* ------------------------------------------------------------------------------------------ */
/* state */

struct wdt {
    char path[0x100];
    uint32_t counter;
    uint8_t hash[32];
    int32_t timer_id;
    uint8_t wflag;
    int path_ok, hash_zero;
};

struct tzbuf { /* start of the SCM buffer as trustzone-msm8x60 fills it for a watchdog pet */
    uint32_t w0, w1, w2; /* written as len 0x18, buf_offset 0x10, resp_hdr_offset 0 */
    uint32_t id;
    uint32_t arg1, arg2; /* physical address of status, 0x2c */
    uint32_t status, value;
    uint8_t hash[32];
    uint32_t hlen;
};
_Static_assert(sizeof(struct tzbuf) == 0x44, "SCM pet buffer image is 0x44 bytes");

struct timer_view {
    int found, count;
    struct q_timer t;
    uint64_t mono;
};

struct snapshot {
    struct wdt w;
    struct timer_view tv;
    uint8_t h[32];
    struct hstat hs;
    int h_ok;
    int tz_ok; /* tz buffer image valid */
    uint32_t tz_va, tz_pa;
    struct tzbuf tz;
};

static int read_wdt(const struct proc *bide, struct wdt *w)
{
    uint8_t raw[BIDE_WDT_BYTES];
    char want[32];
    size_t i;

    if (mem_read(bide->fd, bide->base + BIDE_WDT, raw, sizeof raw) != 0 ||
        mem_read(bide->fd, bide->base + BIDE_TIMER, &w->timer_id, 4) != 0 ||
        mem_read(bide->fd, bide->base + BIDE_WFLAG, &w->wflag, 1) != 0) {
        out("error: read bide state: errno=%d (%s)", errno, strerror(errno));
        return RC_FAIL;
    }
    memcpy(w->path, raw, sizeof w->path);
    w->path[sizeof w->path - 1] = 0;
    w->counter = (uint32_t)raw[0x100] | (uint32_t)raw[0x101] << 8 | (uint32_t)raw[0x102] << 16 | (uint32_t)raw[0x103] << 24;
    memcpy(w->hash, raw + BIDE_WDT_HASH, 32);
    snprintf(want, sizeof want, "/proc/%d/as", bide->pid);
    w->path_ok = strcmp(w->path, want) == 0;
    w->hash_zero = 1;
    for (i = 0; i < 32; i++)
        if (w->hash[i])
            w->hash_zero = 0;
    return RC_OK;
}

/* Only the 4-byte counter: the cheap read used while waiting for a pet. */
static int read_counter(const struct proc *bide, uint32_t *counter, uint8_t hash[32])
{
    uint8_t raw[36];

    if (mem_read(bide->fd, bide->base + BIDE_WDT + BIDE_WDT_COUNTER, raw, sizeof raw) != 0)
        return -1;
    *counter = (uint32_t)raw[0] | (uint32_t)raw[1] << 8 | (uint32_t)raw[2] << 16 | (uint32_t)raw[3] << 24;
    memcpy(hash, raw + 4, 32);
    return 0;
}

static int read_timer(const struct proc *bide, int32_t id, struct timer_view *tv)
{
    static struct q_timer timers[TIMERS_MAX];
    int n = 0, i, rc;

    memset(tv, 0, sizeof *tv);
    rc = proc_query(bide->fd, Q_DCMD_TIMERS, timers, sizeof timers, &n);
    tv->mono = mono_ns();
    if (rc != 0) {
        errno = rc;
        return -1;
    }
    tv->count = n;
    for (i = 0; i < n && i < TIMERS_MAX; i++)
        if (timers[i].id == id) {
            tv->t = timers[i], tv->found = 1;
            break;
        }
    return 0;
}

static int read_tzbuf(const struct proc *tz, struct tzbuf *image)
{
    return mem_read(tz->fd, tz->buf_va, image, sizeof *image);
}

/* Which counter value, if any, turns h into this token. Tries counter-3 … counter+3. */
static int match_token(const uint8_t token[32], uint32_t counter, const uint8_t h[32], int *delta)
{
    uint8_t t[32];
    int d;

    for (d = 0; d <= 3; d++) {
        make_token(counter + (uint32_t)d, h, t);
        if (memcmp(t, token, 32) == 0)
            return *delta = d, 1;
        make_token(counter - (uint32_t)d, h, t);
        if (memcmp(t, token, 32) == 0)
            return *delta = -d, 1;
    }
    return 0;
}

static void print_timer(const struct wdt *w, const struct timer_view *tv)
{
    const struct q_timer *t = &tv->t;
    uint64_t period = t->itime_interval ? t->itime_interval : t->otime_interval;

    if (!tv->found) {
        out("timer id=%d found=0 timers=%d", w->timer_id, tv->count);
        return;
    }
    out("timer id=%d found=1 timers=%d period_s=%s left_s=%s (otime) left_by_clock_s=%s (itime-now) "
        "flags=0x%x clockid=%d notify=%d code=%d tid=%d overruns=%u",
        t->id, tv->count, sec(ns_to_ms(period)), sec(ns_to_ms(t->otime_nsec)),
        sec(ns_to_ms(t->itime_nsec) - ns_to_ms(tv->mono)), t->flags, t->clockid, t->notify, t->ev_code, t->tid,
        t->overruns);
    if (period) {
        /* bide starts its watchdog within the first period after boot and the timer is periodic, so the
         * next expiry is init + (k+1) * period: k_est = expiry / period - 1. An estimate. */
        uint32_t k_est = (uint32_t)udiv64(t->itime_nsec, period);

        k_est = k_est ? k_est - 1 : 0;
        out("counter=0x%08x k_est=%u N_est=0x%08x (N+k is one word; the split is an estimate from the timer)",
            w->counter, k_est, w->counter - k_est);
    }
}

/* When bide starts its watchdog it stores the path first and the timer id last, after TrustZone
 * accepted the registration; when it stops the watchdog it leaves the id but clears the counter.
 * The timer query is reported separately and does not decide this. */
static int wdt_active(const struct wdt *w, const struct timer_view *tv)
{
    (void)tv;
    return w->path_ok && w->timer_id != -1;
}

/* Full read of everything. tz may be NULL or closed (tz->fd < 0). */
static int take_snapshot(const struct proc *bide, const struct proc *tz, struct snapshot *sn)
{
    int rc;

    memset(sn, 0, sizeof *sn);
    if ((rc = read_wdt(bide, &sn->w)) != RC_OK)
        return rc;
    /* the SCM buffer right after the counter: other TZ commands reuse it, and H takes a while */
    if (tz && tz->fd >= 0) {
        sn->tz_va = tz->buf_va, sn->tz_pa = tz->buf_pa;
        if (read_tzbuf(tz, &sn->tz) == 0)
            sn->tz_ok = 1;
        else
            out("tzbuf read failed: va=0x%08x errno=%d (%s)", sn->tz_va, errno, strerror(errno));
    }
    if (read_timer(bide, sn->w.timer_id, &sn->tv) != 0)
        out("timer query failed: errno=%d (%s)", errno, strerror(errno));
    sn->h_ok = bide_hash(bide->fd, sn->h, &sn->hs) == 0;
    if (!sn->h_ok && sn->hs.code == -1)
        out("error: H: devctl/setup failed: errno=%d (%s)", errno, strerror(errno));
    return RC_OK;
}

static void print_tzbuf(const struct snapshot *sn)
{
    const struct tzbuf *b = &sn->tz;

    out("tzbuf va=0x%08x pa=0x%08x w0=0x%x w1=0x%x w2=0x%x id=0x%08x arg1=0x%08x arg2=0x%x status=0x%x "
        "value=0x%08x hash=%s hlen=0x%x",
        sn->tz_va, sn->tz_pa, b->w0, b->w1, b->w2, b->id, b->arg1, b->arg2, b->status, b->value, dg(b->hash), b->hlen);
}

/* Returns 1 MATCH, 0 MISMATCH, -1 not available. */
static int check_tzbuf(const struct snapshot *sn, const char *label)
{
    int delta = 0;

    if (!sn->tz_ok) {
        out("%scheck tzbuf: UNAVAILABLE (buffer not read)", label);
        return -1;
    }
    if (sn->tz.id != SCM_ID_PET || sn->tz.hlen != 0x20 || sn->tz.arg2 != 0x2c) {
        out("%scheck tzbuf: UNAVAILABLE (last SCM command in the buffer is id=0x%08x, not the pet)", label, sn->tz.id);
        return -1;
    }
    if (!sn->h_ok) {
        out("%scheck tzbuf: UNAVAILABLE (H not computed)", label);
        return -1;
    }
    if (match_token(sn->tz.hash, sn->w.counter, sn->h, &delta)) {
        out("%scheck tzbuf: MATCH c=counter%+d (0x%08x) status=0x%x value=0x%08x", label, delta,
            sn->w.counter + (uint32_t)delta, sn->tz.status, sn->tz.value);
        return 1;
    }
    if (memcmp(sn->tz.hash, sn->h, 32) == 0) {
        out("%scheck tzbuf: EQUALS-H (the buffer holds H itself: the registration call)", label);
        return 1;
    }
    out("%scheck tzbuf: MISMATCH (tried counter-3..counter+3 with our H)", label);
    return 0;
}

static int check_hashbuf(const struct snapshot *sn, const char *label)
{
    int delta = 0;

    if (sn->w.hash_zero) {
        out("%scheck hashbuf: ZERO (what a successful pet leaves)", label);
        return -1;
    }
    if (!sn->h_ok) {
        out("%scheck hashbuf: NONZERO %s, H not computed", label, dg(sn->w.hash));
        return -1;
    }
    if (memcmp(sn->w.hash, sn->h, 32) == 0) {
        out("%scheck hashbuf: EQUALS-H (caught between hashing and the pet)", label);
        return 1;
    }
    if (match_token(sn->w.hash, sn->w.counter, sn->h, &delta)) {
        out("%scheck hashbuf: MATCH c=counter%+d (a token left in place: pet in flight or failed)", label, delta);
        return 1;
    }
    out("%scheck hashbuf: MISMATCH %s", label, dg(sn->w.hash));
    return 0;
}

static void print_wdt(const struct proc *bide, const struct snapshot *sn)
{
    const struct wdt *w = &sn->w;

    (void)bide;
    out("wdt path=\"%s\" path_ok=%d timer_id=%d wflag=%u counter=0x%08x hashbuf=%s", w->path, w->path_ok, w->timer_id,
        w->wflag, w->counter, w->hash_zero ? "zero" : dg(w->hash));
    print_timer(w, &sn->tv);
    out("wdt active=%d", wdt_active(w, &sn->tv));
    if (sn->h_ok)
        out("H entries=%d hashed=%d seek_skipped=%d bytes=0x%llx H=%s", sn->hs.entries, sn->hs.hashed,
            sn->hs.seek_skipped, (unsigned long long)sn->hs.bytes, dg(sn->h));
    else
        out("H FAILED code=%d entries=%d hashed=%d (2: W+X ELF pages or nothing to hash, 4: read, 6: list kept "
            "growing, 8: long read, -1: devctl)",
            sn->hs.code, sn->hs.entries, sn->hs.hashed);
}

/* ------------------------------------------------------------------------------------------ */
/* commands */

static void drop(struct proc *p, const char *why)
{
    out("%s: not used (%s)", p->name, why);
    if (p->fd >= 0)
        close(p->fd);
    p->fd = -1;
}

static int open_targets(struct proc *bide, struct proc *tz)
{
    uint32_t pair[2];
    int rc;

    bide->name = BIDE_NAME, tz->name = TZ_NAME;
    /* trustzone-msm8x60 first (optional: without it the tzbuf check is unavailable), so that the
     * address-space list left in memory is bide's */
    if (find_proc(tz) != RC_OK) {
        tz->fd = -1;
    } else if (maps_load(tz->fd) != 0) {
        out("error: %s address-space list: errno=%d (%s)", tz->name, errno, strerror(errno));
        drop(tz, "no list");
    } else if (check_image(tz, TZ_FILE, TZ_SIZE, TZ_SHA256, TZ_TEXT) != RC_OK) {
        drop(tz, "image check");
    } else if (!present(tz->base + TZ_BUF, 8, PG_ANY)) {
        drop(tz, "the page with the buffer pointers is not present");
    } else if (mem_read(tz->fd, tz->base + TZ_BUF, pair, sizeof pair) != 0) {
        out("error: read %s buffer pointers: errno=%d (%s)", tz->name, errno, strerror(errno));
        drop(tz, "read");
    } else if (pair[0] == 0 || pair[0] == 0xFFFFFFFFu || !present(pair[0], sizeof(struct tzbuf), ~0u)) {
        out("%s buffer va=0x%08x pa=0x%08x", tz->name, pair[0], pair[1]);
        drop(tz, "the SCM buffer is not in the address-space list");
    } else {
        tz->buf_va = pair[0], tz->buf_pa = pair[1];
    }
    if ((rc = find_proc(bide)) != RC_OK)
        return rc;
    out("%s pid=%d path=%s", bide->name, bide->pid, bide->path);
    if ((rc = maps_load(bide->fd)) != 0) {
        out("error: %s address-space list: code=%d errno=%d (%s)", bide->name, rc, errno, strerror(errno));
        return RC_FAIL;
    }
    if ((rc = check_image(bide, BIDE_FILE, BIDE_SIZE, BIDE_SHA256, BIDE_TEXT)) != RC_OK)
        return rc;
    /* path, counter, token buffer, timer id and the -w flag are all in one page of bide's data */
    if (!present(bide->base + BIDE_TIMER, BIDE_WDT + BIDE_WDT_BYTES - BIDE_TIMER, PG_ANY)) {
        out("%s: the data page that holds the watchdog state is not present: nothing read", bide->name);
        return RC_NEGATIVE;
    }
    return RC_OK;
}

static int cmd_status(int with_maps, const char **verdict)
{
    static struct snapshot sn, again;
    struct proc bide, tz;
    uint8_t token[32];
    int rc, tzc, hbc, stable;

    if ((rc = open_targets(&bide, &tz)) != RC_OK)
        return rc;
    if ((rc = take_snapshot(&bide, &tz, &sn)) != RC_OK)
        return rc;
    print_wdt(&bide, &sn);
    if (with_maps && sn.h_ok)
        print_maps(&sn.hs);
    if (!wdt_active(&sn.w, &sn.tv)) {
        *verdict = "WDT-OFF";
        return RC_NEGATIVE;
    }
    if (!sn.h_ok) {
        *verdict = "H-FAILED";
        return RC_NEGATIVE;
    }
    /* H must not move, and the counter must not move while we look */
    if ((rc = take_snapshot(&bide, &tz, &again)) != RC_OK)
        return rc;
    stable = again.h_ok && memcmp(again.h, sn.h, 32) == 0;
    out("H second=%s stable=%d counter_second=0x%08x counter_moved=%d", again.h_ok ? dg(again.h) : "failed", stable,
        again.w.counter, again.w.counter != sn.w.counter);
    make_token(again.w.counter, again.h, token);
    out("token c=counter   (0x%08x) %s  (the one bide sent last, if H is right)", again.w.counter, dg(token));
    make_token(again.w.counter + 1, again.h, token);
    out("token c=counter+1 (0x%08x) %s  (the one the next pet will send)", again.w.counter + 1, dg(token));
    if (again.tz_ok)
        print_tzbuf(&again);
    tzc = check_tzbuf(&again, "");
    hbc = check_hashbuf(&again, "");
    if (!stable) {
        *verdict = "WDT-ACTIVE H-UNSTABLE";
        return RC_NEGATIVE;
    }
    if (tzc == 0 || hbc == 0) {
        *verdict = "WDT-ACTIVE token=MISMATCH";
        return RC_NEGATIVE;
    }
    *verdict = tzc == 1 || hbc == 1 ? "WDT-ACTIVE token=MATCH" : "WDT-ACTIVE token=UNVERIFIED";
    return RC_OK;
}

/* After the counter moved: follow the SCM buffer for up to 3 s and report what the pet left. */
static int report_pet(const struct proc *bide, const struct proc *tz, uint32_t before, uint32_t after,
                       const uint8_t h_start[32], int saw_h, int saw_token)
{
    static struct snapshot sn;
    uint64_t t0 = mono_ns();
    int result = -1, tries;

    out("watch PET time=%ld mono_s=%s counter=0x%08x->0x%08x delta=%d", (long)time(NULL), sec(ns_to_ms(t0)), before,
        after, (int)(after - before));
    for (tries = 0; tries < 150; tries++) { /* the token reaches the SCM buffer after the counter moves */
        struct tzbuf image;
        uint8_t token[32];

        if (!tz || tz->fd < 0 || read_tzbuf(tz, &image) != 0)
            break;
        make_token(after, h_start, token);
        if (image.id == SCM_ID_PET && memcmp(image.hash, token, 32) == 0)
            break;
        sleep_ms(20);
    }
    if (take_snapshot(bide, tz, &sn) != RC_OK)
        return -1;
    out("watch PET after_ms=%u H=%s same_as_start=%d hashbuf=%s seen_in_hashbuf: H=%d token=%d",
        (unsigned)ns_to_ms(mono_ns() - t0), sn.h_ok ? dg(sn.h) : "failed",
        sn.h_ok && memcmp(sn.h, h_start, 32) == 0, sn.w.hash_zero ? "zero" : dg(sn.w.hash), saw_h, saw_token);
    if (sn.tz_ok)
        print_tzbuf(&sn);
    result = check_tzbuf(&sn, "watch PET ");
    (void)check_hashbuf(&sn, "watch PET ");
    print_timer(&sn.w, &sn.tv);
    return result;
}

static int cmd_watch(unsigned period, unsigned duration, const char **verdict)
{
    static struct snapshot sn;
    struct proc bide, tz;
    uint64_t start = mono_ns(), next_line = 0;
    uint32_t counter, seen;
    uint8_t hash[32], token[32];
    int rc, pets = 0, matched = 0, mismatched = 0, saw_h = 0, saw_token = 0;

    if ((rc = open_targets(&bide, &tz)) != RC_OK)
        return rc;
    if ((rc = take_snapshot(&bide, &tz, &sn)) != RC_OK)
        return rc;
    print_wdt(&bide, &sn);
    if (!wdt_active(&sn.w, &sn.tv) || !sn.h_ok) {
        *verdict = sn.h_ok ? "WDT-OFF" : "H-FAILED";
        return RC_NEGATIVE;
    }
    if (sn.tz_ok)
        print_tzbuf(&sn);
    (void)check_tzbuf(&sn, "");
    counter = sn.w.counter;
    out("watch period_s=%u duration_s=%u (0 = until killed); polls every 20 ms when a pet is within %u s", period,
        duration, period + 3);
    for (;;) {
        uint64_t now = mono_ns();
        struct timer_view tv;
        int64_t left = -1; /* ms */
        unsigned wait_ms = period * 1000u;

        if (duration && now - start >= (uint64_t)duration * 1000000000ull)
            break;
        if (read_counter(&bide, &seen, hash) != 0) {
            out("error: read counter: errno=%d (%s)", errno, strerror(errno));
            *verdict = "READ-FAILED";
            return RC_FAIL;
        }
        if (memcmp(hash, sn.h, 32) == 0)
            saw_h = 1;
        make_token(counter + 1, sn.h, token);
        if (memcmp(hash, token, 32) == 0)
            saw_token = 1;
        if (seen != counter) {
            int r = report_pet(&bide, &tz, counter, seen, sn.h, saw_h, saw_token);

            pets++, matched += r == 1, mismatched += r == 0;
            counter = seen, saw_h = saw_token = 0;
            continue;
        }
        if (read_timer(&bide, sn.w.timer_id, &tv) == 0 && tv.found)
            left = ns_to_ms(tv.t.otime_nsec);
        if (now >= next_line) {
            out("watch time=%ld mono_s=%s counter=0x%08x left_s=%s", (long)time(NULL), sec(ns_to_ms(now)), counter,
                sec(left));
            next_line = now + (uint64_t)period * 1000000000ull;
        }
        /* near the expiry (or when the timer cannot be read, or it is overdue) poll fast */
        if (left < 0 || left <= ((int64_t)period + 3) * 1000 || left > ((int64_t)WDT_PERIOD_S - 1) * 1000)
            wait_ms = 20;
        if (duration) {
            uint64_t end = start + (uint64_t)duration * 1000000000ull;
            if (now + (uint64_t)wait_ms * 1000000ull > end)
                wait_ms = (unsigned)ns_to_ms(end - now) + 1;
        }
        sleep_ms(wait_ms);
    }
    out("watch done pets=%d tzbuf_match=%d tzbuf_mismatch=%d", pets, matched, mismatched);
    if (mismatched) {
        *verdict = "WATCH token=MISMATCH";
        return RC_NEGATIVE;
    }
    *verdict = pets == 0 ? "WATCH no-pet-seen" : matched == pets ? "WATCH token=MATCH" : "WATCH token=UNVERIFIED";
    return RC_OK;
}

static void fput(int fd, const char *format, ...)
{
    char line[256];
    va_list args;
    int n;

    va_start(args, format);
    n = vsnprintf(line, sizeof line, format, args);
    va_end(args);
    if (n > 0)
        (void)!write(fd, line, (size_t)(n < (int)sizeof line ? n : (int)sizeof line - 1));
}

/* Fork: --verified-h <file>. The file holds one line "h=<64 lowercase hex digits>", the H of an earlier
 * export whose token check was MATCH (the chooser keeps it root-only). H is a hash over the daemon's
 * read-only memory: on the Classic with 10.3.3.3216 it was the same in every BB10 boot that was looked
 * at, while the counter starts elsewhere each boot. 1: the file's H equals `h`; 0: it differs; -1: the
 * file is missing or not in that form (reason printed). Only reads the file. */
static int verified_h_matches(const char *path, const uint8_t h[32])
{
    struct stat fs;
    char buf[160], want[65];
    ssize_t got;
    size_t n, k;
    int fd;

    fd = ro_open(path); /* the image's read-only open (build.sh check 3) */
    if (fd < 0) {
        out("export: verified H file %s: missing or not readable errno=%d (%s)", path, errno, strerror(errno));
        return -1;
    }
    if (fstat(fd, &fs) != 0 || !S_ISREG(fs.st_mode) || fs.st_size < 66 || fs.st_size > 67) {
        close(fd);
        out("export: verified H file %s: not a 66-byte regular file", path);
        return -1;
    }
    got = read(fd, buf, sizeof buf - 1);
    close(fd);
    if (got < 0) {
        out("export: verified H file %s: read failed", path);
        return -1;
    }
    n = (size_t)got;
    if (n > 0 && buf[n - 1] == '\n')
        n--;
    for (k = 2; n == 66 && k < 66; k++)
        if (!((buf[k] >= '0' && buf[k] <= '9') || (buf[k] >= 'a' && buf[k] <= 'f')))
            break;
    if (n != 66 || memcmp(buf, "h=", 2) != 0 || k != 66) {
        out("export: verified H file %s: not one line h=<64 lowercase hex digits>", path);
        return -1;
    }
    hex(h, 32, want);
    if (memcmp(buf + 2, want, 64) != 0) {
        out("export: verified H file %s: H differs (file %.16s.., now %.16s..)", path, buf + 2, want);
        return 0;
    }
    out("export: verified H file %s: H equal (%.16s..)", path, want);
    return 1;
}

static int cmd_export(const char *path, unsigned tokens, const char **verdict)
{
    static struct snapshot sn, again;
    struct proc bide, tz;
    char text[65];
    uint8_t token[32];
    time_t now;
    unsigned i;
    int rc, fd, tzc, vh = -1;
    int64_t left; /* ms */

    if (tokens == 0 || tokens > 4096)
        return RC_USAGE;
    if ((rc = open_targets(&bide, &tz)) != RC_OK)
        return rc;
    if ((rc = take_snapshot(&bide, &tz, &sn)) != RC_OK)
        return rc;
    print_wdt(&bide, &sn);
    if (!wdt_active(&sn.w, &sn.tv) || !sn.h_ok) {
        *verdict = sn.h_ok ? "WDT-OFF nothing-exported" : "H-FAILED nothing-exported";
        return RC_NEGATIVE;
    }
    if ((rc = take_snapshot(&bide, &tz, &again)) != RC_OK)
        return rc;
    now = time(NULL);
    if (!again.h_ok || memcmp(again.h, sn.h, 32) != 0 || again.w.counter != sn.w.counter) {
        out("export: state moved between two reads (counter 0x%08x->0x%08x, H %s->%s)", sn.w.counter, again.w.counter,
            dg(sn.h), again.h_ok ? dg(again.h) : "failed");
        *verdict = "UNSTABLE nothing-exported (run again)";
        return RC_NEGATIVE;
    }
    if (again.tz_ok)
        print_tzbuf(&again);
    tzc = check_tzbuf(&again, "");
    /* only an unavailable buffer is completed with the verified H; a MISMATCH stays one */
    if (tzc == -1 && g_vh_path)
        vh = verified_h_matches(g_vh_path, again.h);
    left = again.tv.found ? ns_to_ms(again.tv.t.otime_nsec) : -1;
    fd = out_open(path, 0);
    if (fd < 0) {
        out("export: %s %s: errno=%d (%s)", fd == -2 ? "REFUSED" : "open failed", path, errno, strerror(errno));
        *verdict = fd == -2 ? "REFUSED output path" : "OPEN-FAILED";
        return fd == -2 ? RC_REFUSED : RC_FAIL;
    }
    fput(fd, "tzwdt_export=1\n");
    fput(fd, "time_epoch=%ld\n", (long)now);
    fput(fd, "mono_ns=%llu\n", (unsigned long long)again.tv.mono);
    fput(fd, "bide_pid=%d\nbide_base=0x%08x\n", bide.pid, bide.base);
    fput(fd, "counter=0x%08x\n", again.w.counter);
    /* where the loader reads the counter again right before the handoff (4 bytes, little endian,
     * through /proc/<bide_pid>/as opened read-only) */
    fput(fd, "counter_va=0x%08x\n", bide.base + BIDE_WDT + BIDE_WDT_COUNTER);
    fput(fd, "h=%s\n", hex(again.h, 32, text));
    fput(fd, "h_entries=%d\nh_hashed=%d\nh_seek_skipped=%d\n", again.hs.entries, again.hs.hashed, again.hs.seek_skipped);
    fput(fd, "timer_found=%d\ntimer_period_ns=%llu\ntimer_left_ns=%llu\ntimer_expiry_clock_ns=%llu\n", again.tv.found,
         (unsigned long long)again.tv.t.itime_interval, (unsigned long long)again.tv.t.otime_nsec,
         (unsigned long long)again.tv.t.itime_nsec);
    fput(fd, "next_pet_epoch=%ld\n", again.tv.found ? (long)now + (long)((uint32_t)(left + 999) / 1000u) : 0l);
    fput(fd, "tzbuf_check=%s\n", tzc == 1 ? "MATCH" : tzc == 0 ? "MISMATCH" : vh == 1 ? "VERIFIED-H" : "UNAVAILABLE");
    if (again.tz_ok) {
        fput(fd, "tzbuf_pa=0x%08x\n", again.tz_pa);
        fput(fd, "tzbuf_words=0x%x,0x%x,0x%x,0x%08x,0x%08x,0x%x\n", again.tz.w0, again.tz.w1, again.tz.w2, again.tz.id,
             again.tz.arg1, again.tz.arg2);
        fput(fd, "tzbuf_status=0x%x\ntzbuf_value=0x%08x\n", again.tz.status, again.tz.value);
    }
    fput(fd, "tokens=%u\n", tokens);
    for (i = 1; i <= tokens; i++) { /* token.<counter> = what pet number <counter> must carry */
        make_token(again.w.counter + i, again.h, token);
        fput(fd, "token.0x%08x=%s\n", again.w.counter + i, hex(token, 32, text));
    }
    fput(fd, "end=1\n");
    if (fsync(fd) != 0 || close(fd) != 0) {
        out("export: write %s: errno=%d (%s)", path, errno, strerror(errno));
        *verdict = "WRITE-FAILED";
        return RC_FAIL;
    }
    out("export file=%s counter=0x%08x H=%s tokens=%u first=0x%08x last=0x%08x left_s=%s", path, again.w.counter,
        dg(again.h), tokens, again.w.counter + 1, again.w.counter + tokens, sec(left));
    if (left >= 0 && left < 60000)
        out("export WARNING: the next stock pet is %s s away; a handoff now races it (export again after it)", sec(left));
    if (tzc == 0) {
        *verdict = "EXPORTED token=MISMATCH (do not use)";
        return RC_NEGATIVE;
    }
    *verdict = tzc == 1 ? "EXPORTED token=MATCH" : vh == 1 ? "EXPORTED token=VERIFIED-H" : "EXPORTED token=UNVERIFIED";
    return RC_OK;
}

static int usage(void)
{
    out("usage: tzwdt-state [-l " OUT_PREFIX "<log>] [--full] [--verified-h <file>] status | maps | "
        "watch <period s> [<duration s>] | export " OUT_PREFIX "<file> [<tokens>] | selftest");
    return RC_USAGE;
}

int main(int argc, char **argv)
{
    const char *verdict = "";
    int rc = RC_USAGE, i = 1;
    char cmdline[256] = "";

    while (i < argc && argv[i][0] == '-') {
        if (strcmp(argv[i], "--full") == 0) {
            g_full = 1, i++;
        } else if (strcmp(argv[i], "--verified-h") == 0 && i + 1 < argc && argv[i + 1][0] == '/') {
            g_vh_path = argv[i + 1];
            i += 2;
        } else if (strcmp(argv[i], "-l") == 0 && i + 1 < argc) {
            g_log = out_open(argv[i + 1], 1);
            if (g_log < 0) {
                int saved = errno, refused = g_log == -2;

                g_log = -1;
                out("log file %s %s: errno=%d (%s)", argv[i + 1], refused ? "REFUSED" : "open failed", saved, strerror(saved));
                out("RESULT rc=%d %s", refused ? RC_REFUSED : RC_FAIL, refused ? "REFUSED log path" : "LOG-OPEN-FAILED");
                return refused ? RC_REFUSED : RC_FAIL;
            }
            i += 2;
        } else {
            break;
        }
    }
    {
        int k;
        size_t used = 0;

        for (k = i; k < argc && used < sizeof cmdline - 1; k++)
            used += (size_t)snprintf(cmdline + used, sizeof cmdline - used, "%s%s", k > i ? " " : "", argv[k]);
    }
    out("begin v1 time=%ld mono_s=%s uid=%d cmd=\"%s\"", (long)time(NULL), sec(ns_to_ms(mono_ns())), (int)geteuid(), cmdline);
    if (sha_selftest(1, 0) != 0) {
        out("sha256 selftest FAILED: this build cannot be trusted");
        out("RESULT rc=%d SELFTEST-FAILED", RC_FAIL);
        return RC_FAIL;
    }
    if (i >= argc) {
        rc = usage();
    } else if (strcmp(argv[i], "selftest") == 0 && i + 1 == argc) {
        rc = sha_selftest(0, 1) ? RC_FAIL : RC_OK;
        verdict = rc ? "SELFTEST-FAILED" : "SELFTEST-OK";
    } else if (strcmp(argv[i], "status") == 0 && i + 1 == argc) {
        rc = cmd_status(0, &verdict);
    } else if (strcmp(argv[i], "maps") == 0 && i + 1 == argc) {
        rc = cmd_status(1, &verdict);
    } else if (strcmp(argv[i], "watch") == 0 && (i + 2 == argc || i + 3 == argc)) {
        char *end;
        unsigned long period = strtoul(argv[i + 1], &end, 10), duration = 0;
        int bad = *end || period < 1 || period > 3600;

        if (!bad && i + 3 == argc) {
            duration = strtoul(argv[i + 2], &end, 10);
            bad = *end || duration < 1 || duration > 86400;
        }
        rc = bad ? usage() : cmd_watch((unsigned)period, (unsigned)duration, &verdict);
    } else if (strcmp(argv[i], "export") == 0 && (i + 2 == argc || i + 3 == argc)) {
        char *end = "";
        unsigned long tokens = i + 3 == argc ? strtoul(argv[i + 2], &end, 10) : 16;

        rc = *end ? usage() : cmd_export(argv[i + 1], (unsigned)tokens, &verdict);
        if (rc == RC_USAGE)
            (void)usage();
    } else {
        rc = usage();
    }
    if (rc == RC_USAGE)
        verdict = "USAGE";
    else if (!*verdict)
        verdict = rc == RC_OK ? "OK" : rc == RC_REFUSED ? "REFUSED" : rc == RC_NEGATIVE ? "NEGATIVE" : "FAILED";
    out("RESULT rc=%d %s", rc, verdict);
    if (g_log >= 0)
        close(g_log);
    return rc;
}
