// SPDX-License-Identifier: Apache-2.0
// Copyright The bb2droid Authors

/* BlackBerry Classic (Q20): the small 3A of camera.q20. What it does and why: aaa.h. */
#include <math.h>
#include <string.h>

#include "aaa.h"

/* Mean luma the AE aims for, as a share of the raw range (linear): middle grey lands near sRGB 115. */
#define AE_TARGET 0.15
/* |log2(target / measured)| below this counts as converged (about 12 %). */
#define AE_TOLERANCE 0.17
/* Share of the ratio applied per step (log space), when the error is small. */
#define AE_DAMPING 0.75
/* Longest exposure before the gain is raised: 1/30 s, against camera shake and for a smooth preview. */
#define AE_FAST_EXPOSURE_NS 33333333LL
/* The one of a sensor that gives two frames per 1/30 s: longer ones would leave less than 30 frames, so the
 * exposure goes from here straight to 1/30 s, once there is light enough for that at 1x. */
#define AE_HALF_EXPOSURE_NS 16666667LL
/* Next step in the dark, then what the frame-rate range allows. */
#define AE_SLOW_EXPOSURE_NS 50000000LL
/* Gains above which each of the two goes longer: the preview would rather be smooth, a still clean. */
#define AE_FAST_GAIN_PREVIEW 8.0
#define AE_SLOW_GAIN_PREVIEW 16.0
#define AE_FAST_GAIN_STILL 4.0
#define AE_SLOW_GAIN_STILL 12.0
/* Precapture gives up after this many frames and reports what it has. */
#define AE_PRECAPTURE_MAX 30
/* Frames a precapture with the flash runs at least: one to light the LED, the exposure latency, two to settle. */
#define AE_PRECAPTURE_FLASH_MIN 6

static double clampd(double v, double lo, double hi)
{
    return v < lo ? lo : v > hi ? hi : v;
}

/* Lamps flicker at twice the mains frequency. */
static int64_t flicker_period_ns(int antibanding, int mains_hz)
{
    if (antibanding == Q20_ANTIBANDING_AUTO)
        antibanding = mains_hz == 60 ? Q20_ANTIBANDING_60HZ : Q20_ANTIBANDING_50HZ;
    switch (antibanding) {
    case Q20_ANTIBANDING_50HZ:
        return 10000000LL;
    case Q20_ANTIBANDING_60HZ:
        return 8333333LL;
    default:
        return 0;
    }
}

int q20_mains_hz(const char *tz)
{
    /* 60 Hz: the Americas but for these places, and the places of the second list. Not in it: Pacific/Midway, where
     * nobody lives. It is the first zone of Android's list, and a phone that was never told its zone can have it. */
    static const char *const americas_50[] = {
        "Argentina/", "Asuncion", "Barbados", "Buenos_Aires", "Catamarca", "Cayenne", "Cordoba", "Coyhaique",
        "Curacao", "Danmarkshavn", "Dominica", "Godthab", "Grenada", "Guadeloupe", "Jamaica", "Jujuy", "Kralendijk",
        "La_Paz", "Martinique", "Mendoza", "Miquelon", "Montevideo", "Nuuk", "Punta_Arenas", "Rosario", "Santiago",
        "Scoresbysund", "St_Lucia", "St_Vincent",
    };
    static const char *const others_60[] = {
        "Asia/Manila", "Asia/Riyadh", "Asia/Seoul", "Asia/Taipei", "Canada/", "Pacific/Chuuk", "Pacific/Guam",
        "Pacific/Honolulu", "Pacific/Johnston", "Pacific/Kosrae", "Pacific/Kwajalein", "Pacific/Majuro",
        "Pacific/Pago_Pago", "Pacific/Palau", "Pacific/Pohnpei", "Pacific/Saipan", "Pacific/Truk", "Pacific/Wake",
        "Pacific/Yap", "US/",
    };
    unsigned i;

    if (tz == NULL)
        return 50;
    if (strncmp(tz, "America/", 8) == 0) {
        for (i = 0; i < sizeof(americas_50) / sizeof(americas_50[0]); i++)
            if (strncmp(tz + 8, americas_50[i], strlen(americas_50[i])) == 0)
                return 50;
        return 60;
    }
    for (i = 0; i < sizeof(others_60) / sizeof(others_60[0]); i++)
        if (strncmp(tz, others_60[i], strlen(others_60[i])) == 0)
            return 60;
    return 50;
}

