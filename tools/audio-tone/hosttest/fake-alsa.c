// SPDX-License-Identifier: Apache-2.0
// Copyright The bb2droid Authors
//
// A simulated sound card for the host test. This file includes ../audio-tone.c built for the
// host (AUDIO_TONE_HOST) with its open, close, ioctl and poll calls sent here (AUDIO_TONE_FAKE),
// so play, info and ctl run their whole ioctl sequences without a phone. Nothing is opened: the
// device folder is the made-up /fake-snd.
//
// Card 0 has PCM device 0 (playback) and device 1 (capture only) and the controls of `ctls`
// below. FAKE_ALSA (environment) picks a behaviour of the playback stream:
//   ok        (default) accepts the request, takes frames in pieces of at most 700, says EAGAIN
//             on every third write, plays one period per poll or status call
//   nofixed   HW_PARAMS refuses a fixed period size or count, so the second attempt is used
//   norate    only 8000 Hz exists
//   underrun  WRITEI fails with EPIPE once 2000 frames are in
//   stall     WRITEI never takes a frame
//   busy      opening the PCM fails with EBUSY
// FAKE_ALSA_PCM names a file that receives every frame written; FAKE_ALSA_LOG a file that
// receives one line per ioctl.

// usleep() below: glibc declares it under -std=c11 only with _DEFAULT_SOURCE.
#define _DEFAULT_SOURCE 1
#define AUDIO_TONE_HOST 1
#define AUDIO_TONE_FAKE 1
#define AUDIO_TONE_SND_DIR "/fake-snd"
#include "../audio-tone.c"

#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define FD_CTL 100
#define FD_PCM 101

static const char *mode(void)
{
    const char *m = getenv("FAKE_ALSA");
    return m ? m : "ok";
}

static void flog(const char *fmt, long a, long b, long r)
{
    const char *path = getenv("FAKE_ALSA_LOG");
    if (!path)
        return;
    FILE *f = fopen(path, "a");
    if (!f)
        return;
    fprintf(f, fmt, a, b);
    fprintf(f, " -> %ld\n", r);
    fclose(f);
}

// ---- controls ----

static const char *const rx_items[] = { "ZERO", "RX1", "RX2", "IIR1" };

struct fake_ctl {
    const char *name;
    u32 index;
    i32 type;
    u32 access;
    u32 count;
    i64 min, max, step;
    const char *const *items;
    u32 nitems;
    i64 val[4];
    int clamp5; // the driver keeps at most 5 and says nothing
};

#define RW (CTL_ACCESS_READ | CTL_ACCESS_WRITE)
static struct fake_ctl ctls[] = {
    { "Speaker Volume", 0, CTL_TYPE_INTEGER, RW, 2, 0, 124, 0, 0, 0, { 50, 50 }, 0 },
    { "Speaker Switch", 0, CTL_TYPE_BOOLEAN, RW, 1, 0, 1, 0, 0, 0, { 0 }, 0 },
    { "RX1 MIX1 INP1", 0, CTL_TYPE_ENUMERATED, RW, 1, 0, 0, 0, rx_items, 4, { 0 }, 0 },
    { "Dup Name", 0, CTL_TYPE_INTEGER, RW, 1, 0, 1, 0, 0, 0, { 0 }, 0 },
    { "Dup Name", 1, CTL_TYPE_INTEGER, RW, 1, 0, 1, 0, 0, 0, { 0 }, 0 },
    { "Read Only", 0, CTL_TYPE_INTEGER, CTL_ACCESS_READ, 1, 0, 10, 0, 0, 0, { 7 }, 0 },
    { "Big Gain", 0, CTL_TYPE_INTEGER64, RW, 1, -1000000000000ll, 1000000000000ll, 0, 0, 0, { -5000000000ll }, 0 },
    { "Stepped", 0, CTL_TYPE_INTEGER, RW, 1, -84, 40, 4, 0, 0, { 0 }, 0 },
    { "Clamping", 0, CTL_TYPE_INTEGER, RW, 1, 0, 10, 0, 0, 0, { 0 }, 1 },
    { "Data", 0, CTL_TYPE_BYTES, RW, 4, 0, 0, 0, 0, 0, { 0xde, 0xad, 0xbe, 0xef }, 0 },
    { "Odd 'name", 0, CTL_TYPE_BOOLEAN, RW | CTL_ACCESS_INACTIVE | CTL_ACCESS_VOLATILE, 1, 0, 1, 0, 0, 0, { 1 }, 0 },
};

static void fill_id(struct k_elem_id *id, u32 numid)
{
    const struct fake_ctl *c = &ctls[numid - 1];
    memset(id, 0, sizeof(*id));
    id->numid = numid;
    id->iface = 2; // MIXER
    id->index = c->index;
    strncpy((char *)id->name, c->name, sizeof(id->name) - 1);
}

