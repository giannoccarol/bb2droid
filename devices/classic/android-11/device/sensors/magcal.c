// SPDX-License-Identifier: Apache-2.0
// Copyright The bb2droid Authors

/*
 * BlackBerry Classic (Q20) — hard-iron calibration of the magnetometer. Described at the top of magcal.h.
 */
#include "magcal.h"

#include <errno.h>
#include <math.h>
#include <stdio.h>
#include <string.h>
#include <unistd.h>

#include <hardware/sensors.h>
#include <log/log.h>

/* µT. Each axis must move this far before a verdict (set below the 50–130 µT diameter of the Earth's field). */
#define SPAN_MIN 30.0f
/* Range of the radius (= the expected strength of the Earth's field, about 25–65 µT; NOAA World Magnetic Model). */
#define EARTH_LO 22.0f
#define EARTH_HI 68.0f
/* A value this far from the offset is taken to be a magnet (holster magnet, speaker and so on): the accuracy drops
 * and collection starts again. */
#define OUTLIER 200.0f

static void set_accuracy(struct magcal *m, int acc) {
    if (acc == m->accuracy) return;
    ALOGI("magcal: accuracy %d -> %d, bias %.1f %.1f %.1f uT", m->accuracy, acc, (double)m->bias[0],
          (double)m->bias[1], (double)m->bias[2]);
    m->accuracy = acc;
}

void magcal_init(struct magcal *m) {
    memset(m, 0, sizeof(*m));
    m->accuracy = SENSOR_STATUS_UNRELIABLE;
    magcal_start(m);
}

void magcal_start(struct magcal *m) {
    for (int i = 0; i < 3; i++) {
        m->min[i] = 1e9f;
        m->max[i] = -1e9f;
    }
}

void magcal_update(struct magcal *m, const float raw[3]) {
    float d2 = 0, rmin = 1e9f, rmax = 0, rmean = 0, moved = 0;
    int i, acc;

    for (i = 0; i < 3; i++) {
        if (!isfinite(raw[i])) return;
        d2 += (raw[i] - m->bias[i]) * (raw[i] - m->bias[i]);
    }
    if (m->have_bias && d2 > OUTLIER * OUTLIER) {
        set_accuracy(m, SENSOR_STATUS_UNRELIABLE);
        magcal_start(m);
        return;
    }
    for (i = 0; i < 3; i++) {
        if (raw[i] < m->min[i]) m->min[i] = raw[i];
        if (raw[i] > m->max[i]) m->max[i] = raw[i];
    }
    for (i = 0; i < 3; i++) {
        float r = (m->max[i] - m->min[i]) / 2;
        if (r * 2 < SPAN_MIN) return; /* not turned far enough yet */
        if (r < rmin) rmin = r;
        if (r > rmax) rmax = r;
        rmean += r / 3;
    }
    /* The clean Earth field alone cannot push a radius far beyond EARTH_HI. If one is, a passing magnet stretched
     * the envelope: discard and collect again. Axes turned unevenly (the ratio) only lower the accuracy. */
    if (rmax > 1.3f * EARTH_HI) {
        magcal_start(m);
        return;
    }
    if (rmax < 1.2f * rmin && rmean >= EARTH_LO && rmean <= EARTH_HI)
        acc = SENSOR_STATUS_ACCURACY_HIGH;
    else if (rmax < 1.5f * rmin && rmean >= 0.7f * EARTH_LO && rmean <= 1.3f * EARTH_HI)
        acc = SENSOR_STATUS_ACCURACY_MEDIUM;
    else
        acc = SENSOR_STATUS_ACCURACY_LOW;
    /* The offset changes only at MEDIUM or better, or when there is none yet. */
    if (acc >= SENSOR_STATUS_ACCURACY_MEDIUM || !m->have_bias) {
        for (i = 0; i < 3; i++) {
            m->bias[i] = (m->max[i] + m->min[i]) / 2;
            moved += (m->bias[i] - m->saved[i]) * (m->bias[i] - m->saved[i]);
        }
        m->have_bias = true;
        if (moved > 1.0f) m->dirty = true;
    }
    set_accuracy(m, acc);
}

int magcal_load(struct magcal *m, const char *path) {
    float b[3];
    int ver = 0, acc = 0, ok;
    FILE *f = fopen(path, "re");

    if (!f) return -errno;
    ok = fscanf(f, "q20-magcal %d %f %f %f %d", &ver, &b[0], &b[1], &b[2], &acc) == 5 && ver == 1;
    fclose(f);
    for (int i = 0; ok && i < 3; i++) ok = isfinite(b[i]) && fabsf(b[i]) < 2000.0f;
    if (!ok) {
        ALOGW("magcal: %s: bad contents, ignored", path);
        return -EINVAL;
    }
    memcpy(m->bias, b, sizeof(b));
    memcpy(m->saved, b, sizeof(b));
    m->have_bias = true;
    m->dirty = false;
    if (acc > SENSOR_STATUS_ACCURACY_MEDIUM) acc = SENSOR_STATUS_ACCURACY_MEDIUM;
    if (acc < SENSOR_STATUS_ACCURACY_LOW) acc = SENSOR_STATUS_ACCURACY_LOW;
    set_accuracy(m, acc);
    return 0;
}

int magcal_save(struct magcal *m, const char *path) {
    char tmp[160];
    FILE *f;
    int err = 0;

    if (!m->dirty) return 0;
    snprintf(tmp, sizeof(tmp), "%s.tmp", path);
    f = fopen(tmp, "we");
    if (!f) {
        err = -errno;
        ALOGW("magcal: %s: %s", tmp, strerror(-err));
        return err;
    }
    fprintf(f, "q20-magcal 1 %.3f %.3f %.3f %d\n", (double)m->bias[0], (double)m->bias[1],
            (double)m->bias[2], m->accuracy);
    if (fclose(f) != 0 || rename(tmp, path) != 0) {
        err = -errno;
        ALOGW("magcal: %s: %s", path, strerror(-err));
        unlink(tmp);
        return err;
    }
    memcpy(m->saved, m->bias, sizeof(m->bias));
    m->dirty = false;
    return 0;
}
