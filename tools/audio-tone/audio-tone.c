// SPDX-License-Identifier: Apache-2.0
// Copyright The bb2droid Authors
//
// audio-tone: plays a short, quiet sine tone on an ALSA PCM device and lists, reads and sets
// ALSA controls, for shells that have no aplay, tinyplay or tinymix.
//
// The phone build is freestanding 32-bit ARM Linux code: no C library, its own _start, raw
// EABI system calls and the raw ALSA ioctls of the Linux 3.4 user interface
// (include/sound/asound.h: PCM protocol 2.0.10, control protocol 2.0.7). The structures below
// are written out from that header; their 32-bit ARM sizes and ioctl numbers are checked at
// compile time.
//
// With -DAUDIO_TONE_HOST the same file builds for a computer: the same argument parser and tone
// generator, system calls through the C library. hosttest/ uses that build.
//
// Commands (one item per output line, "AUDIOTONE ...", last line "AUDIOTONE RESULT rc=<n> <word>"):
//   play [-c card] [-d device] [-f hz] [-a dbfs] [-t ms] [-r rate] [-n channels]
//   gen  [-f hz] [-a dbfs] [-t ms] [-r rate] [-n channels]   raw S16_LE samples on stdout
//   info [-c card] [-d device]
//   ctl list [-c card] | ctl get [-c card] <name|#numid> | ctl set [-c card] <name|#numid> <v>[,<v>...]
// The program refuses tones louder than -6 dBFS, longer than 3 s, or outside 20..8000 Hz.

#ifdef AUDIO_TONE_HOST
// glibc hides clock_gettime, nanosleep and O_CLOEXEC under -std=c11 unless POSIX is asked for.
#ifndef _POSIX_C_SOURCE
#define _POSIX_C_SOURCE 200809L
#endif
#include <errno.h>
#include <fcntl.h>
#include <poll.h>
#include <sys/ioctl.h>
#include <time.h>
#include <unistd.h>
#endif

typedef __UINT8_TYPE__ u8;
typedef __UINT16_TYPE__ u16;
typedef __UINT32_TYPE__ u32;
typedef __UINT64_TYPE__ u64;
typedef __INT32_TYPE__ i32;
typedef __INT64_TYPE__ i64;
typedef __SIZE_TYPE__ usize;

#define COUNT(a) (sizeof(a) / sizeof((a)[0]))

// ---------------------------------------------------------------------------------------------
// Limits and defaults

#define HZ_MIN 20
#define HZ_MAX 8000
#define DBFS_MIN (-60)
#define DBFS_MAX (-6)
#define MS_MIN 10
#define MS_MAX 3000
#define RATE_MIN 8000
#define RATE_MAX 48000
#define CH_MIN 1
#define CH_MAX 2
#define CARD_MAX 31
#define DEVICE_MAX 63
#define FADE_MS 5
#define SLACK_MS 2000 // added to every wait for the driver

#ifndef AUDIO_TONE_SND_DIR
#define AUDIO_TONE_SND_DIR "/dev/snd"
#endif

// ---------------------------------------------------------------------------------------------
// System interface

#ifdef AUDIO_TONE_HOST
#define OPEN_RO (O_RDONLY | O_CLOEXEC)
#define OPEN_RW (O_RDWR | O_CLOEXEC)
#define OPEN_PCM (O_RDWR | O_NONBLOCK | O_CLOEXEC)
#ifndef EBADFD
#define EBADFD 10077
#endif
#ifndef ESTRPIPE
#define ESTRPIPE 10086
#endif
#else
// Linux ARM EABI values.
#define OPEN_RO 0x80000             // O_RDONLY | O_CLOEXEC
#define OPEN_RW 0x80002             // O_RDWR | O_CLOEXEC
#define OPEN_PCM (0x80002 | 0x800)  // O_RDWR | O_CLOEXEC | O_NONBLOCK
#define EPERM 1
#define ENOENT 2
#define EINTR 4
#define EIO 5
#define ENXIO 6
#define EBADF 9
#define EAGAIN 11
#define ENOMEM 12
#define EACCES 13
#define EFAULT 14
#define EBUSY 16
#define ENODEV 19
#define EINVAL 22
#define ENOTTY 25
#define EPIPE 32
#define ENOSYS 38
#define EBADFD 77
#define ESTRPIPE 86
#define ETIMEDOUT 110
#endif

#ifdef AUDIO_TONE_HOST
#ifdef AUDIO_TONE_FAKE
// hosttest/fake-alsa.c includes this file and provides a simulated sound card.
static long fake_open(const char *path, int flags);
static long fake_close(long fd);
static long fake_ioctl(long fd, u32 request, void *arg);
static long fake_poll(long fd, u32 ms);
#endif

static long sys_open(const char *path, int flags)
{
#ifdef AUDIO_TONE_FAKE
    return fake_open(path, flags);
#else
    int fd = open(path, flags);
    return fd < 0 ? -errno : fd;
#endif
}

static long sys_close(long fd)
{
#ifdef AUDIO_TONE_FAKE
    return fake_close(fd);
#else
    return close((int)fd) < 0 ? -errno : 0;
#endif
}

static long sys_ioctl(long fd, u32 request, void *arg)
{
#ifdef AUDIO_TONE_FAKE
    return fake_ioctl(fd, request, arg);
#else
    return ioctl((int)fd, (unsigned long)request, arg) < 0 ? -errno : 0;
#endif
}

static long sys_write(long fd, const void *buf, u32 n)
{
    long r = (long)write((int)fd, buf, n);
    return r < 0 ? -errno : r;
}

static long sys_poll_out(long fd, u32 ms)
{
#ifdef AUDIO_TONE_FAKE
    return fake_poll(fd, ms);
#else
    struct pollfd p = { (int)fd, POLLOUT, 0 };
    return poll(&p, 1, (int)ms) < 0 ? -errno : 0;
#endif
}

static u32 now_ms(void)
{
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (u32)ts.tv_sec * 1000u + (u32)ts.tv_nsec / 1000000u;
}

static void sleep_ms(u32 ms)
{
    struct timespec ts = { (time_t)(ms / 1000u), (long)(ms % 1000u) * 1000000L };
    nanosleep(&ts, 0);
}

#else // ARM

struct k_timespec_sc {
    long tv_sec;
    long tv_nsec;
};

struct k_pollfd {
    int fd;
    short events;
    short revents;
};

static long sc(long n, long a, long b, long c)
{
    register long r7 __asm__("r7") = n;
    register long r0 __asm__("r0") = a;
    register long r1 __asm__("r1") = b;
    register long r2 __asm__("r2") = c;
    __asm__ volatile("svc #0" : "+r"(r0) : "r"(r7), "r"(r1), "r"(r2) : "memory", "cc");
    return r0;
}

#define NR_WRITE 4
#define NR_OPEN 5
#define NR_CLOSE 6
#define NR_IOCTL 54
#define NR_NANOSLEEP 162
#define NR_POLL 168
#define NR_EXIT_GROUP 248
#define NR_CLOCK_GETTIME 263
#define CLOCK_MONOTONIC 1
#define POLLOUT 4

static long sys_open(const char *path, int flags) { return sc(NR_OPEN, (long)path, flags, 0); }
static long sys_close(long fd) { return sc(NR_CLOSE, fd, 0, 0); }
static long sys_ioctl(long fd, u32 request, void *arg) { return sc(NR_IOCTL, fd, (long)request, (long)arg); }
static long sys_write(long fd, const void *buf, u32 n) { return sc(NR_WRITE, fd, (long)buf, (long)n); }

static long sys_poll_out(long fd, u32 ms)
{
    struct k_pollfd p = { (int)fd, POLLOUT, 0 };
    return sc(NR_POLL, (long)&p, 1, (long)ms);
}

static u32 now_ms(void)
{
    struct k_timespec_sc ts = { 0, 0 };
    sc(NR_CLOCK_GETTIME, CLOCK_MONOTONIC, (long)&ts, 0);
    return (u32)ts.tv_sec * 1000u + (u32)ts.tv_nsec / 1000000u;
}

static void sleep_ms(u32 ms)
{
    struct k_timespec_sc ts = { (long)(ms / 1000u), (long)(ms % 1000u) * 1000000L };
    sc(NR_NANOSLEEP, (long)&ts, 0, 0);
}

__attribute__((noreturn)) static void sys_exit(int code)
{
    for (;;)
        sc(NR_EXIT_GROUP, code, 0, 0);
}

// Run-time helpers the compiler calls: memory copies of structures and 32-bit division
// (ARMv7-A has no divide instruction to rely on). No 64-bit division is used anywhere.
void *memset(void *dst, int c, usize n);
void *memcpy(void *dst, const void *src, usize n);
u32 __aeabi_uidiv(u32 n, u32 d);
u64 __aeabi_uidivmod(u32 n, u32 d);
i32 __aeabi_idiv(i32 n, i32 d);
u64 __aeabi_idivmod(i32 n, i32 d);

__attribute__((used)) void *memset(void *dst, int c, usize n)
{
    volatile u8 *p = dst;
    while (n--)
        *p++ = (u8)c;
    return dst;
}

__attribute__((used)) void *memcpy(void *dst, const void *src, usize n)
{
    volatile u8 *d = dst;
    const u8 *s = src;
    while (n--)
        *d++ = *s++;
    return dst;
}

static u32 udivmod32(u32 n, u32 d, u32 *rem)
{
    u32 q = 0, r = 0;
    if (!d) {
        *rem = 0;
        return 0;
    }
    for (int i = 31; i >= 0; i--) {
        u32 carry = r >> 31;
        r = (r << 1) | ((n >> i) & 1u);
        if (carry || r >= d) {
            r -= d;
            q |= 1u << i;
        }
    }
    *rem = r;
    return q;
}

__attribute__((used)) u32 __aeabi_uidiv(u32 n, u32 d)
{
    u32 r;
    return udivmod32(n, d, &r);
}

__attribute__((used)) u64 __aeabi_uidivmod(u32 n, u32 d)
{
    u32 r, q = udivmod32(n, d, &r);
    return (u64)q | ((u64)r << 32);
}

static i32 sdivmod32(i32 n, i32 d, i32 *rem)
{
    u32 un = n < 0 ? 0u - (u32)n : (u32)n, ud = d < 0 ? 0u - (u32)d : (u32)d, ur;
    u32 uq = udivmod32(un, ud, &ur);
    *rem = n < 0 ? (i32)(0u - ur) : (i32)ur;
    return (n < 0) != (d < 0) ? (i32)(0u - uq) : (i32)uq;
}

