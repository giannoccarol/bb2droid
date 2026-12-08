// SPDX-License-Identifier: Apache-2.0
// Copyright The bb2droid Authors

/*
 * BlackBerry Classic (Q20) — hard-iron calibration of the magnetometer for sensors.q20
 *
 * The kernel (q20-mag, AMI306) applies only the factory OTP offsets. The phone's own static field (speaker, screws,
 * battery) is removed here.
 * Method: collect the minimum and maximum of each axis and use the midpoint as the offset (running min/max). When
 * the three radii are close to each other and within the strength of the Earth's field (about 25–65 µT) the
 * accuracy goes up. No soft-iron correction and no sphere fit (assumed to be enough for a compass and the heading
 * on a map).
 * All units are µT. Accuracy values are SENSOR_STATUS_UNRELIABLE (0) … SENSOR_STATUS_ACCURACY_HIGH (3).
 * Not thread-safe. The caller (sensors.c) holds the lock.
 */
#pragma once

#include <stdbool.h>

struct magcal {
    float bias[3];       /* offset in use */
    float min[3], max[3];/* envelope collected since the sensor was last switched on */
    float saved[3];      /* offset last written to the file */
    int accuracy;
    bool have_bias;      /* an offset has been obtained at least once (from the file or by calibration) */
    bool dirty;          /* differs from saved by more than 1 µT */
};

void magcal_init(struct magcal *m);
/* Called when the sensor is switched on. Only the envelope starts again; offset and accuracy stay. */
void magcal_start(struct magcal *m);
void magcal_update(struct magcal *m, const float raw[3]);
/* 0 or -errno. The accuracy read is capped at MEDIUM (until it is confirmed again). */
int magcal_load(struct magcal *m, const char *path);
/* Writes only when dirty. Writes a temporary file and renames it. */
int magcal_save(struct magcal *m, const char *path);
