// SPDX-License-Identifier: Apache-2.0
// Copyright The bb2droid Authors

/*
 * BlackBerry Classic (Q20): what the lights HAL does with a request, without the binder part (Lights.cpp).
 *
 * Two pieces of hardware:
 *   the screen's backlight   /sys/class/leds/lcd-backlight/brightness, 0-255 (kernel q20_bl=on)
 *   the LED above the screen /sys/class/leds/{red,green,blue}/brightness, 0-255 each, and on their parent device
 *                            (/sys/class/leds/red/device/) lock, blink, grpfreq (the period in 50 ms) and grppwm
 *                            (the lit part of the period, 0-255); kernel q20_led=on, board-q20-led.c
 *
 * Four lights share the one LED. The one that is lit and comes first in this list is shown, and when it goes
 * dark the next one that is lit returns:
 *   1. Q20_LIGHT_INDICATOR      camera or microphone in use (the key-settings app asks for it through
 *                               android.hardware.lights.LightsManager; LightType MICROPHONE, the only type of
 *                               12L that the framework hands to an app)
 *   2. Q20_LIGHT_NOTIFICATIONS  the notification light
 *   3. Q20_LIGHT_ATTENTION
 *   4. Q20_LIGHT_BATTERY        charging and low battery
 * A light blinks when its state is Q20_FLASH_TIMED with both times above 0 and the period at least 50 ms;
 * otherwise it is steady. The LED is written only when what it shows changes, so a request for a light that is
 * not the one shown does not restart the blinking of the one that is.
 *
 * A node that is missing (a kernel without q20_led=on or q20_bl=on) makes the write fail: it is logged once per
 * node, and the request is tried again in full with the next change.
 */
#pragma once

#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

/* The numbers of android.hardware.light.LightType, which are also the light ids this HAL reports. */
enum {
    Q20_LIGHT_BACKLIGHT = 0,
    Q20_LIGHT_BATTERY = 3,
    Q20_LIGHT_NOTIFICATIONS = 4,
    Q20_LIGHT_ATTENTION = 5,
    Q20_LIGHT_INDICATOR = 8,
};

/* The numbers of android.hardware.light.FlashMode. */
enum { Q20_FLASH_NONE = 0, Q20_FLASH_TIMED = 1, Q20_FLASH_HARDWARE = 2 };

struct q20_light_state {
    uint32_t color; /* ARGB; the high byte is ignored */
    int flash;      /* Q20_FLASH_* */
    int on_ms;
    int off_ms;
};

/* The lights this HAL has, as Q20_LIGHT_* numbers. */
extern const int q20_lights_types[];
extern const int q20_lights_count;

/*
 * Takes the new state of one light. Returns 0, -EINVAL for a light this HAL does not have, or the negative
 * errno of a write that failed.
 */
int q20_lights_set(int type, const struct q20_light_state *state);

#ifdef __cplusplus
}
#endif