__attribute__((used)) i32 __aeabi_idiv(i32 n, i32 d)
{
    i32 r;
    return sdivmod32(n, d, &r);
}

__attribute__((used)) u64 __aeabi_idivmod(i32 n, i32 d)
{
    i32 r, q = sdivmod32(n, d, &r);
    return (u64)(u32)q | ((u64)(u32)r << 32);
}
#endif

// ---------------------------------------------------------------------------------------------
// Linux 3.4 ALSA user interface (include/sound/asound.h), written out field by field.
// "long" and pointers are 32 bits on ARM; long long is 8-byte aligned (AAPCS).

#define IOC(dir, type, nr, size) (((u32)(dir) << 30) | ((u32)(size) << 16) | ((u32)(type) << 8) | (u32)(nr))
#define IO_(type, nr) IOC(0u, type, nr, 0u)
#define IOR_(type, nr, t) IOC(2u, type, nr, sizeof(t))
#define IOW_(type, nr, t) IOC(1u, type, nr, sizeof(t))
#define IOWR_(type, nr, t) IOC(3u, type, nr, sizeof(t))

struct k_timespec {
    long tv_sec;
    long tv_nsec;
};

struct k_pcm_info {
    u32 device;
    u32 subdevice;
    i32 stream;
    i32 card;
    u8 id[64];
    u8 name[80];
    u8 subname[32];
    i32 dev_class;
    i32 dev_subclass;
    u32 subdevices_count;
    u32 subdevices_avail;
    u32 sync[4]; // union snd_pcm_sync_id
    u8 reserved[64];
};

struct k_interval {
    u32 min, max;
    u32 flags; // bit fields openmin:1, openmax:1, integer:1, empty:1 (from bit 0)
};
#define IV_OPENMIN 1u
#define IV_OPENMAX 2u
#define IV_INTEGER 4u
#define IV_EMPTY 8u

struct k_mask {
    u32 bits[8]; // SNDRV_MASK_MAX 256
};

struct k_hw_params {
    u32 flags;
    struct k_mask masks[3];      // ACCESS, FORMAT, SUBFORMAT
    struct k_mask mres[5];
    struct k_interval intervals[12]; // SAMPLE_BITS .. TICK_TIME
    struct k_interval ires[9];
    u32 rmask, cmask, info, msbits, rate_num, rate_den;
    unsigned long fifo_size;
    u8 reserved[64];
};

struct k_sw_params {
    i32 tstamp_mode;
    u32 period_step;
    u32 sleep_min;
    unsigned long avail_min;
    unsigned long xfer_align;
    unsigned long start_threshold;
    unsigned long stop_threshold;
    unsigned long silence_threshold;
    unsigned long silence_size;
    unsigned long boundary;
    u8 reserved[64];
};

struct k_pcm_status {
    i32 state;
    struct k_timespec trigger_tstamp;
    struct k_timespec tstamp;
    unsigned long appl_ptr;
    unsigned long hw_ptr;
    long delay;
    unsigned long avail;
    unsigned long avail_max;
    unsigned long overrange;
    i32 suspended_state;
    u8 reserved[60];
};

struct k_xferi {
    long result;
    void *buf;
    unsigned long frames;
};

struct k_ctl_card_info {
    i32 card;
    i32 pad;
    u8 id[16];
    u8 driver[16];
    u8 name[32];
    u8 longname[80];
    u8 reserved_[16];
    u8 mixername[80];
    u8 components[128];
};

struct k_elem_id {
    u32 numid;
    i32 iface;
    u32 device;
    u32 subdevice;
    u8 name[44];
    u32 index;
};

struct k_elem_list {
    u32 offset;
    u32 space;
    u32 used;
    u32 count;
    struct k_elem_id *pids;
    u8 reserved[50];
};

struct k_elem_info {
    struct k_elem_id id;
    i32 type;
    u32 access;
    u32 count;
    i32 owner;
    union {
        struct {
            long min, max, step;
        } integer;
        struct {
            long long min, max, step;
        } integer64;
        struct {
            u32 items;
            u32 item;
            char name[64];
            u64 names_ptr;
            u32 names_length;
        } enumerated;
        u8 reserved[128];
    } value;
    union {
        u16 d[4];
        u16 *d_ptr;
    } dimen;
    u8 reserved[64 - 4 * sizeof(u16)];
};

struct k_elem_value {
    struct k_elem_id id;
    u32 indirect; // unsigned int indirect:1
    union {
        long integer[128];
        long long integer64[64];
        u32 enumerated[128];
        u8 bytes[512];
    } value;
    struct k_timespec tstamp;
    u8 reserved[128 - sizeof(struct k_timespec)];
};

#define PCM_IOCTL_PVERSION IOR_('A', 0x00, int)
#define PCM_IOCTL_INFO IOR_('A', 0x01, struct k_pcm_info)
#define PCM_IOCTL_HW_REFINE IOWR_('A', 0x10, struct k_hw_params)
#define PCM_IOCTL_HW_PARAMS IOWR_('A', 0x11, struct k_hw_params)
#define PCM_IOCTL_SW_PARAMS IOWR_('A', 0x13, struct k_sw_params)
#define PCM_IOCTL_STATUS IOR_('A', 0x20, struct k_pcm_status)
#define PCM_IOCTL_PREPARE IO_('A', 0x40)
#define PCM_IOCTL_DROP IO_('A', 0x43)
#define PCM_IOCTL_DRAIN IO_('A', 0x44)
#define PCM_IOCTL_WRITEI_FRAMES IOW_('A', 0x50, struct k_xferi)
#define CTL_IOCTL_PVERSION IOR_('U', 0x00, int)
#define CTL_IOCTL_CARD_INFO IOR_('U', 0x01, struct k_ctl_card_info)
#define CTL_IOCTL_ELEM_LIST IOWR_('U', 0x10, struct k_elem_list)
#define CTL_IOCTL_ELEM_INFO IOWR_('U', 0x11, struct k_elem_info)
#define CTL_IOCTL_ELEM_READ IOWR_('U', 0x12, struct k_elem_value)
#define CTL_IOCTL_ELEM_WRITE IOWR_('U', 0x13, struct k_elem_value)
#define CTL_IOCTL_PCM_NEXT_DEVICE IOR_('U', 0x30, int)
#define CTL_IOCTL_PCM_INFO IOWR_('U', 0x31, struct k_pcm_info)

#if defined(__arm__) && !defined(AUDIO_TONE_HOST)
_Static_assert(sizeof(long) == 4 && sizeof(void *) == 4, "32-bit ARM");
_Static_assert(sizeof(struct k_interval) == 12, "snd_interval");
_Static_assert(sizeof(struct k_mask) == 32, "snd_mask");
_Static_assert(sizeof(struct k_pcm_info) == 288, "snd_pcm_info");
_Static_assert(sizeof(struct k_hw_params) == 604, "snd_pcm_hw_params");
_Static_assert(sizeof(struct k_sw_params) == 104, "snd_pcm_sw_params");
_Static_assert(sizeof(struct k_pcm_status) == 108, "snd_pcm_status");
_Static_assert(sizeof(struct k_xferi) == 12, "snd_xferi");
_Static_assert(sizeof(struct k_ctl_card_info) == 376, "snd_ctl_card_info");
_Static_assert(sizeof(struct k_elem_id) == 64, "snd_ctl_elem_id");
_Static_assert(sizeof(struct k_elem_list) == 72, "snd_ctl_elem_list");
_Static_assert(sizeof(struct k_elem_info) == 272, "snd_ctl_elem_info");
_Static_assert(__builtin_offsetof(struct k_elem_info, value) == 80, "snd_ctl_elem_info.value");
_Static_assert(sizeof(struct k_elem_value) == 712, "snd_ctl_elem_value");
_Static_assert(__builtin_offsetof(struct k_elem_value, value) == 72, "snd_ctl_elem_value.value");
_Static_assert(PCM_IOCTL_PVERSION == 0x80044100u, "SNDRV_PCM_IOCTL_PVERSION");
_Static_assert(PCM_IOCTL_INFO == 0x81204101u, "SNDRV_PCM_IOCTL_INFO");
_Static_assert(PCM_IOCTL_HW_REFINE == 0xc25c4110u, "SNDRV_PCM_IOCTL_HW_REFINE");
_Static_assert(PCM_IOCTL_HW_PARAMS == 0xc25c4111u, "SNDRV_PCM_IOCTL_HW_PARAMS");
_Static_assert(PCM_IOCTL_SW_PARAMS == 0xc0684113u, "SNDRV_PCM_IOCTL_SW_PARAMS");
_Static_assert(PCM_IOCTL_STATUS == 0x806c4120u, "SNDRV_PCM_IOCTL_STATUS");
_Static_assert(PCM_IOCTL_PREPARE == 0x4140u, "SNDRV_PCM_IOCTL_PREPARE");
_Static_assert(PCM_IOCTL_DROP == 0x4143u, "SNDRV_PCM_IOCTL_DROP");
_Static_assert(PCM_IOCTL_DRAIN == 0x4144u, "SNDRV_PCM_IOCTL_DRAIN");
_Static_assert(PCM_IOCTL_WRITEI_FRAMES == 0x400c4150u, "SNDRV_PCM_IOCTL_WRITEI_FRAMES");
_Static_assert(CTL_IOCTL_PVERSION == 0x80045500u, "SNDRV_CTL_IOCTL_PVERSION");
_Static_assert(CTL_IOCTL_CARD_INFO == 0x81785501u, "SNDRV_CTL_IOCTL_CARD_INFO");
_Static_assert(CTL_IOCTL_ELEM_LIST == 0xc0485510u, "SNDRV_CTL_IOCTL_ELEM_LIST");
_Static_assert(CTL_IOCTL_ELEM_INFO == 0xc1105511u, "SNDRV_CTL_IOCTL_ELEM_INFO");
_Static_assert(CTL_IOCTL_ELEM_READ == 0xc2c85512u, "SNDRV_CTL_IOCTL_ELEM_READ");
_Static_assert(CTL_IOCTL_ELEM_WRITE == 0xc2c85513u, "SNDRV_CTL_IOCTL_ELEM_WRITE");
_Static_assert(CTL_IOCTL_PCM_NEXT_DEVICE == 0x80045530u, "SNDRV_CTL_IOCTL_PCM_NEXT_DEVICE");
_Static_assert(CTL_IOCTL_PCM_INFO == 0xc1205531u, "SNDRV_CTL_IOCTL_PCM_INFO");
#endif

