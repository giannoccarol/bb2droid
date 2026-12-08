/*
 * SPDX-License-Identifier: Apache-2.0
 * Copyright The bb2droid Authors
 *
 * BlackBerry Classic (Q20): the sysfs side of the Thermal HAL. See q20_thermal.h.
 *
 * The thermal zone directories are opened by number (thermal_zone0 to thermal_zone31): the
 * HAL needs search on /sys/class/thermal and read on the zone files (sysfs_thermal, readable by
 * every domain in the legacy qcom policy), not the right to list the directory.
 */
#include "q20_thermal.h"

#include <errno.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

/* The first line of a small file, without the newline. Returns 0, or -1. */
static int read_line(const char *path, char *buf, size_t len)
{
    FILE *f = fopen(path, "re");
    size_t n;

    if (!f)
        return -1;
    if (!fgets(buf, (int)len, f)) {
        fclose(f);
        return -1;
    }
    fclose(f);
    n = strlen(buf);
    while (n && (buf[n - 1] == '\n' || buf[n - 1] == ' '))
        buf[--n] = 0;
    return 0;
}

int q20th_scan(const char *dir, struct q20th_zones *z)
{
    char path[256], type[64];
    int i, k, found = 0;

    for (k = 0; k < Q20TH_NTSENS; k++)
        z->tsens[k] = -1;
    z->battery = -1;
    for (i = 0; i < Q20TH_MAX_ZONES; i++) {
        snprintf(path, sizeof(path), "%s/thermal_zone%d/type", dir, i);
        if (read_line(path, type, sizeof(type)))
            continue;
        if (!strncmp(type, "tsens_tz_sensor", 15) && type[15] >= '0' &&
            type[15] < '0' + Q20TH_NTSENS && !type[16] && z->tsens[type[15] - '0'] < 0) {
            z->tsens[type[15] - '0'] = i;
            found++;
        } else if (!strcmp(type, "q20_battery") && z->battery < 0) {
            z->battery = i;
            found++;
        }
    }
    return found;
}

/* One zone in millidegrees. Returns 0, or -1. */
static int read_zone(const char *dir, int zone, int *mdeg)
{
    char path[256], buf[32], *end;
    long v;

    snprintf(path, sizeof(path), "%s/thermal_zone%d/temp", dir, zone);
    if (read_line(path, buf, sizeof(buf)))
        return -1;
    errno = 0;
    v = strtol(buf, &end, 10);
    if (errno || end == buf || *end)
        return -1;
    if (v > -1000 && v < 1000)
        v *= 1000; /* whole degrees, as this kernel reports them */
    if (v < -100000 || v > 200000)
        return -1;
    *mdeg = (int)v;
    return 0;
}

int q20th_read(const char *dir, const struct q20th_zones *z, int sensor, int *mdeg)
{
    int k, t, got = 0, max = 0;

    if (sensor == Q20TH_BATTERY)
        return z->battery < 0 ? -1 : read_zone(dir, z->battery, mdeg);
    for (k = 0; k < Q20TH_NTSENS; k++) {
        if (z->tsens[k] < 0 || read_zone(dir, z->tsens[k], &t))
            continue;
        if (!got || t > max)
            max = t;
        got = 1;
    }
    if (!got)
        return -1;
    *mdeg = max;
    return 0;
}

int q20th_estimate(const char *cal_file)
{
    char buf[64];

    if (read_line(cal_file, buf, sizeof(buf)))
        return 1;
    return !(!strncmp(buf, "fuse", 4) && (buf[4] == ' ' || !buf[4])) &&
           !(!strncmp(buf, "cmdline", 7) && (buf[7] == ' ' || !buf[7]));
}

void q20th_thresholds(int sensor, int estimate, int out[Q20TH_NSEV])
{
    /*
     * SoC, kernel (board-q20-batt.c): warm 75, hot 85, critical 100 (orderly shutdown),
     * emergency 110 C (restart without sync). Battery, kernel: warm 50, hot 60, critical 70,
     * emergency 75 C; Android's own battery shutdown is at 68 C (BatteryService).
     */
    static const int soc[Q20TH_NSEV] = { Q20TH_UNUSED, 65000, 75000, 85000, 92000, 95000, 97000 };
    static const int batt[Q20TH_NSEV] = { Q20TH_UNUSED, 45000, 50000, 60000, 63000, 65000, 67000 };
    int i;

    for (i = 0; i < Q20TH_NSEV; i++) {
        out[i] = sensor == Q20TH_BATTERY ? batt[i] : soc[i];
        if (sensor == Q20TH_SOC && estimate && out[i] != Q20TH_UNUSED)
            out[i] -= 10000;
    }
}

int q20th_severity(const int thr[Q20TH_NSEV], int mdeg, int prev)
{
    int s;

    for (s = Q20TH_SHUTDOWN; s > Q20TH_NONE; s--) {
        if (thr[s] == Q20TH_UNUSED)
            continue;
        if (mdeg >= thr[s] || (prev >= s && mdeg >= thr[s] - Q20TH_HYST))
            return s;
    }
    return Q20TH_NONE;
}
