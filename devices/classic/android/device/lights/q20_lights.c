// SPDX-License-Identifier: Apache-2.0
// Copyright The bb2droid Authors

/*
 * BlackBerry Classic (Q20): the lights of the lights HAL. What it does and why: q20_lights.h.
 *
 * The files and the order of the writes for the LED are those of lights.msm8960
 * (hardware/qcom-caf/msm8960/display/liblight), which the kernel driver was written for: lock 1, the three
 * colours, grpfreq and grppwm for a blinking light, blink, lock 0. The driver applies them together at lock 0.
 */
#include <errno.h>
#include <fcntl.h>
#include <pthread.h>
#include <stdio.h>
#include <string.h>
#include <unistd.h>

#include <log/log.h>

#include "q20_lights.h"

/* The host test points this into a scratch folder. */
#ifndef Q20_LEDS_DIR
#define Q20_LEDS_DIR "/sys/class/leds"
#endif

enum { N_BACKLIGHT, N_RED, N_GREEN, N_BLUE, N_LOCK, N_BLINK, N_FREQ, N_PWM, N_COUNT };
static const char *const k_node[N_COUNT] = {
    [N_BACKLIGHT] = Q20_LEDS_DIR "/lcd-backlight/brightness",
    [N_RED] = Q20_LEDS_DIR "/red/brightness",
    [N_GREEN] = Q20_LEDS_DIR "/green/brightness",
    [N_BLUE] = Q20_LEDS_DIR "/blue/brightness",
    [N_LOCK] = Q20_LEDS_DIR "/red/device/lock",
    [N_BLINK] = Q20_LEDS_DIR "/red/device/blink",
    [N_FREQ] = Q20_LEDS_DIR "/red/device/grpfreq",
    [N_PWM] = Q20_LEDS_DIR "/red/device/grppwm",
};

const int q20_lights_types[] = {
    Q20_LIGHT_BACKLIGHT, Q20_LIGHT_BATTERY, Q20_LIGHT_NOTIFICATIONS, Q20_LIGHT_ATTENTION, Q20_LIGHT_INDICATOR,
};
const int q20_lights_count = sizeof(q20_lights_types) / sizeof(q20_lights_types[0]);

/* The lights of the LED, the one shown first when lit. */
static const int k_order[] = {
    Q20_LIGHT_INDICATOR, Q20_LIGHT_NOTIFICATIONS, Q20_LIGHT_ATTENTION, Q20_LIGHT_BATTERY,
};
#define LED_LIGHTS ((int)(sizeof(k_order) / sizeof(k_order[0])))

/* What the LED shows: the colour, and a period of 0 for a steady light. */
struct shown {
    int red, green, blue;
    int freq; /* the period in 50 ms */
    int pwm;  /* the lit part of the period, 1-255 */
};

static pthread_mutex_t g_lock = PTHREAD_MUTEX_INITIALIZER;
static struct q20_light_state g_asked[LED_LIGHTS];
static struct shown g_shown;
static int g_shown_known;
static int g_warned[N_COUNT];

static int write_node(int node, int value)
{
    char text[16];
    int len = snprintf(text, sizeof(text), "%d\n", value);
    int fd = open(k_node[node], O_WRONLY | O_CLOEXEC);
    int err = 0;

    if (fd < 0) {
        err = errno;
    } else {
        if (write(fd, text, (size_t)len) != len)
            err = errno ? errno : EIO;
        close(fd);
    }
    if (err && !g_warned[node]) {
        g_warned[node] = 1;
        ALOGE("%s: %s (logged once)", k_node[node], strerror(err));
    }
    return -err;
}

static int is_lit(const struct q20_light_state *state)
{
    return (state->color & 0x00ffffff) != 0;
}

/* The brightness of a grey or coloured request, as hardware/libhardware/include/hardware/lights.h gives it. */
static int brightness_of(uint32_t color)
{
    return (int)((77 * ((color >> 16) & 0xff) + 150 * ((color >> 8) & 0xff) + 29 * (color & 0xff)) >> 8);
}

static void resolve(struct shown *out)
{
    const struct q20_light_state *state = NULL;
    int i;

    memset(out, 0, sizeof(*out));
    for (i = 0; i < LED_LIGHTS && !state; i++)
        if (is_lit(&g_asked[i]))
            state = &g_asked[i];
    if (!state)
        return;
    out->red = (int)((state->color >> 16) & 0xff);
    out->green = (int)((state->color >> 8) & 0xff);
    out->blue = (int)(state->color & 0xff);
    if (state->flash == Q20_FLASH_TIMED && state->on_ms > 0 && state->off_ms > 0) {
        long long total = (long long)state->on_ms + state->off_ms;
        long long freq = total / 50;
        long long pwm = (long long)state->on_ms * 255 / total;

        if (freq > 1200) /* the driver's limit: 60 s */
            freq = 1200;
        out->freq = (int)freq;
        out->pwm = pwm < 1 ? 1 : (int)pwm;
    }
}

static int show(const struct shown *want)
{
    int blink = want->freq > 0;
    int rc, first;

    first = write_node(N_LOCK, 1);
    rc = write_node(N_RED, want->red);
    if (!first)
        first = rc;
    rc = write_node(N_GREEN, want->green);
    if (!first)
        first = rc;
    rc = write_node(N_BLUE, want->blue);
    if (!first)
        first = rc;
    if (blink) {
        rc = write_node(N_FREQ, want->freq);
        if (!first)
            first = rc;
        rc = write_node(N_PWM, want->pwm);
        if (!first)
            first = rc;
    }
    rc = write_node(N_BLINK, blink);
    if (!first)
        first = rc;
    rc = write_node(N_LOCK, 0);
    if (!first)
        first = rc;
    return first;
}

int q20_lights_set(int type, const struct q20_light_state *state)
{
    struct shown want;
    int rc = 0;
    int i, slot = -1;

    if (!state)
        return -EINVAL;
    pthread_mutex_lock(&g_lock);
    if (type == Q20_LIGHT_BACKLIGHT) {
        rc = write_node(N_BACKLIGHT, brightness_of(state->color));
        pthread_mutex_unlock(&g_lock);
        return rc;
    }
    for (i = 0; i < LED_LIGHTS; i++)
        if (k_order[i] == type)
            slot = i;
    if (slot < 0) {
        pthread_mutex_unlock(&g_lock);
        return -EINVAL;
    }
    g_asked[slot] = *state;
    resolve(&want);
    if (!g_shown_known || memcmp(&want, &g_shown, sizeof(want)) != 0) {
        rc = show(&want);
        g_shown = want;
        g_shown_known = rc == 0;
    }
    pthread_mutex_unlock(&g_lock);
    return rc;
}