#define PCM_STREAM_PLAYBACK 0
#define PCM_ACCESS_RW_INTERLEAVED 3
#define PCM_FORMAT_S16_LE 2
#define PCM_SUBFORMAT_STD 0
#define HW_ACCESS 0
#define HW_FORMAT 1
#define HW_SUBFORMAT 2
#define HW_SAMPLE_BITS 8
#define HW_FRAME_BITS 9
#define HW_CHANNELS 10
#define HW_RATE 11
#define HW_PERIOD_SIZE 13
#define HW_PERIODS 15
#define HW_BUFFER_SIZE 17
#define PCM_STATE_SETUP 1
#define PCM_STATE_PREPARED 2
#define PCM_STATE_RUNNING 3
#define PCM_STATE_XRUN 4
#define PCM_STATE_DRAINING 5

#define CTL_TYPE_BOOLEAN 1
#define CTL_TYPE_INTEGER 2
#define CTL_TYPE_ENUMERATED 3
#define CTL_TYPE_BYTES 4
#define CTL_TYPE_IEC958 5
#define CTL_TYPE_INTEGER64 6
#define CTL_ACCESS_READ 0x1u
#define CTL_ACCESS_WRITE 0x2u
#define CTL_ACCESS_VOLATILE 0x4u
#define CTL_ACCESS_TLV_READ 0x10u
#define CTL_ACCESS_INACTIVE 0x100u
#define CTL_ACCESS_LOCK 0x200u
#define CTL_ACCESS_USER 0x20000000u

// ---------------------------------------------------------------------------------------------
// Small helpers (no C library on the phone)

static void mem_zero(void *p, usize n)
{
    volatile u8 *b = p;
    while (n--)
        *b++ = 0;
}

static usize str_len(const char *s)
{
    usize n = 0;
    while (s[n])
        n++;
    return n;
}

static int str_eq(const char *a, const char *b)
{
    while (*a && *a == *b)
        a++, b++;
    return *a == *b;
}

// A fixed-size, NUL-padded kernel name field equal to s?
static int field_eq(const u8 *field, usize cap, const char *s)
{
    usize i = 0;
    for (; i < cap && field[i]; i++)
        if ((u8)s[i] != field[i])
            return 0;
    return s[i] == 0;
}

// a % b for 64-bit values without a division helper.
static u64 u64_mod(u64 a, u64 b)
{
    if (!b)
        return 0;
    u64 d = b;
    int shift = 0;
    while (!(d >> 63) && (d << 1) <= a) {
        d <<= 1;
        shift++;
    }
    for (; shift >= 0; shift--) {
        if (a >= d)
            a -= d;
        d >>= 1;
    }
    return a;
}

// ---------------------------------------------------------------------------------------------
// Output: one line at a time

static long out_fd = 1;
static char line_buf[1024];
static u32 line_len;

static void out_flush(void)
{
    u32 off = 0;
    while (off < line_len) {
        long r = sys_write(out_fd, line_buf + off, line_len - off);
        if (r == -EINTR)
            continue;
        if (r <= 0)
            break;
        off += (u32)r;
    }
    line_len = 0;
}

static void o_c(char c)
{
    if (line_len == sizeof(line_buf))
        out_flush();
    line_buf[line_len++] = c;
    if (c == '\n')
        out_flush();
}

static void o_s(const char *s)
{
    while (*s)
        o_c(*s++);
}

static void o_u(u64 v)
{
    static const u64 p10[20] = {
        10000000000000000000ull, 1000000000000000000ull, 100000000000000000ull,
        10000000000000000ull, 1000000000000000ull, 100000000000000ull, 10000000000000ull,
        1000000000000ull, 100000000000ull, 10000000000ull, 1000000000ull, 100000000ull,
        10000000ull, 1000000ull, 100000ull, 10000ull, 1000ull, 100ull, 10ull, 1ull,
    };
    int started = 0;
    for (u32 i = 0; i < 20; i++) {
        char d = '0';
        while (v >= p10[i]) {
            v -= p10[i];
            d++;
        }
        if (d != '0' || started || i == 19) {
            o_c(d);
            started = 1;
        }
    }
}

static void o_i(i64 v)
{
    if (v < 0) {
        o_c('-');
        o_u(0ull - (u64)v);
    } else {
        o_u((u64)v);
    }
}

static void o_x(u32 v)
{
    o_s("0x");
    for (int i = 28; i >= 0; i -= 4)
        o_c("0123456789abcdef"[(v >> i) & 15u]);
}

static void o_hex_byte(u8 v)
{
    o_c("0123456789abcdef"[v >> 4]);
    o_c("0123456789abcdef"[v & 15u]);
}

// A quoted name: printable ASCII as it is, anything else (and ' and \) as \xNN.
static void o_q(const u8 *s, usize cap)
{
    o_c('\'');
    for (usize i = 0; i < cap && s[i]; i++) {
        u8 c = s[i];
        if (c < 0x20 || c > 0x7e || c == '\'' || c == '\\') {
            o_s("\\x");
            o_hex_byte(c);
        } else {
            o_c((char)c);
        }
    }
    o_c('\'');
}

static void o_qs(const char *s) { o_q((const u8 *)s, str_len(s)); }

static void o_kv(const char *key, i64 v)
{
    o_c(' ');
    o_s(key);
    o_c('=');
    o_i(v);
}

static void o_kx(const char *key, u32 v)
{
    o_c(' ');
    o_s(key);
    o_c('=');
    o_x(v);
}

static void o_ks(const char *key, const char *v)
{
    o_c(' ');
    o_s(key);
    o_c('=');
    o_s(v);
}

static void o_begin(const char *what)
{
    o_s("AUDIOTONE ");
    o_s(what);
}

static void o_end(void) { o_c('\n'); }

static const char *errno_name(long e)
{
    static const struct {
        long n;
        const char *s;
    } names[] = {
        { EPERM, "EPERM" }, { ENOENT, "ENOENT" }, { EINTR, "EINTR" }, { EIO, "EIO" },
        { ENXIO, "ENXIO" }, { EBADF, "EBADF" }, { EAGAIN, "EAGAIN" }, { ENOMEM, "ENOMEM" },
        { EACCES, "EACCES" }, { EFAULT, "EFAULT" }, { EBUSY, "EBUSY" }, { ENODEV, "ENODEV" },
        { EINVAL, "EINVAL" }, { ENOTTY, "ENOTTY" }, { EPIPE, "EPIPE" }, { ENOSYS, "ENOSYS" },
        { EBADFD, "EBADFD" }, { ESTRPIPE, "ESTRPIPE" }, { ETIMEDOUT, "ETIMEDOUT" },
    };
    for (u32 i = 0; i < COUNT(names); i++)
        if (names[i].n == e)
            return names[i].s;
    return "E?";
}

// "AUDIOTONE ERROR <what> errno=<NAME> (<n>)", err is a negative system call result.
static void o_err(const char *what, long err)
{
    o_begin("ERROR ");
    o_s(what);
    o_ks("errno", errno_name(-err));
    o_s(" (");
    o_i(-err);
    o_s(")");
    o_end();
}

static void o_msg(const char *what, const char *text)
{
    o_begin(what);
    o_c(' ');
    o_s(text);
    o_end();
}

static int result(int rc, const char *word)
{
    o_begin("RESULT");
    o_kv("rc", rc);
    o_c(' ');
    o_s(word);
    o_end();
    return rc;
}

#define RC_OK 0
#define RC_USAGE 2
#define RC_OPEN 3
#define RC_IOCTL 4
#define RC_UNDERRUN 5
#define RC_TIMEOUT 6
#define RC_READBACK 7

static void usage(void)
{
    static const char *const lines[] = {
        "audio-tone play [-c card] [-d device] [-f hz] [-a dbfs] [-t ms] [-r rate] [-n channels]",
        "audio-tone gen [-f hz] [-a dbfs] [-t ms] [-r rate] [-n channels]   (raw S16_LE on stdout)",
        "audio-tone info [-c card] [-d device]",
        "audio-tone ctl list [-c card]",
        "audio-tone ctl get [-c card] <name|#numid>",
        "audio-tone ctl set [-c card] <name|#numid> <value>[,<value>...]",
        "limits hz 20..8000 and below rate/2, dbfs -60..-6, ms 10..3000, rate 8000..48000, channels 1..2",
        "defaults card 0, device 0, hz 1000, dbfs -30, ms 200, rate 48000, channels 2",
    };
    for (u32 i = 0; i < COUNT(lines); i++)
        o_msg("usage", lines[i]);
}

// ---------------------------------------------------------------------------------------------
// Arguments

static int parse_i64(const char *s, i64 *out)
{
    int neg = 0, digits = 0;
    i64 v = 0;
    if (*s == '-' || *s == '+')
        neg = *s++ == '-';
    for (; *s; s++) {
        if (*s < '0' || *s > '9' || ++digits > 18)
            return -1;
        v = v * 10 + (*s - '0');
    }
    if (!digits)
        return -1;
    *out = neg ? -v : v;
    return 0;
}

struct opts {
    i64 card, device, hz, dbfs, ms, rate, channels;
    const char *pos[3];
    int npos;
};

#define OPT_C 0x01u
#define OPT_D 0x02u
#define OPT_F 0x04u
#define OPT_A 0x08u
#define OPT_T 0x10u
#define OPT_R 0x20u
#define OPT_N 0x40u

static i64 *opt_slot(struct opts *o, char letter, u32 allowed)
{
    static const char letters[] = "cdfatrn";
    for (u32 i = 0; letters[i]; i++) {
        if (letters[i] != letter || !(allowed & (1u << i)))
            continue;
        i64 *slots[] = { &o->card, &o->device, &o->hz, &o->dbfs, &o->ms, &o->rate, &o->channels };
        return slots[i];
    }
    return 0;
}