/* Longest frame time the request's frame-rate range allows, within what the sensor can do. */
static int64_t frame_cap_ns(const struct q20_ctl *ctl, const struct q20_exposure_limits *lim)
{
    int64_t cap = lim->frame_ns;

    if (ctl != NULL && ctl->fps_min > 0) {
        int64_t want = 1000000000LL / ctl->fps_min;
        if (want > cap)
            cap = want;
    }
    if (cap > lim->frame_max_ns)
        cap = lim->frame_max_ns > lim->frame_ns ? lim->frame_max_ns : lim->frame_ns;
    return cap;
}

/* Exposure time limit for a frame time: the sensor keeps the same margin below the frame time. */
static int64_t exposure_cap_ns(const struct q20_exposure_limits *lim, int64_t frame_ns)
{
    int64_t margin = lim->frame_ns - lim->exp_max_ns;
    int64_t cap = frame_ns - (margin > 0 ? margin : 0);

    return cap > lim->exp_min_ns ? cap : lim->exp_min_ns;
}

static void split_gain(double gain, const struct q20_exposure_limits *lim, struct q20_exposure *e)
{
    double again = clampd(gain, lim->again_min, lim->again_max);
    double dgain = clampd(gain / again, 1.0, lim->dgain_max > 1.0f ? lim->dgain_max : 1.0);

    e->again = (float)again;
    e->dgain = (float)dgain;
}

int64_t q20_ae_frame_ns(const struct q20_exposure_limits *lim, int64_t exp_ns)
{
    int64_t margin = lim->frame_ns - lim->exp_max_ns;
    int64_t frame = exp_ns + (margin > 0 ? margin : 0);

    return frame > lim->frame_ns ? frame : lim->frame_ns;
}

/* The longest whole number of flicker periods in an exposure time (the time itself below one period). */
static double whole_periods(double exp, int64_t period, const struct q20_exposure_limits *lim)
{
    double whole;

    if (period <= 0 || exp < (double)period)
        return exp;
    whole = floor(exp / (double)period) * (double)period;
    return whole >= (double)lim->exp_min_ns ? whole : exp;
}

/* Total exposure (ns x gain) into exposure time and gains. */
static void split(double total, const struct q20_ctl *ctl, const struct q20_exposure_limits *lim,
                  struct q20_exposure *e)
{
    int64_t frame_cap = frame_cap_ns(ctl, lim);
    double cap = (double)exposure_cap_ns(lim, frame_cap);
    double fast = cap < (double)AE_FAST_EXPOSURE_NS ? cap : (double)AE_FAST_EXPOSURE_NS;
    double slow = cap < (double)AE_SLOW_EXPOSURE_NS ? cap : (double)AE_SLOW_EXPOSURE_NS;
    double half = fast < (double)AE_HALF_EXPOSURE_NS ? fast : (double)AE_HALF_EXPOSURE_NS;
    int64_t period = flicker_period_ns(ctl ? ctl->antibanding : Q20_ANTIBANDING_AUTO, lim->mains_hz);
    int still = ctl != NULL && ctl->intent == Q20_INTENT_STILL_CAPTURE;
    double fast_gain = still ? AE_FAST_GAIN_STILL : AE_FAST_GAIN_PREVIEW;
    double slow_gain = still ? AE_SLOW_GAIN_STILL : AE_SLOW_GAIN_PREVIEW;
    double exp;

    /* What fits in the mode's own frame needs no longer one. */
    if ((double)lim->exp_max_ns > half)
        half = (double)lim->exp_max_ns < fast ? (double)lim->exp_max_ns : fast;
    fast = whole_periods(fast, period, lim);
    half = whole_periods(half, period, lim);
    if (total < fast) {
        exp = total < half ? whole_periods(total, period, lim) : half;
    } else if (total <= fast * fast_gain || slow <= fast) {
        exp = fast;
    } else {
        /* Dark: a longer exposure (fewer frames per second, within the range) before more gain. */
        exp = clampd(total / fast_gain, fast, slow);
        if (total > slow * slow_gain && cap > slow)
            exp = clampd(total / slow_gain, slow, cap);
        exp = whole_periods(exp, period, lim);
    }
    if (exp < (double)lim->exp_min_ns)
        exp = (double)lim->exp_min_ns;
    e->exp_ns = (int64_t)exp;
    split_gain(total / exp, lim, e);
    e->frame_ns = q20_ae_frame_ns(lim, e->exp_ns);
    if (e->frame_ns > frame_cap)
        e->frame_ns = frame_cap;
}