static long ctl_ioctl(u32 req, void *arg)
{
    if (req == CTL_IOCTL_PVERSION) {
        *(int *)arg = 0x20007;
        return 0;
    }
    if (req == CTL_IOCTL_CARD_INFO) {
        struct k_ctl_card_info *ci = arg;
        memset(ci, 0, sizeof(*ci));
        strcpy((char *)ci->id, "fake");
        strcpy((char *)ci->driver, "fake");
        strcpy((char *)ci->name, "Fake card");
        strcpy((char *)ci->longname, "Fake card for the host test");
        strcpy((char *)ci->mixername, "fake mixer");
        return 0;
    }
    if (req == CTL_IOCTL_ELEM_LIST) {
        struct k_elem_list *l = arg;
        u32 n = (u32)COUNT(ctls), used = 0;
        for (u32 i = l->offset; i < n && used < l->space; i++)
            fill_id(&l->pids[used++], i + 1);
        l->used = used;
        l->count = n;
        return 0;
    }
    if (req == CTL_IOCTL_ELEM_INFO) {
        struct k_elem_info *in = arg;
        u32 numid = in->id.numid, item = in->value.enumerated.item;
        if (!numid || numid > COUNT(ctls))
            return -ENOENT;
        const struct fake_ctl *c = &ctls[numid - 1];
        memset(in, 0, sizeof(*in));
        fill_id(&in->id, numid);
        in->type = c->type;
        in->access = c->access;
        in->count = c->count;
        if (c->type == CTL_TYPE_INTEGER64) {
            in->value.integer64.min = c->min;
            in->value.integer64.max = c->max;
            in->value.integer64.step = c->step;
        } else if (c->type == CTL_TYPE_ENUMERATED) {
            in->value.enumerated.items = c->nitems;
            if (item >= c->nitems)
                item = c->nitems - 1;
            in->value.enumerated.item = item;
            strncpy(in->value.enumerated.name, c->items[item], sizeof(in->value.enumerated.name) - 1);
        } else if (c->type != CTL_TYPE_BYTES) {
            in->value.integer.min = (long)c->min;
            in->value.integer.max = (long)c->max;
            in->value.integer.step = (long)c->step;
        }
        return 0;
    }
    if (req == CTL_IOCTL_ELEM_READ || req == CTL_IOCTL_ELEM_WRITE) {
        struct k_elem_value *v = arg;
        u32 numid = v->id.numid;
        if (!numid || numid > COUNT(ctls))
            return -ENOENT;
        struct fake_ctl *c = &ctls[numid - 1];
        if (req == CTL_IOCTL_ELEM_READ) {
            if (!(c->access & CTL_ACCESS_READ))
                return -EPERM;
            for (u32 i = 0; i < c->count; i++) {
                if (c->type == CTL_TYPE_INTEGER64)
                    v->value.integer64[i] = c->val[i];
                else if (c->type == CTL_TYPE_ENUMERATED)
                    v->value.enumerated[i] = (u32)c->val[i];
                else if (c->type == CTL_TYPE_BYTES)
                    v->value.bytes[i] = (u8)c->val[i];
                else
                    v->value.integer[i] = (long)c->val[i];
            }
            return 0;
        }
        if (!(c->access & CTL_ACCESS_WRITE))
            return -EPERM;
        for (u32 i = 0; i < c->count; i++) {
            i64 x = c->type == CTL_TYPE_INTEGER64 ? v->value.integer64[i]
                    : c->type == CTL_TYPE_ENUMERATED ? (i64)v->value.enumerated[i]
                                                      : (i64)v->value.integer[i];
            c->val[i] = c->clamp5 && x > 5 ? 5 : x;
        }
        flog("WRITE numid=%ld value0=%ld", (long)numid, (long)c->val[0], 0);
        return 0;
    }
    if (req == CTL_IOCTL_PCM_NEXT_DEVICE) {
        int *d = arg;
        *d = *d < 0 ? 0 : *d == 0 ? 1 : -1;
        return 0;
    }
    if (req == CTL_IOCTL_PCM_INFO) {
        struct k_pcm_info *pi = arg;
        u32 dev = pi->device;
        i32 stream = pi->stream;
        if (dev > 1)
            return -ENXIO;
        if ((dev == 0 && stream != 0) || (dev == 1 && stream != 1))
            return -ENOENT;
        memset(pi, 0, sizeof(*pi));
        pi->device = dev;
        pi->stream = stream;
        strcpy((char *)pi->id, dev ? "MultiMedia1 capture" : "MultiMedia1");
        strcpy((char *)pi->name, dev ? "fake capture" : "fake playback");
        pi->subdevices_count = 1;
        pi->subdevices_avail = 1;
        return 0;
    }
    return -ENOTTY;
}

// ---- playback stream ----