// Options as "-x value" or "-xvalue". With max_pos > 0 (the ctl commands) anything that is not
// one of the allowed options is a positional argument, so values such as -5 pass through.
static int parse_args(int argc, char **argv, int first, u32 allowed, int max_pos, struct opts *o)
{
    o->card = 0;
    o->device = 0;
    o->hz = 1000;
    o->dbfs = -30;
    o->ms = 200;
    o->rate = 48000;
    o->channels = 2;
    o->npos = 0;
    int only_pos = 0;
    for (int i = first; i < argc; i++) {
        const char *a = argv[i];
        i64 *slot = 0;
        if (!only_pos && a[0] == '-' && a[1])
            slot = opt_slot(o, a[1], allowed);
        if (!only_pos && max_pos && str_eq(a, "--")) {
            only_pos = 1;
            continue;
        }
        if (!slot) {
            if (max_pos && o->npos < max_pos) {
                o->pos[o->npos++] = a;
                continue;
            }
            o_begin("ERROR usage");
            o_s(a[0] == '-' ? " unknown option " : " unexpected argument ");
            o_qs(a);
            o_end();
            return -1;
        }
        const char *v = a[2] ? a + 2 : (i + 1 < argc ? argv[++i] : 0);
        if (!v || parse_i64(v, slot)) {
            o_begin("ERROR usage option ");
            o_qs(a);
            o_s(v ? " needs a decimal integer, got " : " needs a value");
            if (v)
                o_qs(v);
            o_end();
            return -1;
        }
    }
    return 0;
}

static int check_range(const char *name, i64 v, i64 lo, i64 hi)
{
    if (v >= lo && v <= hi)
        return 0;
    o_begin("ERROR refused");
    o_kv(name, v);
    o_c(' ');
    o_s("limit=");
    o_i(lo);
    o_s("..");
    o_i(hi);
    o_end();
    return -1;
}

static int check_tone_opts(const struct opts *o)
{
    int bad = 0;
    bad |= check_range("hz", o->hz, HZ_MIN, HZ_MAX);
    bad |= check_range("dbfs", o->dbfs, DBFS_MIN, DBFS_MAX);
    bad |= check_range("ms", o->ms, MS_MIN, MS_MAX);
    bad |= check_range("rate", o->rate, RATE_MIN, RATE_MAX);
    bad |= check_range("channels", o->channels, CH_MIN, CH_MAX);
    if (!bad && o->hz * 2 >= o->rate) {
        o_begin("ERROR refused");
        o_kv("hz", o->hz);
        o_kv("rate", o->rate);
        o_s(" hz must be below rate/2");
        o_end();
        bad = -1;
    }
    return bad;
}

static int check_card_opts(const struct opts *o)
{
    return check_range("card", o->card, 0, CARD_MAX) | check_range("device", o->device, 0, DEVICE_MAX);
}

// ---------------------------------------------------------------------------------------------
// Tone generator: integer only, the same result on every machine.
//
// sample(i) = round(A * env(i) * sin(2 pi i hz / rate)), A = 32767 * 10^(dbfs/20) (0 dBFS is a
// peak of 32767), env a raised-cosine (sin^2) fade over the first and the last 5 ms, 1 between.
// sin comes from a quarter-wave table of 257 points (round(65536 sin(k pi / 512))) with linear
// interpolation, the phase from a 32-bit accumulator: phase(i) = i * round(hz * 2^32 / rate).
// Sine and gain are Q16, the level Q8; the product (at most 57 bits) is rounded once.

static const u32 quarter_sine[257] = {
    0, 402, 804, 1206, 1608, 2010, 2412, 2814, 3216, 3617, 4019,
    4420, 4821, 5222, 5623, 6023, 6424, 6824, 7224, 7623, 8022, 8421,
    8820, 9218, 9616, 10014, 10411, 10808, 11204, 11600, 11996, 12391, 12785,
    13180, 13573, 13966, 14359, 14751, 15143, 15534, 15924, 16314, 16703, 17091,
    17479, 17867, 18253, 18639, 19024, 19409, 19792, 20175, 20557, 20939, 21320,
    21699, 22078, 22457, 22834, 23210, 23586, 23961, 24335, 24708, 25080, 25451,
    25821, 26190, 26558, 26925, 27291, 27656, 28020, 28383, 28745, 29106, 29466,
    29824, 30182, 30538, 30893, 31248, 31600, 31952, 32303, 32652, 33000, 33347,
    33692, 34037, 34380, 34721, 35062, 35401, 35738, 36075, 36410, 36744, 37076,
    37407, 37736, 38064, 38391, 38716, 39040, 39362, 39683, 40002, 40320, 40636,
    40951, 41264, 41576, 41886, 42194, 42501, 42806, 43110, 43412, 43713, 44011,
    44308, 44604, 44898, 45190, 45480, 45769, 46056, 46341, 46624, 46906, 47186,
    47464, 47741, 48015, 48288, 48559, 48828, 49095, 49361, 49624, 49886, 50146,
    50404, 50660, 50914, 51166, 51417, 51665, 51911, 52156, 52398, 52639, 52878,
    53114, 53349, 53581, 53812, 54040, 54267, 54491, 54714, 54934, 55152, 55368,
    55582, 55794, 56004, 56212, 56418, 56621, 56823, 57022, 57219, 57414, 57607,
    57798, 57986, 58172, 58356, 58538, 58718, 58896, 59071, 59244, 59415, 59583,
    59750, 59914, 60075, 60235, 60392, 60547, 60700, 60851, 60999, 61145, 61288,
    61429, 61568, 61705, 61839, 61971, 62101, 62228, 62353, 62476, 62596, 62714,
    62830, 62943, 63054, 63162, 63268, 63372, 63473, 63572, 63668, 63763, 63854,
    63944, 64031, 64115, 64197, 64277, 64354, 64429, 64501, 64571, 64639, 64704,
    64766, 64827, 64884, 64940, 64993, 65043, 65091, 65137, 65180, 65220, 65259,
    65294, 65328, 65358, 65387, 65413, 65436, 65457, 65476, 65492, 65505, 65516,
    65525, 65531, 65535, 65536,
};

// round(32767 * 10^(dbfs/20) * 256) for dbfs = -60 .. -6: the peak in 1/256 LSB.
static const u32 level_q8[55] = {
    8388, 9412, 10560, 11849, 13295, 14917, 16737, 18779,
    21071, 23642, 26526, 29763, 33395, 37469, 42041, 47171,
    52927, 59385, 66631, 74761, 83884, 94119, 105603, 118489,
    132946, 149168, 167370, 187792, 210706, 236416, 265263, 297630,
    333946, 374694, 420413, 471712, 529269, 593850, 666310, 747613,
    838835, 941189, 1056031, 1184886, 1329464, 1491683, 1673696, 1877918,
    2107059, 2364159, 2652630, 2976300, 3339463, 3746939, 4204135,
};
_Static_assert(COUNT(level_q8) == DBFS_MAX - DBFS_MIN + 1, "one level per dB");

struct tone {
    u32 hz, ms, rate, channels;
    i32 dbfs;
    u32 frames; // rate * ms / 1000
    u32 fade;   // rate * 5 / 1000
    u32 inc;    // phase step per frame
    u32 amp_q8; // peak, 1/256 LSB
};

// sin over a quarter wave: pos 0 .. 2^30 maps to 0 .. pi/2, result 0 .. 65536.
static i32 quarter(u32 pos)
{
    u32 idx = pos >> 22, frac = (pos >> 6) & 0xffffu;
    if (idx >= 256)
        return quarter_sine[256];
    u32 a = quarter_sine[idx], b = quarter_sine[idx + 1];
    return (i32)(a + (((b - a) * frac + 0x8000u) >> 16));
}

static i32 sine_q16(u32 phase)
{
    u32 quadrant = phase >> 30, pos = phase & 0x3fffffffu;
    i32 v = quarter((quadrant & 1u) ? 0x40000000u - pos : pos);
    return (quadrant & 2u) ? -v : v;
}

// Fade gain j frames from the start or the end, j < fade: (1 - cos(pi * j / fade)) / 2, which
// is sin^2(pi/2 * j / fade), Q16. The phase of the cosine is 2^30 + j * 2^31 / fade
// (j < fade <= 240, so j << 22 < 2^30).
static u32 fade_gain(const struct tone *t, u32 j)
{
    u32 phase = 0x40000000u + (((j << 22) / t->fade) << 9);
    return (u32)((65536 - sine_q16(phase) + 1) >> 1);
}

static u32 envelope(const struct tone *t, u32 i)
{
    u32 g = 65536u, back = t->frames - 1u - i;
    if (i < t->fade)
        g = fade_gain(t, i);
    if (back < t->fade) {
        u32 h = fade_gain(t, back);
        if (h < g)
            g = h;
    }
    return g;
}

static i32 tone_sample(const struct tone *t, u32 i)
{
    u64 level = (u64)t->amp_q8 * envelope(t, i); // Q8 + Q16, below 2^40
    i64 x = (i64)level * sine_q16(i * t->inc);   // Q8 + Q16 + Q16, below 2^57
    return (i32)((x + ((i64)1 << 39)) >> 40);
}

static void tone_setup(struct tone *t, const struct opts *o)
{
    t->hz = (u32)o->hz;
    t->ms = (u32)o->ms;
    t->rate = (u32)o->rate;
    t->channels = (u32)o->channels;
    t->dbfs = (i32)o->dbfs;
    t->frames = t->rate * t->ms / 1000u;
    t->fade = t->rate * FADE_MS / 1000u;
    t->amp_q8 = level_q8[t->dbfs - DBFS_MIN];
    // round(hz * 2^32 / rate) in two 16-bit steps, 32-bit arithmetic only.
    u32 n1 = t->hz << 16, q1 = n1 / t->rate, r1 = n1 % t->rate;
    u32 n2 = r1 << 16, q2 = n2 / t->rate, r2 = n2 % t->rate;
    t->inc = (q1 << 16) + q2 + (r2 * 2u >= t->rate ? 1u : 0u);
}

// Frames [first, first + n) as interleaved S16_LE bytes, the same sample in every channel.
static void tone_fill(const struct tone *t, u32 first, u32 n, u8 *out)
{
    for (u32 i = 0; i < n; i++) {
        u32 s = (u32)tone_sample(t, first + i);
        for (u32 c = 0; c < t->channels; c++) {
            *out++ = (u8)(s & 0xffu);
            *out++ = (u8)((s >> 8) & 0xffu);
        }
    }
}

static void print_request(const struct tone *t, const struct opts *o, int with_device)
{
    o_begin("request");
    if (with_device) {
        o_kv("card", o->card);
        o_kv("device", o->device);
    }
    o_kv("hz", t->hz);
    o_kv("dbfs", t->dbfs);
    o_kv("ms", t->ms);
    o_kv("rate", t->rate);
    o_kv("channels", t->channels);
    o_s(" format=S16_LE");
    o_kv("frames", t->frames);
    o_kv("fade_frames", t->fade);
    o_s(" peak=");
    o_u((t->amp_q8 + 128u) >> 8);
    o_kx("phase_inc", t->inc);
    o_end();
}