static double total_of(const struct q20_exposure *e)
{
    return (double)e->exp_ns * e->again * e->dgain;
}

void q20_ae_init(struct q20_ae *ae, const struct q20_exposure_limits *lim)
{
    struct q20_ctl ctl;

    memset(ae, 0, sizeof(*ae));
    memset(&ctl, 0, sizeof(ctl));
    ctl.antibanding = Q20_ANTIBANDING_AUTO;
    /* Indoors-ish start: 1/30 s at 2x. */
    split(AE_FAST_EXPOSURE_NS * 2.0, &ctl, lim, &ae->want);
    ae->state = Q20_AE_STATE_INACTIVE;
    ae->last_ratio = 1.0;
}

void q20_ae_resplit(struct q20_ae *ae, const struct q20_ctl *ctl, const struct q20_exposure_limits *lim)
{
    double total = total_of(&ae->want);

    split(total > 0.0 ? total : AE_FAST_EXPOSURE_NS, ctl, lim, &ae->want);
}

int32_t q20_ae_iso(const struct q20_exposure *e)
{
    return (int32_t)lrint(100.0 * e->again * e->dgain);
}

void q20_ae_manual(const struct q20_ctl *ctl, const struct q20_exposure_limits *lim, struct q20_exposure *out)
{
    int64_t frame_cap = lim->frame_max_ns > lim->frame_ns ? lim->frame_max_ns : lim->frame_ns;
    int64_t exp = ctl->exposure_ns > 0 ? ctl->exposure_ns : AE_FAST_EXPOSURE_NS;
    int64_t cap = exposure_cap_ns(lim, frame_cap);

    if (exp < lim->exp_min_ns)
        exp = lim->exp_min_ns;
    if (exp > cap)
        exp = cap;
    out->exp_ns = exp;
    split_gain(ctl->iso > 0 ? ctl->iso / 100.0 : 1.0, lim, out);
    out->frame_ns = q20_ae_frame_ns(lim, exp);
}