static struct {
    int state;
    u32 rate, channels, period, periods, buffer;
    u32 start_threshold;
    u32 appl, hw;
    u32 writes;
} pcm;

static void consume(void)
{
    if (pcm.state != PCM_STATE_RUNNING && pcm.state != PCM_STATE_DRAINING)
        return;
    pcm.hw += pcm.period;
    if (pcm.hw >= pcm.appl) {
        pcm.hw = pcm.appl;
        if (pcm.state == PCM_STATE_DRAINING)
            pcm.state = PCM_STATE_SETUP;
    }
}

static int iv_fixed(struct k_hw_params *p, int param) { return hw_iv(p, param)->min == hw_iv(p, param)->max; }

static void iv_put(struct k_hw_params *p, int param, u32 lo, u32 hi)
{
    struct k_interval *iv = hw_iv(p, param);
    iv->min = lo;
    iv->max = hi;
    iv->flags = IV_INTEGER;
}

static long pcm_ioctl(u32 req, void *arg)
{
    int norate = !strcmp(mode(), "norate");
    if (req == PCM_IOCTL_PVERSION) {
        *(int *)arg = 0x2000a;
        return 0;
    }
    if (req == PCM_IOCTL_INFO) {
        struct k_pcm_info *pi = arg;
        memset(pi, 0, sizeof(*pi));
        strcpy((char *)pi->id, "MultiMedia1");
        strcpy((char *)pi->name, "fake playback");
        pi->subdevices_count = 1;
        return 0;
    }
    if (req == PCM_IOCTL_HW_REFINE || req == PCM_IOCTL_HW_PARAMS) {
        struct k_hw_params *p = arg;
        u32 rmin = norate ? 8000 : 8000, rmax = norate ? 8000 : 48000;
        if (!(p->masks[HW_ACCESS].bits[0] & (1u << PCM_ACCESS_RW_INTERLEAVED)) ||
            !(p->masks[HW_FORMAT].bits[0] & (1u << PCM_FORMAT_S16_LE)))
            return -EINVAL;
        struct k_interval *r = hw_iv(p, HW_RATE), *c = hw_iv(p, HW_CHANNELS);
        if (r->max < rmin || r->min > rmax || c->max < 1 || c->min > 2)
            return -EINVAL;
        if (req == PCM_IOCTL_HW_REFINE) {
            iv_put(p, HW_RATE, r->min > rmin ? r->min : rmin, r->max < rmax ? r->max : rmax);
            iv_put(p, HW_CHANNELS, c->min > 1 ? c->min : 1, c->max < 2 ? c->max : 2);
            iv_put(p, HW_PERIOD_SIZE, 64, 8192);
            iv_put(p, HW_PERIODS, 2, 8);
            iv_put(p, HW_BUFFER_SIZE, 128, 65536);
            p->masks[HW_ACCESS].bits[0] &= 1u << PCM_ACCESS_RW_INTERLEAVED;
            p->masks[HW_FORMAT].bits[0] &= 1u << PCM_FORMAT_S16_LE;
            flog("HW_REFINE rate=%ld..%ld", (long)r->min, (long)r->max, 0);
            return 0;
        }
        if (!iv_fixed(p, HW_RATE) || !iv_fixed(p, HW_CHANNELS))
            return -EINVAL;
        int fixed = iv_fixed(p, HW_PERIOD_SIZE) || iv_fixed(p, HW_PERIODS);
        if (fixed && !strcmp(mode(), "nofixed")) {
            flog("HW_PARAMS period=%ld periods=%ld", (long)hw_iv(p, HW_PERIOD_SIZE)->min, (long)hw_iv(p, HW_PERIODS)->min, -EINVAL);
            return -EINVAL;
        }
        pcm.rate = r->min;
        pcm.channels = c->min;
        pcm.period = iv_fixed(p, HW_PERIOD_SIZE) ? hw_iv(p, HW_PERIOD_SIZE)->min : 480;
        pcm.periods = iv_fixed(p, HW_PERIODS) ? hw_iv(p, HW_PERIODS)->min : 4;
        pcm.buffer = pcm.period * pcm.periods;
        iv_put(p, HW_PERIOD_SIZE, pcm.period, pcm.period);
        iv_put(p, HW_PERIODS, pcm.periods, pcm.periods);
        iv_put(p, HW_BUFFER_SIZE, pcm.buffer, pcm.buffer);
        iv_put(p, HW_SAMPLE_BITS, 16, 16);
        iv_put(p, HW_FRAME_BITS, 16 * pcm.channels, 16 * pcm.channels);
        p->masks[HW_ACCESS].bits[0] = 1u << PCM_ACCESS_RW_INTERLEAVED;
        p->masks[HW_FORMAT].bits[0] = 1u << PCM_FORMAT_S16_LE;
        p->info = 0x101; // MMAP | INTERLEAVED
        p->msbits = 16;
        p->rate_num = pcm.rate;
        p->rate_den = 1;
        pcm.state = PCM_STATE_SETUP;
        flog("HW_PARAMS period=%ld periods=%ld", (long)pcm.period, (long)pcm.periods, 0);
        return 0;
    }
    if (req == PCM_IOCTL_SW_PARAMS) {
        struct k_sw_params *sw = arg;
        if (pcm.state != PCM_STATE_SETUP || !sw->avail_min)
            return -EBADFD;
        pcm.start_threshold = (u32)sw->start_threshold;
        sw->boundary = (unsigned long)pcm.buffer << 16;
        flog("SW_PARAMS start=%ld stop=%ld", (long)sw->start_threshold, (long)sw->stop_threshold, 0);
        return 0;
    }
    if (req == PCM_IOCTL_PREPARE) {
        if (pcm.state < PCM_STATE_SETUP)
            return -EBADFD;
        pcm.state = PCM_STATE_PREPARED;
        pcm.appl = pcm.hw = 0;
        flog("PREPARE rate=%ld channels=%ld", (long)pcm.rate, (long)pcm.channels, 0);
        return 0;
    }
    if (req == PCM_IOCTL_WRITEI_FRAMES) {
        struct k_xferi *x = arg;
        if (pcm.state == PCM_STATE_XRUN)
            return -EPIPE;
        if (pcm.state != PCM_STATE_PREPARED && pcm.state != PCM_STATE_RUNNING)
            return -EBADFD;
        if (!strcmp(mode(), "stall") || ++pcm.writes % 3 == 0)
            return -EAGAIN;
        if (!strcmp(mode(), "underrun") && pcm.appl >= 2000) {
            pcm.state = PCM_STATE_XRUN;
            return -EPIPE;
        }
        u32 room = pcm.buffer - (pcm.appl - pcm.hw);
        u32 n = (u32)x->frames;
        if (n > room)
            n = room;
        if (n > 700)
            n = 700;
        if (!n)
            return -EAGAIN;
        const char *path = getenv("FAKE_ALSA_PCM");
        if (path) {
            FILE *f = fopen(path, "ab");
            if (f) {
                fwrite(x->buf, 2u * pcm.channels, n, f);
                fclose(f);
            }
        }
        pcm.appl += n;
        x->result = (long)n;
        if (pcm.state == PCM_STATE_PREPARED && pcm.appl - pcm.hw >= pcm.start_threshold)
            pcm.state = PCM_STATE_RUNNING;
        return 0;
    }
    if (req == PCM_IOCTL_DRAIN) {
        if (pcm.state == PCM_STATE_PREPARED || pcm.state == PCM_STATE_RUNNING)
            pcm.state = PCM_STATE_DRAINING;
        flog("DRAIN appl=%ld hw=%ld", (long)pcm.appl, (long)pcm.hw, -EAGAIN);
        return -EAGAIN;
    }
    if (req == PCM_IOCTL_DROP) {
        pcm.state = PCM_STATE_SETUP;
        flog("DROP appl=%ld hw=%ld", (long)pcm.appl, (long)pcm.hw, 0);
        return 0;
    }
    if (req == PCM_IOCTL_STATUS) {
        struct k_pcm_status *st = arg;
        consume();
        memset(st, 0, sizeof(*st));
        st->state = pcm.state;
        st->appl_ptr = pcm.appl;
        st->hw_ptr = pcm.hw;
        st->avail = pcm.buffer - (pcm.appl - pcm.hw);
        st->delay = (long)(pcm.appl - pcm.hw);
        return 0;
    }
    return -ENOTTY;
}

static long fake_open(const char *path, int flags)
{
    (void)flags;
    if (!strcmp(path, "/fake-snd/controlC0"))
        return FD_CTL;
    if (!strcmp(path, "/fake-snd/pcmC0D0p")) {
        if (!(flags & O_NONBLOCK))
            return -EINVAL; // the program must never block in open
        if (!strcmp(mode(), "busy"))
            return -EBUSY;
        memset(&pcm, 0, sizeof(pcm));
        return FD_PCM;
    }
    return -ENOENT;
}

static long fake_close(long fd) { return fd == FD_CTL || fd == FD_PCM ? 0 : -EBADF; }

static long fake_ioctl(long fd, u32 request, void *arg)
{
    if (fd == FD_CTL)
        return ctl_ioctl(request, arg);
    if (fd == FD_PCM)
        return pcm_ioctl(request, arg);
    return -EBADF;
}

static long fake_poll(long fd, u32 ms)
{
    (void)ms;
    if (fd != FD_PCM)
        return -EBADF;
    consume();
    if (!strcmp(mode(), "stall"))
        usleep(2000);
    return 0;
}