#define CHUNK_FRAMES 1024u
static u8 chunk[CHUNK_FRAMES * CH_MAX * 2];

static int write_all(long fd, const u8 *p, u32 n)
{
    while (n) {
        long r = sys_write(fd, p, n);
        if (r == -EINTR)
            continue;
        if (r <= 0)
            return r < 0 ? (int)r : -EIO;
        p += r;
        n -= (u32)r;
    }
    return 0;
}

static int cmd_gen(int argc, char **argv)
{
    struct opts o;
    struct tone t;
    out_fd = 2; // the samples alone go to standard output
    o_begin("tool=audio-tone version=1");
    o_end();
    if (parse_args(argc, argv, 2, OPT_F | OPT_A | OPT_T | OPT_R | OPT_N, 0, &o))
        return result(RC_USAGE, "usage");
    if (check_tone_opts(&o))
        return result(RC_USAGE, "refused");
    tone_setup(&t, &o);
    print_request(&t, &o, 0);
    u32 frame_bytes = 2u * t.channels;
    for (u32 done = 0; done < t.frames;) {
        u32 n = t.frames - done < CHUNK_FRAMES ? t.frames - done : CHUNK_FRAMES;
        tone_fill(&t, done, n, chunk);
        int r = write_all(1, chunk, n * frame_bytes);
        if (r) {
            o_err("write stdout", r);
            return result(RC_IOCTL, "write_failed");
        }
        done += n;
    }
    o_begin("gen");
    o_kv("frames", t.frames);
    o_kv("bytes", (i64)t.frames * frame_bytes);
    o_end();
    return result(RC_OK, "ok");
}

// ---------------------------------------------------------------------------------------------
// PCM

// <dir>/pcmC<card>D<device>p or <dir>/controlC<card>; card and device are below 100.
#define SND_PATH_MAX (sizeof(AUDIO_TONE_SND_DIR) + 24)
static void snd_path(char *buf, const char *kind, i64 card, i64 device, int with_device)
{
    const char *dir = AUDIO_TONE_SND_DIR "/";
    usize n = 0;
    while (*dir)
        buf[n++] = *dir++;
    while (*kind)
        buf[n++] = *kind++;
    i64 nums[2] = { card, device };
    for (int k = 0; k < (with_device ? 2 : 1); k++) {
        if (k)
            buf[n++] = 'D';
        u32 v = (u32)nums[k];
        if (v >= 10)
            buf[n++] = (char)('0' + v / 10u);
        buf[n++] = (char)('0' + v % 10u);
    }
    if (with_device)
        buf[n++] = 'p';
    buf[n] = 0;
}

static void o_version(const char *what, int v)
{
    o_begin(what);
    o_c(' ');
    o_u((u32)v >> 16);
    o_c('.');
    o_u(((u32)v >> 8) & 0xffu);
    o_c('.');
    o_u((u32)v & 0xffu);
    o_end();
}

static void print_pcm_info(const char *what, const struct k_pcm_info *pi)
{
    o_begin(what);
    o_kv("card", pi->card);
    o_kv("device", pi->device);
    o_kv("subdevice", pi->subdevice);
    o_ks("stream", pi->stream == PCM_STREAM_PLAYBACK ? "playback" : "capture");
    o_s(" id=");
    o_q(pi->id, sizeof(pi->id));
    o_s(" name=");
    o_q(pi->name, sizeof(pi->name));
    o_s(" subname=");
    o_q(pi->subname, sizeof(pi->subname));
    o_kv("class", pi->dev_class);
    o_kv("subclass", pi->dev_subclass);
    o_kv("subdevices_count", pi->subdevices_count);
    o_kv("subdevices_avail", pi->subdevices_avail);
    o_end();
}

static struct k_interval *hw_iv(struct k_hw_params *p, int param) { return &p->intervals[param - HW_SAMPLE_BITS]; }

static void hw_any(struct k_hw_params *p)
{
    mem_zero(p, sizeof(*p));
    for (u32 m = 0; m < 3; m++)
        for (u32 w = 0; w < 8; w++)
            p->masks[m].bits[w] = ~0u;
    for (u32 n = 0; n < COUNT(p->intervals); n++)
        p->intervals[n].max = ~0u;
    p->rmask = ~0u; // msbits, rate_num/den, info and fifo_size stay 0: the kernel fills them
}

static void hw_set_mask(struct k_hw_params *p, int param, u32 value)
{
    mem_zero(&p->masks[param], sizeof(p->masks[param]));
    p->masks[param].bits[value >> 5] = 1u << (value & 31u);
}

static void hw_set_int(struct k_hw_params *p, int param, u32 value)
{
    struct k_interval *iv = hw_iv(p, param);
    iv->min = value;
    iv->max = value;
    iv->flags = IV_INTEGER;
}

static void hw_base(struct k_hw_params *p, const struct tone *t)
{
    hw_any(p);
    hw_set_mask(p, HW_ACCESS, PCM_ACCESS_RW_INTERLEAVED);
    hw_set_mask(p, HW_FORMAT, PCM_FORMAT_S16_LE);
    hw_set_mask(p, HW_SUBFORMAT, PCM_SUBFORMAT_STD);
    hw_set_int(p, HW_SAMPLE_BITS, 16);
    hw_set_int(p, HW_FRAME_BITS, 16u * t->channels);
    hw_set_int(p, HW_CHANNELS, t->channels);
    hw_set_int(p, HW_RATE, t->rate);
}

static u32 iv_lo(struct k_hw_params *p, int param)
{
    struct k_interval *iv = hw_iv(p, param);
    return iv->min + ((iv->flags & IV_OPENMIN) ? 1u : 0u);
}

static u32 iv_hi(struct k_hw_params *p, int param)
{
    struct k_interval *iv = hw_iv(p, param);
    return iv->max - ((iv->flags & IV_OPENMAX) && iv->max ? 1u : 0u);
}

static void o_iv(struct k_hw_params *p, const char *key, int param)
{
    u32 lo = iv_lo(p, param), hi = iv_hi(p, param);
    o_c(' ');
    o_s(key);
    o_c('=');
    o_u(lo);
    if (hi != lo) {
        o_s("..");
        o_u(hi);
    }
}

static void o_hw(const char *what, struct k_hw_params *p)
{
    o_begin(what);
    o_kx("access_mask", p->masks[HW_ACCESS].bits[0]);
    o_kx("format_mask", p->masks[HW_FORMAT].bits[0]);
    o_iv(p, "rate", HW_RATE);
    o_iv(p, "channels", HW_CHANNELS);
    o_iv(p, "sample_bits", HW_SAMPLE_BITS);
    o_iv(p, "period_frames", HW_PERIOD_SIZE);
    o_iv(p, "periods", HW_PERIODS);
    o_iv(p, "buffer_frames", HW_BUFFER_SIZE);
    o_end();
}

static u32 clamp_u32(u32 v, u32 lo, u32 hi) { return v < lo ? lo : v > hi ? hi : v; }

static int pcm_status(long fd, struct k_pcm_status *st, int print)
{
    mem_zero(st, sizeof(*st));
    long r = sys_ioctl(fd, PCM_IOCTL_STATUS, st);
    if (r) {
        o_err("pcm status", r);
        return (int)r;
    }
    if (print) {
        static const char *const states[] = { "OPEN", "SETUP", "PREPARED", "RUNNING", "XRUN",
                                              "DRAINING", "PAUSED", "SUSPENDED", "DISCONNECTED" };
        o_begin("status");
        o_ks("state", (u32)st->state < COUNT(states) ? states[st->state] : "?");
        o_kv("hw_ptr", (i64)st->hw_ptr);
        o_kv("appl_ptr", (i64)st->appl_ptr);
        o_kv("avail", (i64)st->avail);
        o_kv("delay", st->delay);
        o_end();
    }
    return 0;
}

// Configure the stream: try a 20 ms period and 4 periods within what the driver allows, else let
// the driver choose. Reports what the driver accepted.
static int pcm_setup(long fd, const struct tone *t, u32 *period, u32 *buffer)
{
    static struct k_hw_params p;
    long r;

    hw_base(&p, t);
    r = sys_ioctl(fd, PCM_IOCTL_HW_REFINE, &p);
    if (r) {
        o_err("hw_refine for the requested rate and channels", r);
        hw_any(&p);
        hw_set_mask(&p, HW_ACCESS, PCM_ACCESS_RW_INTERLEAVED);
        if (!sys_ioctl(fd, PCM_IOCTL_HW_REFINE, &p))
            o_hw("hw_supported", &p);
        return RC_IOCTL;
    }
    o_hw("hw_refine", &p);
    u32 ps = clamp_u32(t->rate / 50u, iv_lo(&p, HW_PERIOD_SIZE), iv_hi(&p, HW_PERIOD_SIZE));
    u32 pc = clamp_u32(4u, iv_lo(&p, HW_PERIODS), iv_hi(&p, HW_PERIODS));

    for (int attempt = 1; attempt <= 2; attempt++) {
        hw_base(&p, t);
        if (attempt == 1) {
            hw_set_int(&p, HW_PERIOD_SIZE, ps);
            hw_set_int(&p, HW_PERIODS, pc);
        }
        r = sys_ioctl(fd, PCM_IOCTL_HW_PARAMS, &p);
        o_begin("hw_params_try");
        o_kv("attempt", attempt);
        if (attempt == 1) {
            o_kv("period_frames", ps);
            o_kv("periods", pc);
        } else {
            o_s(" period_frames=driver periods=driver");
        }
        o_ks("result", r ? errno_name(-r) : "ok");
        o_end();
        if (!r)
            break;
    }
    if (r) {
        o_err("hw_params", r);
        return RC_IOCTL;
    }
    o_begin("hw_params");
    o_ks("access", p.masks[HW_ACCESS].bits[0] == (1u << PCM_ACCESS_RW_INTERLEAVED) ? "RW_INTERLEAVED" : "?");
    o_ks("format", p.masks[HW_FORMAT].bits[0] == (1u << PCM_FORMAT_S16_LE) ? "S16_LE" : "?");
    o_iv(&p, "rate", HW_RATE);
    o_iv(&p, "channels", HW_CHANNELS);
    o_iv(&p, "sample_bits", HW_SAMPLE_BITS);
    o_iv(&p, "frame_bits", HW_FRAME_BITS);
    o_iv(&p, "period_frames", HW_PERIOD_SIZE);
    o_iv(&p, "periods", HW_PERIODS);
    o_iv(&p, "buffer_frames", HW_BUFFER_SIZE);
    o_kv("msbits", p.msbits);
    o_kv("rate_num", p.rate_num);
    o_kv("rate_den", p.rate_den);
    o_kv("fifo_size", (i64)p.fifo_size);
    o_kx("info", p.info);
    o_end();
    if (iv_lo(&p, HW_RATE) != t->rate || iv_lo(&p, HW_CHANNELS) != t->channels ||
        p.masks[HW_FORMAT].bits[0] != (1u << PCM_FORMAT_S16_LE)) {
        o_msg("ERROR", "the driver configured something other than requested");
        return RC_IOCTL;
    }
    *period = iv_lo(&p, HW_PERIOD_SIZE);
    *buffer = iv_lo(&p, HW_BUFFER_SIZE);
    if (!*period || *buffer < *period) {
        o_msg("ERROR", "the driver gave no usable period or buffer size");
        return RC_IOCTL;
    }

    static struct k_sw_params sw;
    mem_zero(&sw, sizeof(sw));
    sw.period_step = 1;
    sw.avail_min = *period;
    sw.xfer_align = 1;
    sw.start_threshold = *buffer; // starts when the buffer is full, or by the drain
    sw.stop_threshold = *buffer;  // an empty buffer is an underrun
    r = sys_ioctl(fd, PCM_IOCTL_SW_PARAMS, &sw);
    if (r) {
        o_err("sw_params", r);
        return RC_IOCTL;
    }
    o_begin("sw_params");
    o_kv("avail_min", (i64)sw.avail_min);
    o_kv("start_threshold", (i64)sw.start_threshold);
    o_kv("stop_threshold", (i64)sw.stop_threshold);
    o_kv("boundary", (i64)sw.boundary);
    o_end();
    return RC_OK;
}