void q20_ae_frame(struct q20_ae *ae, const struct q20_ctl *ctl, const struct q20_exposure_limits *lim,
                  const struct q20_exposure *got, const struct q20_stats *st, int range, int has_flash)
{
    double target, measured, ratio, err, total, max_total, min_total;
    int arrived, converged;
    int flash_mode = ctl->ae_mode == Q20_AE_ON_ALWAYS_FLASH || ctl->ae_mode == Q20_AE_ON_AUTO_FLASH ||
                     ctl->ae_mode == Q20_AE_ON_AUTO_FLASH_REDEYE;

    if (ctl->mode == Q20_MODE_OFF || ctl->ae_mode == Q20_AE_OFF) {
        q20_ae_manual(ctl, lim, &ae->want);
        ae->state = Q20_AE_STATE_INACTIVE;
        ae->precapture = 0;
        ae->flash_wanted = 0;
        ae->converged_frames = 0;
        return;
    }
    if (ctl->ae_trigger == Q20_TRIGGER_CANCEL) {
        ae->precapture = 0;
        ae->flash_wanted = 0;
    } else if (ctl->ae_trigger == Q20_TRIGGER_START && !ctl->ae_lock) {
        ae->precapture = 1;
        ae->converged_frames = 0;
        ae->flash_wanted = has_flash && flash_mode &&
                           (ctl->ae_mode == Q20_AE_ON_ALWAYS_FLASH || ae->dark);
    }
    if (ctl->ae_lock) {
        ae->state = Q20_AE_STATE_LOCKED;
        ae->precapture = 0;
        return;
    }

    if (range < 16)
        range = 16;
    target = AE_TARGET * range * pow(2.0, (double)ctl->ae_comp / Q20_EV_STEP_DEN);
    if (st->clipped > 0.05)
        target *= 0.85;
    measured = st->luma > 0.5 ? st->luma : 0.5;
    ratio = target / measured;
    err = log2(ratio);
    ae->last_ratio = ratio;
    converged = fabs(err) < AE_TOLERANCE;

    /* The frame shows the last step once its exposure time and analogue gain match (the digital gain is
     * applied here, not in the sensor, so it always matches). */
    arrived = fabs((double)got->exp_ns - (double)ae->want.exp_ns) <= 0.03 * (double)ae->want.exp_ns + 20000.0 &&
              fabs(got->again - ae->want.again) <= 0.03f * ae->want.again;

    {
        struct q20_exposure lo, hi;
        lo.exp_ns = lim->exp_min_ns;
        lo.again = lim->again_min > 0.0f ? lim->again_min : 1.0f;
        lo.dgain = 1.0f;
        min_total = total_of(&lo);
        /* What split() can reach: the longest exposure of whole flicker periods, not the longest one. */
        split(1e15, ctl, lim, &hi);
        max_total = total_of(&hi);
    }
    total = total_of(got);
    if (arrived && !converged) {
        double step = clampd(ratio, 1.0 / 8.0, 8.0);
        if (fabs(err) < 2.0)
            step = pow(step, AE_DAMPING);
        split(clampd(total * step, min_total, max_total), ctl, lim, &ae->want);
    }
    ae->dark = total >= max_total * 0.97 && ratio > 1.4;
    ae->converged_frames = converged ? ae->converged_frames + 1 : 0;
    /* At a limit and still off target: nothing more can be done, report converged. */
    if (!converged && arrived && ((total >= max_total * 0.97 && ratio > 1.0) || (total <= min_total * 1.03 && ratio < 1.0)))
        converged = 1;

    if (ae->precapture) {
        /* At least the trigger frame and the next one in PRECAPTURE; with the flash lit, enough frames for the
         * LED to come on and its exposure change to reach the sensor. */
        int min_frames = ae->flash_wanted ? AE_PRECAPTURE_FLASH_MIN : 2;
        ae->precapture++;
        if ((converged && arrived && ae->precapture > min_frames) || ae->precapture > AE_PRECAPTURE_MAX) {
            ae->precapture = 0;
            ae->state = (!ae->flash_wanted && ae->dark && flash_mode && has_flash &&
                         ctl->ae_mode != Q20_AE_ON_ALWAYS_FLASH) ? Q20_AE_STATE_FLASH_REQUIRED
                                                                 : Q20_AE_STATE_CONVERGED;
        } else {
            ae->state = Q20_AE_STATE_PRECAPTURE;
        }
        return;
    }
    if (converged)
        ae->state = (ae->dark && has_flash && (ctl->ae_mode == Q20_AE_ON_AUTO_FLASH ||
                                               ctl->ae_mode == Q20_AE_ON_AUTO_FLASH_REDEYE))
                        ? Q20_AE_STATE_FLASH_REQUIRED : Q20_AE_STATE_CONVERGED;
    else
        ae->state = Q20_AE_STATE_SEARCHING;
}

/* ------------------------------------------------------------------ AWB */

/* R and B gains for the presets (G = 1). Typical for small Bayer sensors; no calibration exists. */
static void preset_gains(int mode, float g[3])
{
    float r = 1.9f, b = 1.6f;

    switch (mode) {
    case Q20_AWB_INCANDESCENT: r = 1.25f; b = 2.6f; break;
    case Q20_AWB_FLUORESCENT: r = 1.6f; b = 2.15f; break;
    case Q20_AWB_WARM_FLUORESCENT: r = 1.4f; b = 2.35f; break;
    case Q20_AWB_DAYLIGHT: r = 1.9f; b = 1.55f; break;
    case Q20_AWB_CLOUDY_DAYLIGHT: r = 2.05f; b = 1.4f; break;
    case Q20_AWB_TWILIGHT: r = 1.5f; b = 2.0f; break;
    case Q20_AWB_SHADE: r = 2.2f; b = 1.3f; break;
    default: break;
    }
    g[0] = r;
    g[1] = 1.0f;
    g[2] = b;
}

void q20_awb_init(struct q20_awb *awb)
{
    memset(awb, 0, sizeof(*awb));
    preset_gains(Q20_AWB_DAYLIGHT, awb->gain);
    awb->state = Q20_AWB_STATE_INACTIVE;
    awb->mode = Q20_AWB_AUTO;
}

