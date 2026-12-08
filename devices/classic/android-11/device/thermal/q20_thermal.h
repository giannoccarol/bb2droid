/*
 * SPDX-License-Identifier: Apache-2.0
 * Copyright The bb2droid Authors
 *
 * BlackBerry Classic (Q20): the sysfs side of the Thermal HAL (q20_thermal.c). Plain C, no
 * Android header, so that hosttest/ builds it for the computer.
 *
 * Kernel contract (board-q20-batt.c, patches 0050 and 0089):
 *   /sys/class/thermal/thermal_zoneN/type   tsens_tz_sensor0..4 (SoC) and q20_battery (only with
 *                                           q20_batt=on,...,adc)
 *   /sys/class/thermal/thermal_zoneN/temp   whole degrees C (as msm8960_tsens.c); read fails with
 *                                           EIO while a sensor has no valid reading
 *   /sys/devices/platform/q20-batt/tsens_calibration
 *                                           first word fuse, cmdline or estimate
 * A zone value of 1000 or more is taken as millidegrees, for a kernel that reports them.
 */
#ifndef Q20_THERMAL_H
#define Q20_THERMAL_H

#ifdef __cplusplus
extern "C" {
#endif

/* The host test points these at a fake sysfs. */
#ifndef Q20TH_THERMAL_DIR
#define Q20TH_THERMAL_DIR "/sys/class/thermal"
#endif
#ifndef Q20TH_CAL_FILE
#define Q20TH_CAL_FILE "/sys/devices/platform/q20-batt/tsens_calibration"
#endif
#ifndef Q20TH_POLL_MS
#define Q20TH_POLL_MS 5000 /* the HAL reads both temperatures this often */
#endif
#define Q20TH_MAX_ZONES 32
#define Q20TH_NTSENS 5

/* The two temperatures the HAL reports. */
enum { Q20TH_SOC, Q20TH_BATTERY, Q20TH_NSENSOR };
/* Index into a threshold table: android.hardware.thermal@2.0::ThrottlingSeverity. */
enum { Q20TH_NONE, Q20TH_LIGHT, Q20TH_MODERATE, Q20TH_SEVERE, Q20TH_CRITICAL, Q20TH_EMERGENCY,
       Q20TH_SHUTDOWN, Q20TH_NSEV };
#define Q20TH_UNUSED (-1000000) /* a threshold that is not set (NAN in the HAL) */
#define Q20TH_HYST 3000         /* a level is left 3 C below its threshold */

struct q20th_zones {
    int tsens[Q20TH_NTSENS]; /* zone number of tsens_tz_sensorK, -1 when absent */
    int battery;             /* zone number of q20_battery, -1 when absent */
};

/* Finds the zones by type under dir (Q20TH_THERMAL_DIR). Returns how many were found. */
int q20th_scan(const char *dir, struct q20th_zones *z);
/*
 * Reads one sensor in millidegrees: the SoC is the hottest TSENS zone that can be read, the
 * battery its zone. Returns 0, or -1 when nothing could be read.
 */
int q20th_read(const char *dir, const struct q20th_zones *z, int sensor, int *mdeg);
/*
 * 1 when the SoC temperatures are the kernel's estimate (no calibration, a refused one, or a
 * kernel that does not say), 0 for fuse or cmdline.
 */
int q20th_estimate(const char *cal_file);
/*
 * The hot thresholds of a sensor in millidegrees, indexed by severity; Q20TH_UNUSED where none.
 * They sit below the kernel's own levels (board-q20-batt.c) so that Android shuts down in order
 * before the kernel has to; with the estimate the SoC ones are 10 C lower, as the kernel's are.
 */
void q20th_thresholds(int sensor, int estimate, int out[Q20TH_NSEV]);
/* The severity of mdeg, given the one before (a level is left Q20TH_HYST below its threshold). */
int q20th_severity(const int thr[Q20TH_NSEV], int mdeg, int prev);

#ifdef __cplusplus
}
#endif

#endif