static int play_stream(long fd, const struct tone *t)
{
    struct k_pcm_info pi;
    struct k_pcm_status st;
    int ver = 0;
    u32 period = 0, buffer = 0;
    long r;

    r = sys_ioctl(fd, PCM_IOCTL_PVERSION, &ver);
    if (r) {
        o_err("pcm pversion", r);
        return result(RC_IOCTL, "ioctl_failed");
    }
    o_version("pcm_version", ver);
    mem_zero(&pi, sizeof(pi));
    r = sys_ioctl(fd, PCM_IOCTL_INFO, &pi);
    if (r) {
        o_err("pcm info", r);
        return result(RC_IOCTL, "ioctl_failed");
    }
    print_pcm_info("pcm_info", &pi);
    int rc = pcm_setup(fd, t, &period, &buffer);
    if (rc)
        return result(rc, "not_supported");
    r = sys_ioctl(fd, PCM_IOCTL_PREPARE, 0);
    if (r) {
        o_err("prepare", r);
        return result(RC_IOCTL, "ioctl_failed");
    }
    o_msg("prepare", "ok");

    u32 frame_bytes = 2u * t->channels;
    u32 buffer_ms = (buffer < 4000000u ? buffer : 4000000u) * 1000u / t->rate + 1u;
    u32 start = now_ms(), waits = 0, done = 0;
    u32 deadline = t->ms + 2u * buffer_ms + SLACK_MS;
    while (done < t->frames) {
        u32 n = t->frames - done < CHUNK_FRAMES ? t->frames - done : CHUNK_FRAMES;
        u32 off = 0;
        tone_fill(t, done, n, chunk);
        while (off < n) {
            struct k_xferi x = { 0, chunk + off * frame_bytes, n - off };
            r = sys_ioctl(fd, PCM_IOCTL_WRITEI_FRAMES, &x);
            if (!r && x.result > 0) {
                off += (u32)x.result;
                done += (u32)x.result;
                continue;
            }
            if (!r || r == -EAGAIN || r == -EINTR) {
                if (now_ms() - start > deadline) {
                    o_begin("ERROR timeout writing");
                    o_kv("frames_written", done);
                    o_kv("of", t->frames);
                    o_end();
                    pcm_status(fd, &st, 1);
                    sys_ioctl(fd, PCM_IOCTL_DROP, 0);
                    return result(RC_TIMEOUT, "timeout");
                }
                sys_poll_out(fd, 20);
                waits++;
                continue;
            }
            if (r == -EPIPE) {
                o_begin("ERROR underrun");
                o_s(" errno=EPIPE");
                o_kv("frames_written", done);
                o_kv("of", t->frames);
                o_end();
                pcm_status(fd, &st, 1);
                sys_ioctl(fd, PCM_IOCTL_DROP, 0);
                return result(RC_UNDERRUN, "underrun");
            }
            o_err("writei", r);
            pcm_status(fd, &st, 1);
            sys_ioctl(fd, PCM_IOCTL_DROP, 0);
            return result(RC_IOCTL, "ioctl_failed");
        }
    }
    o_begin("write");
    o_kv("frames_written", done);
    o_kv("of", t->frames);
    o_kv("waits", waits);
    o_kv("elapsed_ms", now_ms() - start);
    o_end();

    // Non-blocking drain: starts the stream if it has not started, then the state is watched
    // until the driver has played everything (state SETUP).
    u32 drain_start = now_ms();
    r = sys_ioctl(fd, PCM_IOCTL_DRAIN, 0);
    if (r && r != -EAGAIN) {
        o_err("drain", r);
        pcm_status(fd, &st, 1);
        sys_ioctl(fd, PCM_IOCTL_DROP, 0);
        return result(r == -EPIPE ? RC_UNDERRUN : RC_IOCTL, r == -EPIPE ? "underrun" : "ioctl_failed");
    }
    for (;;) {
        if (pcm_status(fd, &st, 0))
            return result(RC_IOCTL, "ioctl_failed");
        if (st.state == PCM_STATE_SETUP || st.state == PCM_STATE_PREPARED)
            break;
        if (st.state == PCM_STATE_XRUN) {
            o_msg("ERROR", "underrun while draining");
            pcm_status(fd, &st, 1);
            sys_ioctl(fd, PCM_IOCTL_DROP, 0);
            return result(RC_UNDERRUN, "underrun");
        }
        if (st.state != PCM_STATE_DRAINING && st.state != PCM_STATE_RUNNING) {
            o_msg("ERROR", "unexpected stream state while draining");
            pcm_status(fd, &st, 1);
            sys_ioctl(fd, PCM_IOCTL_DROP, 0);
            return result(RC_IOCTL, "bad_state");
        }
        if (now_ms() - drain_start > buffer_ms + t->ms + SLACK_MS) {
            o_msg("ERROR", "timeout draining");
            pcm_status(fd, &st, 1);
            sys_ioctl(fd, PCM_IOCTL_DROP, 0);
            return result(RC_TIMEOUT, "timeout");
        }
        sleep_ms(5);
    }
    o_begin("drain");
    o_s(" ok");
    o_kv("elapsed_ms", now_ms() - drain_start);
    o_kv("total_ms", now_ms() - start);
    o_end();
    pcm_status(fd, &st, 1);
    return result(RC_OK, "ok");
}

static int cmd_play(int argc, char **argv)
{
    struct opts o;
    struct tone t;
    char path[SND_PATH_MAX];
    o_begin("tool=audio-tone version=1");
    o_end();
    if (parse_args(argc, argv, 2, OPT_C | OPT_D | OPT_F | OPT_A | OPT_T | OPT_R | OPT_N, 0, &o))
        return result(RC_USAGE, "usage");
    if (check_tone_opts(&o) | check_card_opts(&o))
        return result(RC_USAGE, "refused");
    tone_setup(&t, &o);
    print_request(&t, &o, 1);
    snd_path(path, "pcmC", o.card, o.device, 1);
    long fd = sys_open(path, OPEN_PCM);
    o_begin("open");
    o_s(" path=");
    o_s(path);
    o_ks("result", fd < 0 ? errno_name(-fd) : "ok");
    o_end();
    if (fd < 0) {
        o_err(fd == -EBUSY ? "open: in use by another program" : "open", fd);
        return result(RC_OPEN, "open_failed");
    }
    int rc = play_stream(fd, &t);
    sys_close(fd);
    return rc;
}

// ---------------------------------------------------------------------------------------------
// Control device

static long ctl_open(i64 card, int writable)
{
    char path[SND_PATH_MAX];
    snd_path(path, "controlC", card, 0, 0);
    long fd = sys_open(path, writable ? OPEN_RW : OPEN_RO);
    if (fd < 0) {
        o_begin("ERROR open");
        o_s(" path=");
        o_s(path);
        o_ks("errno", errno_name(-fd));
        o_end();
    }
    return fd;
}

static int ctl_hello(long fd)
{
    int ver = 0;
    static struct k_ctl_card_info ci;
    long r = sys_ioctl(fd, CTL_IOCTL_PVERSION, &ver);
    if (r) {
        o_err("ctl pversion", r);
        return RC_IOCTL;
    }
    o_version("ctl_version", ver);
    mem_zero(&ci, sizeof(ci));
    r = sys_ioctl(fd, CTL_IOCTL_CARD_INFO, &ci);
    if (r) {
        o_err("card info", r);
        return RC_IOCTL;
    }
    o_begin("card");
    o_kv("card", ci.card);
    o_s(" id=");
    o_q(ci.id, sizeof(ci.id));
    o_s(" driver=");
    o_q(ci.driver, sizeof(ci.driver));
    o_s(" name=");
    o_q(ci.name, sizeof(ci.name));
    o_s(" longname=");
    o_q(ci.longname, sizeof(ci.longname));
    o_s(" mixername=");
    o_q(ci.mixername, sizeof(ci.mixername));
    o_s(" components=");
    o_q(ci.components, sizeof(ci.components));
    o_end();
    return RC_OK;
}

#define ID_CHUNK 32u
static struct k_elem_id ids[ID_CHUNK];

static long ctl_list_chunk(long fd, u32 offset, u32 space, u32 *used, u32 *count)
{
    struct k_elem_list l;
    mem_zero(&l, sizeof(l));
    l.offset = offset;
    l.space = space;
    l.pids = space ? ids : 0;
    long r = sys_ioctl(fd, CTL_IOCTL_ELEM_LIST, &l);
    if (r)
        return r;
    *used = l.used > space ? space : l.used;
    *count = l.count;
    return 0;
}