void q20_awb_frame(struct q20_awb *awb, const struct q20_ctl *ctl, const struct q20_stats *st)
{
    double tr, tb, nr, nb;

    if (ctl->awb_mode != awb->mode) {
        awb->mode = ctl->awb_mode;
        awb->state = Q20_AWB_STATE_INACTIVE;
    }
    if (ctl->mode == Q20_MODE_OFF || ctl->awb_mode == Q20_AWB_OFF) {
        awb->state = Q20_AWB_STATE_INACTIVE;
        return;
    }
    if (ctl->awb_mode != Q20_AWB_AUTO) {
        preset_gains(ctl->awb_mode, awb->gain);
        awb->state = Q20_AWB_STATE_INACTIVE;
        return;
    }
    if (ctl->awb_lock) {
        awb->state = Q20_AWB_STATE_LOCKED;
        return;
    }
    /* Grey world: the means of the cells that are neither clipped nor near black. Too little light: keep. */
    if (st->mean[0] < 4.0 || st->mean[1] < 4.0 || st->mean[2] < 4.0) {
        if (awb->state == Q20_AWB_STATE_INACTIVE || awb->state == Q20_AWB_STATE_LOCKED)
            awb->state = Q20_AWB_STATE_SEARCHING;
        return;
    }
    tr = clampd(st->mean[1] / st->mean[0], 0.6, 4.0);
    tb = clampd(st->mean[1] / st->mean[2], 0.6, 4.0);
    /* 30 % of the way per frame, in log space. */
    nr = exp(log(awb->gain[0]) + 0.3 * (log(tr) - log(awb->gain[0])));
    nb = exp(log(awb->gain[2]) + 0.3 * (log(tb) - log(awb->gain[2])));
    awb->gain[0] = (float)nr;
    awb->gain[1] = 1.0f;
    awb->gain[2] = (float)nb;
    awb->state = fabs(tr / nr - 1.0) < 0.03 && fabs(tb / nb - 1.0) < 0.03 ? Q20_AWB_STATE_CONVERGED
                                                                           : Q20_AWB_STATE_SEARCHING;
}

/* ------------------------------------------------------------------ AF */

#define AF_COARSE 9
#define AF_FINE 5
#define AF_MAX_FRAMES 60
/* The best contrast must beat the worst by this factor, else the scene has nothing to focus on. */
#define AF_MIN_GAIN 1.12

void q20_af_init(struct q20_af *af, int fixed, int min, int max, int hyperfocal)
{
    memset(af, 0, sizeof(*af));
    af->fixed = fixed || max <= min;
    af->min = min;
    af->max = max > min ? max : min;
    af->hyperfocal = hyperfocal < af->min ? af->min : hyperfocal > af->max ? af->max : hyperfocal;
    af->pos = af->hyperfocal;
    af->state = Q20_AF_STATE_INACTIVE;
    af->mode = -1;
    af->settle = 2;
    af->moved = 100;
}

static void move_to(struct q20_af *af, int pos)
{
    pos = pos < af->min ? af->min : pos > af->max ? af->max : pos;
    if (pos != af->pos) {
        af->pos = pos;
        af->moved = 0;
    }
}

static void sweep_start(struct q20_af *af)
{
    int k;

    af->sweeping = 1;
    af->n = AF_COARSE;
    for (k = 0; k < AF_COARSE; k++)
        af->positions[k] = af->min + (int)((long)(af->max - af->min) * k / (AF_COARSE - 1));
    af->i = 0;
    af->best = -1.0;
    af->worst = 1e30;
    af->best_pos = af->hyperfocal;
    af->frames = 0;
    move_to(af, af->positions[0]);
    af->moved = 0;
}

/* One frame of a sweep. Returns 0 while running, 1 when focused, -1 when nothing was found. */
static int sweep_frame(struct q20_af *af, double contrast)
{
    int k;

    af->frames++;
    if (af->frames > AF_MAX_FRAMES) {
        af->sweeping = 0;
        return af->best > 0.0 && af->best > af->worst * AF_MIN_GAIN ? (move_to(af, af->best_pos), 1)
                                                                     : (move_to(af, af->hyperfocal), -1);
    }
    if (af->moved < af->settle)
        return 0;
    af->values[af->i] = contrast;
    if (contrast > af->best) {
        af->best = contrast;
        af->best_pos = af->positions[af->i];
    }
    if (contrast < af->worst)
        af->worst = contrast;
    af->i++;
    if (af->i < af->n) {
        move_to(af, af->positions[af->i]);
        af->moved = 0;
        return 0;
    }
    if (af->sweeping == 1) {
        int step = (af->max - af->min) / (AF_COARSE - 1);
        int centre = af->best_pos;
        af->sweeping = 2;
        af->n = AF_FINE;
        for (k = 0; k < AF_FINE; k++)
            af->positions[k] = centre + (k - AF_FINE / 2) * step / 3;
        for (k = 0; k < AF_FINE; k++)
            af->positions[k] = af->positions[k] < af->min ? af->min : af->positions[k] > af->max ? af->max
                                                                                                 : af->positions[k];
        af->i = 0;
        move_to(af, af->positions[0]);
        af->moved = 0;
        return 0;
    }
    af->sweeping = 0;
    if (af->best > 0.0 && af->best > af->worst * AF_MIN_GAIN) {
        move_to(af, af->best_pos);
        return 1;
    }
    move_to(af, af->hyperfocal);
    return -1;
}