static long ctl_info(long fd, u32 numid, struct k_elem_info *in)
{
    mem_zero(in, sizeof(*in));
    in->id.numid = numid;
    return sys_ioctl(fd, CTL_IOCTL_ELEM_INFO, in);
}

static long ctl_item(long fd, u32 numid, u32 item, struct k_elem_info *out)
{
    mem_zero(out, sizeof(*out));
    out->id.numid = numid;
    out->value.enumerated.item = item;
    return sys_ioctl(fd, CTL_IOCTL_ELEM_INFO, out);
}

static const char *type_name(i32 type)
{
    static const char *const names[] = { "NONE", "BOOLEAN", "INTEGER", "ENUMERATED", "BYTES", "IEC958", "INTEGER64" };
    return (u32)type < COUNT(names) ? names[type] : "?";
}

static const char *iface_name(i32 iface)
{
    static const char *const names[] = { "CARD", "HWDEP", "MIXER", "PCM", "RAWMIDI", "TIMER", "SEQUENCER" };
    return (u32)iface < COUNT(names) ? names[iface] : "?";
}

static void o_id(const struct k_elem_id *id)
{
    o_kv("numid", id->numid);
    o_ks("iface", iface_name(id->iface));
    o_s(" name=");
    o_q(id->name, sizeof(id->name));
    o_kv("index", id->index);
    o_kv("device", id->device);
    o_kv("subdevice", id->subdevice);
}

static void o_access(u32 a)
{
    o_s(" access=");
    o_c((a & CTL_ACCESS_READ) ? 'r' : '-');
    o_c((a & CTL_ACCESS_WRITE) ? 'w' : '-');
    if (a & CTL_ACCESS_VOLATILE)
        o_s("+volatile");
    if (a & CTL_ACCESS_INACTIVE)
        o_s("+inactive");
    if (a & CTL_ACCESS_LOCK)
        o_s("+locked");
    if (a & CTL_ACCESS_TLV_READ)
        o_s("+tlv");
    if (a & CTL_ACCESS_USER)
        o_s("+user");
}

static u32 value_slots(const struct k_elem_info *in)
{
    u32 cap = in->type == CTL_TYPE_INTEGER64 ? 64u : in->type == CTL_TYPE_BYTES ? 512u : 128u;
    return in->count < cap ? in->count : cap;
}

static void o_item_name(long fd, u32 numid, u32 item)
{
    static struct k_elem_info e;
    if (ctl_item(fd, numid, item, &e))
        o_s("?");
    else
        o_q((const u8 *)e.value.enumerated.name, sizeof(e.value.enumerated.name));
}

// numid, iface, name, type, count, limits or item names; one line per control.
static void print_ctl(long fd, const struct k_elem_info *in)
{
    o_begin("ctl");
    o_id(&in->id);
    o_ks("type", type_name(in->type));
    o_access(in->access);
    o_kv("count", in->count);
    if (in->type == CTL_TYPE_INTEGER || in->type == CTL_TYPE_BOOLEAN) {
        o_kv("min", in->value.integer.min);
        o_kv("max", in->value.integer.max);
        o_kv("step", in->value.integer.step);
    } else if (in->type == CTL_TYPE_INTEGER64) {
        o_kv("min", in->value.integer64.min);
        o_kv("max", in->value.integer64.max);
        o_kv("step", in->value.integer64.step);
    } else if (in->type == CTL_TYPE_ENUMERATED) {
        o_kv("items", in->value.enumerated.items);
        o_s(" names=");
        for (u32 i = 0; i < in->value.enumerated.items && i < 1024u; i++) {
            if (i)
                o_c(',');
            o_item_name(fd, in->id.numid, i);
        }
    }
    o_end();
}

static void o_values(long fd, const struct k_elem_info *in, const struct k_elem_value *v)
{
    u32 n = value_slots(in);
    o_s(" values=");
    if (in->type == CTL_TYPE_IEC958) {
        for (u32 i = 0; i < 24; i++)
            o_hex_byte(v->value.bytes[i]);
        return;
    }
    for (u32 i = 0; i < n; i++) {
        if (i && in->type != CTL_TYPE_BYTES)
            o_c(',');
        if (in->type == CTL_TYPE_INTEGER || in->type == CTL_TYPE_BOOLEAN)
            o_i(v->value.integer[i]);
        else if (in->type == CTL_TYPE_INTEGER64)
            o_i(v->value.integer64[i]);
        else if (in->type == CTL_TYPE_ENUMERATED)
            o_u(v->value.enumerated[i]);
        else if (in->type == CTL_TYPE_BYTES)
            o_hex_byte(v->value.bytes[i]);
    }
    if (in->type == CTL_TYPE_ENUMERATED) {
        o_s(" value_names=");
        for (u32 i = 0; i < n; i++) {
            if (i)
                o_c(',');
            o_item_name(fd, in->id.numid, v->value.enumerated[i]);
        }
    }
}

static long ctl_read(long fd, const struct k_elem_info *in, struct k_elem_value *v)
{
    mem_zero(v, sizeof(*v));
    v->id.numid = in->id.numid;
    return sys_ioctl(fd, CTL_IOCTL_ELEM_READ, v);
}

static void print_value_line(long fd, const char *what, const struct k_elem_info *in, const struct k_elem_value *v)
{
    o_begin(what);
    o_id(&in->id);
    o_ks("type", type_name(in->type));
    o_kv("count", in->count);
    o_values(fd, in, v);
    o_end();
}

// "#<numid>" or an exact name. A name used by more than one control is refused. On failure
// *word is the word of the result line.
static int ctl_find(long fd, const char *spec, struct k_elem_info *in, const char **word)
{
    i64 numid = 0;
    *word = "ioctl_failed";
    if (spec[0] == '#') {
        if (parse_i64(spec + 1, &numid) || numid <= 0 || numid > 0xffffffffll) {
            o_begin("ERROR usage bad numid ");
            o_qs(spec);
            o_end();
            *word = "usage";
            return RC_USAGE;
        }
    } else {
        u32 count = 0, used = 0, matches = 0;
        long r = ctl_list_chunk(fd, 0, 0, &used, &count);
        if (r) {
            o_err("elem_list", r);
            return RC_IOCTL;
        }
        for (u32 off = 0; off < count; off += used) {
            r = ctl_list_chunk(fd, off, ID_CHUNK, &used, &count);
            if (r) {
                o_err("elem_list", r);
                return RC_IOCTL;
            }
            if (!used)
                break;
            for (u32 i = 0; i < used; i++) {
                if (!field_eq(ids[i].name, sizeof(ids[i].name), spec))
                    continue;
                if (matches++)
                    numid = -1;
                else
                    numid = ids[i].numid;
                o_begin("ctl_match");
                o_id(&ids[i]);
                o_end();
            }
        }
        if (!matches) {
            o_begin("ERROR no control named ");
            o_qs(spec);
            o_end();
            *word = "not_found";
            return RC_OPEN;
        }
        if (matches > 1) {
            o_begin("ERROR more than one control is named ");
            o_qs(spec);
            o_s("; give #numid");
            o_end();
            *word = "ambiguous";
            return RC_USAGE;
        }
    }
    long r = ctl_info(fd, (u32)numid, in);
    if (r) {
        o_begin("ERROR elem_info");
        o_kv("numid", numid);
        o_ks("errno", errno_name(-r));
        o_end();
        if (r == -ENOENT)
            *word = "not_found";
        return r == -ENOENT ? RC_OPEN : RC_IOCTL;
    }
    return RC_OK;
}

static int value_refused(const char *token, const char *why, i64 lo, i64 hi)
{
    o_begin("ERROR refused value ");
    o_qs(token);
    o_c(' ');
    o_s(why);
    if (lo <= hi) {
        o_s(" limit=");
        o_i(lo);
        o_s("..");
        o_i(hi);
    }
    o_end();
    return RC_USAGE;
}

static int parse_ctl_value(long fd, const struct k_elem_info *in, const char *tok, i64 *out)
{
    static struct k_elem_info e;
    i64 v;
    switch (in->type) {
    case CTL_TYPE_BOOLEAN:
        if (str_eq(tok, "on") || str_eq(tok, "1"))
            *out = 1;
        else if (str_eq(tok, "off") || str_eq(tok, "0"))
            *out = 0;
        else
            return value_refused(tok, "is not 0, 1, on or off", 0, 1);
        return RC_OK;
    case CTL_TYPE_INTEGER:
    case CTL_TYPE_INTEGER64: {
        i64 lo = in->type == CTL_TYPE_INTEGER ? in->value.integer.min : in->value.integer64.min;
        i64 hi = in->type == CTL_TYPE_INTEGER ? in->value.integer.max : in->value.integer64.max;
        i64 step = in->type == CTL_TYPE_INTEGER ? in->value.integer.step : in->value.integer64.step;
        if (parse_i64(tok, &v))
            return value_refused(tok, "is not a decimal integer", 1, 0);
        if (v < lo || v > hi)
            return value_refused(tok, "is outside the control's range", lo, hi);
        if (step > 0 && u64_mod((u64)v - (u64)lo, (u64)step)) {
            o_begin("ERROR refused value ");
            o_qs(tok);
            o_s(" is not min plus a multiple of step");
            o_kv("step", step);
            o_end();
            return RC_USAGE;
        }
        *out = v;
        return RC_OK;
    }
    case CTL_TYPE_ENUMERATED:
        for (u32 i = 0; i < in->value.enumerated.items; i++) {
            if (ctl_item(fd, in->id.numid, i, &e))
                break;
            if (field_eq((const u8 *)e.value.enumerated.name, sizeof(e.value.enumerated.name), tok)) {
                *out = i;
                return RC_OK;
            }
        }
        if (parse_i64(tok, &v))
            return value_refused(tok, "is neither an item name nor an item number", 0, (i64)in->value.enumerated.items - 1);
        if (v < 0 || v >= (i64)in->value.enumerated.items)
            return value_refused(tok, "is not an item number", 0, (i64)in->value.enumerated.items - 1);
        *out = v;
        return RC_OK;
    default:
        o_begin("ERROR refused: setting type ");
        o_s(type_name(in->type));
        o_s(" is not supported");
        o_end();
        return RC_USAGE;
    }
}