void q20_af_frame(struct q20_af *af, const struct q20_ctl *ctl, const struct q20_stats *st, float min_focus)
{
    int mode = ctl->mode == Q20_MODE_OFF ? Q20_AF_OFF : ctl->af_mode;
    int done;

    if (af->moved < 1000)
        af->moved++;
    if (af->fixed) {
        af->mode = mode;
        af->state = Q20_AF_STATE_INACTIVE;
        return;
    }
    if (mode != af->mode) {
        af->mode = mode;
        af->sweeping = 0;
        af->state = Q20_AF_STATE_INACTIVE;
    }
    switch (mode) {
    case Q20_AF_OFF:
    case Q20_AF_EDOF: {
        double d = min_focus > 0.0f ? clampd(ctl->focus_diopters / min_focus, 0.0, 1.0) : 0.0;
        move_to(af, af->min + (int)lrint(d * (af->max - af->min)));
        af->state = Q20_AF_STATE_INACTIVE;
        return;
    }
    case Q20_AF_AUTO:
    case Q20_AF_MACRO:
        if (ctl->af_trigger == Q20_TRIGGER_CANCEL) {
            af->sweeping = 0;
            af->state = Q20_AF_STATE_INACTIVE;
        } else if (ctl->af_trigger == Q20_TRIGGER_START) {
            sweep_start(af);
            af->state = Q20_AF_STATE_ACTIVE_SCAN;
            return;
        }
        if (af->sweeping) {
            done = sweep_frame(af, st->contrast);
            if (done)
                af->state = done > 0 ? Q20_AF_STATE_FOCUSED_LOCKED : Q20_AF_STATE_NOT_FOCUSED_LOCKED;
        }
        return;
    case Q20_AF_CONTINUOUS_VIDEO:
        if (ctl->af_trigger == Q20_TRIGGER_START) {
            af->state = Q20_AF_STATE_FOCUSED_LOCKED;
            return;
        }
        if (ctl->af_trigger == Q20_TRIGGER_CANCEL || (af->state != Q20_AF_STATE_FOCUSED_LOCKED &&
                                                       af->state != Q20_AF_STATE_NOT_FOCUSED_LOCKED)) {
            move_to(af, af->hyperfocal);
            af->state = Q20_AF_STATE_PASSIVE_FOCUSED;
        }
        return;
    case Q20_AF_CONTINUOUS_PICTURE:
    default:
        if (ctl->af_trigger == Q20_TRIGGER_CANCEL) {
            af->sweeping = 0;
            move_to(af, af->hyperfocal);
            af->state = Q20_AF_STATE_PASSIVE_FOCUSED;
            return;
        }
        if (ctl->af_trigger == Q20_TRIGGER_START) {
            sweep_start(af);
            af->state = Q20_AF_STATE_PASSIVE_SCAN;
            return;
        }
        if (af->sweeping) {
            done = sweep_frame(af, st->contrast);
            if (done)
                af->state = done > 0 ? Q20_AF_STATE_FOCUSED_LOCKED : Q20_AF_STATE_NOT_FOCUSED_LOCKED;
            return;
        }
        if (af->state != Q20_AF_STATE_FOCUSED_LOCKED && af->state != Q20_AF_STATE_NOT_FOCUSED_LOCKED) {
            move_to(af, af->hyperfocal);
            af->state = Q20_AF_STATE_PASSIVE_FOCUSED;
        }
        return;
    }
}

int q20_af_lens_state(const struct q20_af *af)
{
    return !af->fixed && af->moved < af->settle ? Q20_LENS_MOVING : Q20_LENS_STATIONARY;
}

float q20_af_diopters(const struct q20_af *af, float min_focus)
{
    if (af->fixed || af->max <= af->min)
        return 0.0f;
    return (float)(min_focus * (double)(af->pos - af->min) / (af->max - af->min));
}