static void put_value(const struct k_elem_info *in, struct k_elem_value *v, u32 i, i64 x)
{
    if (in->type == CTL_TYPE_INTEGER64)
        v->value.integer64[i] = x;
    else if (in->type == CTL_TYPE_ENUMERATED)
        v->value.enumerated[i] = (u32)x;
    else
        v->value.integer[i] = (long)x;
}

static i64 get_value(const struct k_elem_info *in, const struct k_elem_value *v, u32 i)
{
    if (in->type == CTL_TYPE_INTEGER64)
        return v->value.integer64[i];
    if (in->type == CTL_TYPE_ENUMERATED)
        return v->value.enumerated[i];
    return v->value.integer[i];
}

static int ctl_set(long fd, const struct k_elem_info *in, const char *text)
{
    static struct k_elem_value v, after;
    static i64 want[128];
    static char tok[128];
    u32 n = value_slots(in), ntok = 0;

    if (!(in->access & CTL_ACCESS_WRITE)) {
        o_msg("ERROR refused:", "the control is not writable");
        return result(RC_USAGE, "refused");
    }
    if (in->type != CTL_TYPE_BOOLEAN && in->type != CTL_TYPE_INTEGER &&
        in->type != CTL_TYPE_INTEGER64 && in->type != CTL_TYPE_ENUMERATED) {
        int rc = parse_ctl_value(fd, in, "", &want[0]);
        return result(rc, "refused");
    }
    if (!n) {
        o_msg("ERROR refused:", "the control has no values");
        return result(RC_USAGE, "refused");
    }
    for (const char *p = text;;) {
        u32 len = 0;
        while (*p && *p != ',') {
            if (len + 1 >= sizeof(tok)) {
                o_msg("ERROR refused:", "a value is too long");
                return result(RC_USAGE, "refused");
            }
            tok[len++] = *p++;
        }
        tok[len] = 0;
        if (ntok == n) {
            o_begin("ERROR refused: more values than the control has");
            o_kv("count", n);
            o_end();
            return result(RC_USAGE, "refused");
        }
        int rc = parse_ctl_value(fd, in, tok, &want[ntok]);
        if (rc)
            return result(rc, "refused");
        ntok++;
        if (!*p)
            break;
        p++;
    }
    if (ntok != 1 && ntok != n) {
        o_begin("ERROR refused: give one value for all or one per value");
        o_kv("count", n);
        o_kv("given", ntok);
        o_end();
        return result(RC_USAGE, "refused");
    }
    for (u32 i = ntok; i < n; i++)
        want[i] = want[0];

    int readable = (in->access & CTL_ACCESS_READ) != 0;
    long r;
    if (readable) {
        r = ctl_read(fd, in, &v);
        if (r) {
            o_err("elem_read", r);
            return result(RC_IOCTL, "ioctl_failed");
        }
        print_value_line(fd, "ctl_before", in, &v);
    } else {
        mem_zero(&v, sizeof(v));
    }
    v.id = in->id;
    for (u32 i = 0; i < n; i++)
        put_value(in, &v, i, want[i]);
    r = sys_ioctl(fd, CTL_IOCTL_ELEM_WRITE, &v);
    if (r < 0) {
        o_err("elem_write", r);
        return result(RC_IOCTL, "ioctl_failed");
    }
    o_begin("ctl_write");
    o_kv("numid", in->id.numid);
    o_s(" ok");
    o_end();
    if (!readable)
        return result(RC_OK, "ok");
    r = ctl_read(fd, in, &after);
    if (r) {
        o_err("elem_read", r);
        return result(RC_IOCTL, "ioctl_failed");
    }
    print_value_line(fd, "ctl_after", in, &after);
    for (u32 i = 0; i < n; i++) {
        if (get_value(in, &after, i) != want[i]) {
            o_msg("WARN", "the value read back differs from the value written");
            return result(RC_READBACK, "readback_differs");
        }
    }
    return result(RC_OK, "ok");
}

static int cmd_ctl(int argc, char **argv)
{
    struct opts o;
    static struct k_elem_info in;
    o_begin("tool=audio-tone version=1");
    o_end();
    const char *sub = argc > 2 ? argv[2] : "";
    int list = str_eq(sub, "list"), get = str_eq(sub, "get"), set = str_eq(sub, "set");
    if (!list && !get && !set) {
        o_msg("ERROR usage", "ctl needs list, get or set");
        usage();
        return result(RC_USAGE, "usage");
    }
    int want_pos = list ? 0 : get ? 1 : 2;
    if (parse_args(argc, argv, 3, OPT_C, 3, &o))
        return result(RC_USAGE, "usage");
    if (o.npos != want_pos) {
        o_begin("ERROR usage ctl ");
        o_s(sub);
        o_s(list ? " takes no name" : get ? " needs <name|#numid>" : " needs <name|#numid> <value>[,<value>...]");
        o_end();
        return result(RC_USAGE, "usage");
    }
    if (check_range("card", o.card, 0, CARD_MAX))
        return result(RC_USAGE, "refused");
    long fd = ctl_open(o.card, set);
    if (fd < 0)
        return result(RC_OPEN, "open_failed");
    int rc = ctl_hello(fd);
    if (rc) {
        sys_close(fd);
        return result(rc, "ioctl_failed");
    }
    if (list) {
        u32 count = 0, used = 0, shown = 0;
        long r = ctl_list_chunk(fd, 0, 0, &used, &count);
        for (u32 off = 0; !r && off < count; off += used) {
            r = ctl_list_chunk(fd, off, ID_CHUNK, &used, &count);
            if (r || !used)
                break;
            for (u32 i = 0; i < used; i++) {
                long e = ctl_info(fd, ids[i].numid, &in);
                if (e) {
                    o_begin("ctl");
                    o_id(&ids[i]);
                    o_ks("info_errno", errno_name(-e));
                    o_end();
                    continue;
                }
                print_ctl(fd, &in);
                shown++;
            }
        }
        if (r) {
            o_err("elem_list", r);
            sys_close(fd);
            return result(RC_IOCTL, "ioctl_failed");
        }
        o_begin("ctl_count");
        o_kv("controls", count);
        o_kv("listed", shown);
        o_end();
        sys_close(fd);
        return result(RC_OK, "ok");
    }
    const char *word;
    rc = ctl_find(fd, o.pos[0], &in, &word);
    if (rc) {
        sys_close(fd);
        return result(rc, word);
    }
    print_ctl(fd, &in);
    if (get) {
        static struct k_elem_value v;
        if (!(in.access & CTL_ACCESS_READ)) {
            o_msg("ERROR", "the control is not readable");
            sys_close(fd);
            return result(RC_USAGE, "refused");
        }
        long r = ctl_read(fd, &in, &v);
        if (r) {
            o_err("elem_read", r);
            sys_close(fd);
            return result(RC_IOCTL, "ioctl_failed");
        }
        print_value_line(fd, "ctl_value", &in, &v);
        sys_close(fd);
        return result(RC_OK, "ok");
    }
    rc = ctl_set(fd, &in, o.pos[1]);
    sys_close(fd);
    return rc;
}

static int cmd_info(int argc, char **argv)
{
    struct opts o;
    static struct k_pcm_info pi;
    o_begin("tool=audio-tone version=1");
    o_end();
    if (parse_args(argc, argv, 2, OPT_C | OPT_D, 0, &o))
        return result(RC_USAGE, "usage");
    if (check_card_opts(&o))
        return result(RC_USAGE, "refused");
    long fd = ctl_open(o.card, 0);
    if (fd < 0)
        return result(RC_OPEN, "open_failed");
    int rc = ctl_hello(fd);
    if (rc) {
        sys_close(fd);
        return result(rc, "ioctl_failed");
    }
    // Every PCM device of the card, as the control device reports it (nothing is opened).
    int dev = -1;
    for (u32 guard = 0; guard < 256; guard++) {
        if (sys_ioctl(fd, CTL_IOCTL_PCM_NEXT_DEVICE, &dev) || dev < 0)
            break;
        for (int stream = 0; stream < 2; stream++) {
            mem_zero(&pi, sizeof(pi));
            pi.device = (u32)dev;
            pi.stream = stream;
            if (!sys_ioctl(fd, CTL_IOCTL_PCM_INFO, &pi))
                print_pcm_info("pcm_device", &pi);
        }
    }
    mem_zero(&pi, sizeof(pi));
    pi.device = (u32)o.device;
    pi.stream = PCM_STREAM_PLAYBACK;
    long r = sys_ioctl(fd, CTL_IOCTL_PCM_INFO, &pi);
    sys_close(fd);
    if (r) {
        o_begin("ERROR no playback stream");
        o_kv("device", o.device);
        o_ks("errno", errno_name(-r));
        o_end();
        return result(RC_OPEN, "not_found");
    }
    print_pcm_info("pcm_info", &pi);
    return result(RC_OK, "ok");
}

// ---------------------------------------------------------------------------------------------
// Entry

static int run(int argc, char **argv)
{
    const char *cmd = argc > 1 ? argv[1] : "";
    if (str_eq(cmd, "gen"))
        return cmd_gen(argc, argv);
    if (str_eq(cmd, "play"))
        return cmd_play(argc, argv);
    if (str_eq(cmd, "info"))
        return cmd_info(argc, argv);
    if (str_eq(cmd, "ctl"))
        return cmd_ctl(argc, argv);
    o_begin("tool=audio-tone version=1");
    o_end();
    usage();
    if (str_eq(cmd, "help") || str_eq(cmd, "-h") || str_eq(cmd, "--help"))
        return result(RC_OK, "ok");
    if (*cmd) {
        o_begin("ERROR usage unknown command ");
        o_qs(cmd);
        o_end();
    }
    return result(RC_USAGE, "usage");
}

#ifdef AUDIO_TONE_HOST
int main(int argc, char **argv)
{
    int rc = run(argc, argv);
    out_flush();
    return rc;
}
#else
__attribute__((used, noreturn)) void audio_tone_entry(long *sp);

__attribute__((used, noreturn)) void audio_tone_entry(long *sp)
{
    int rc = run((int)sp[0], (char **)(sp + 1));
    out_flush();
    sys_exit(rc);
}

// The kernel starts here with sp pointing at argc, argv[], NULL, envp[].
__attribute__((naked, noreturn, used)) void _start(void)
{
    __asm__ volatile("mov r0, sp\n\t"
                     "bic r1, r0, #7\n\t"
                     "mov sp, r1\n\t"
                     "bl audio_tone_entry\n\t"
                     "1: b 1b\n\t");
}
#endif
