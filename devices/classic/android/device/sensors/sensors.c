// SPDX-License-Identifier: Apache-2.0
// Copyright The bb2droid Authors

/*
 * BlackBerry Classic (Q20) — sensors.q20: libhardware sensors HAL (SENSORS_DEVICE_API_VERSION_1_3)
 *
 * Who opens it: android.hardware.sensors@1.0-impl (the HIDL 1.0 passthrough inside
 *   android.hardware.sensors@1.0-service) calls hw_get_module("sensors"). With ro.hardware.sensors=q20 (sensors.prop)
 *   that picks /vendor/lib/hw/sensors.q20.so (hardware/libhardware/hardware.c, lines 219–226). The wrapper requires
 *   device API 1_3 or later (hardware/interfaces/sensors/1.0/default/Sensors.cpp, lines 96–98, CHECK_GE).
 *
 * Kernel contract (command line q20_sensors=on, kernel file board-q20-sensors.c). When it is off there are no devices
 * and this HAL opens with an empty list (the service does not die and restart in a loop).
 *   Each chip on I2C bus 12 (GSBI12) provides one input device per function. Names and units (the axes are already
 *   in Android's device coordinates):
 *     q20-accel µm/s² (ABS_X/Y/Z), q20-gyro µrad/s (may be absent), q20-mag nT (factory OTP only; hard-iron
 *     correction is in magcal.c), q20-light mlux (ABS_MISC), q20-prox ABS_DISTANCE 0 = near, 1 = far.
 *   One sample = the ABS values that changed + MSC_SERIAL (a counter that always changes) + SYN_REPORT. The input
 *     core drops ABS values that did not change, so the last value of each axis is kept (the first comes from
 *     EVIOCGABS) and one SYN_REPORT produces one sensor event.
 *   sysfs (/sys/class/input/inputN/): enable, poll_delay (ms) — ueventd hands them to system
 *     (rootdir/etc/ueventd.classic.rc). min_delay_us, max_delay_us, range and resolution (event units), power_ua
 *     and chip are only read. Other attributes are ignored.
 *   q20-hall (SW_LID) is not a sensor. InputReader reads it as the lid switch (config_lidControlsSleep in
 *     overlay-sensors).
 *   /dev/input/event* is root:input 0660. rootdir/etc/init.q20-sensors.rc gives the service the input group.
 *
 * Threads: one SensorService thread calls poll() continuously. activate, batch and flush come from other binder
 *   threads. g.lock guards the state, and flush wakes poll() through the wake pipe. poll() blocks in poll(2) (no
 *   busy waiting).
 *
 * Time: (BOOTTIME − MONOTONIC) is added to the evdev time (CLOCK_MONOTONIC by default in this kernel,
 *   drivers/input/evdev.c line 344) so that events carry elapsedRealtimeNanos. The time at which the kernel took the
 *   sample is kept, which helps gyroscope integration, and the base is the framework's.
 *   WindowOrientationListener.java compares event.timestamp (line 702) with SystemClock.elapsedRealtimeNanos
 *   (line 884) at line 862; with plain MONOTONIC the rotation hold-off after a touch never ends once the phone has
 *   slept.
 *
 * Why it is written from scratch (and Sony DASH from lineage-18.1 was not imported): DASH is a plug-in structure
 *   fitted to each chip driver's ABI (ioctls, attribute names, units). Fitting it to this kernel contract (fixed
 *   names, units and attributes) would mean five new plug-ins plus all of the common part (sensors_list, wake
 *   handling, per-chip Makefile selection). With one contract, this file with a single device table is smaller.
 */
#define _GNU_SOURCE 1 /* pipe2 */
#include <dirent.h>
#include <errno.h>
#include <fcntl.h>
#include <poll.h>
#include <pthread.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <time.h>
#include <unistd.h>

#include <hardware/sensors.h>
#include <linux/input.h>
#include <log/log.h>

#include "magcal.h"

#ifndef input_event_sec /* uapi headers before 4.16 */
#define input_event_sec time.tv_sec
#define input_event_usec time.tv_usec
#endif

/* The paths change only in host tests (a fake sysfs and FIFOs). */
#ifndef Q20_SYS_INPUT
#define Q20_SYS_INPUT "/sys/class/input"
#endif
#ifndef Q20_DEV_INPUT
#define Q20_DEV_INPUT "/dev/input"
#endif
/* init.q20-sensors.rc creates the directory at post-fs-data. */
#ifndef Q20_MAGCAL_FILE
#define Q20_MAGCAL_FILE "/data/vendor/sensors/q20-mag.cal"
#endif

#define NS_PER_S 1000000000LL
#define DEFAULT_PERIOD_NS 200000000LL /* SENSOR_DELAY_NORMAL */
#define PROX_FAR_CM 5.0f              /* binary proximity: near 0, far maxRange */
#define MAX_FLUSH 32
#define READ_BATCH 32

/* A kernel input device (one function of a chip) */
enum { D_ACCEL, D_GYRO, D_MAG, D_LIGHT, D_PROX, D_COUNT };
/* A sensor reported to Android. Handle = index + 1, so it is the same on every boot. */
enum { S_ACCEL, S_MAG, S_MAG_UNCAL, S_GYRO, S_LIGHT, S_PROX, S_COUNT };

struct dev_desc {
    const char *name;          /* /sys/class/input/inputN/name */
    int naxes, codes[3];
    float scale;               /* event units → SI (m/s², rad/s, µT, lux) */
    int def_min_us, def_max_us;
    float def_range, def_res;  /* SI. Used only when sysfs has none (estimates) */
};

static const struct dev_desc k_dev[D_COUNT] = {
    [D_ACCEL] = {"q20-accel", 3, {ABS_X, ABS_Y, ABS_Z}, 1e-6f, 10000, 1000000, 39.2266f, 0.0012f},
    [D_GYRO] = {"q20-gyro", 3, {ABS_X, ABS_Y, ABS_Z}, 1e-6f, 10000, 1000000, 34.9066f, 0.0011f},
    [D_MAG] = {"q20-mag", 3, {ABS_X, ABS_Y, ABS_Z}, 1e-3f, 20000, 1000000, 1200.0f, 0.15f},
    [D_LIGHT] = {"q20-light", 1, {ABS_MISC}, 1e-3f, 100000, 1000000, 10000.0f, 1.0f},
    [D_PROX] = {"q20-prox", 1, {ABS_DISTANCE}, 1.0f, 100000, 1000000, PROX_FAR_CM, PROX_FAR_CM},
};

struct sensor_desc {
    int dev, type;
    const char *what, *stype;
    uint32_t flags;
};

/* Proximity is reported as a wake-up sensor. In 12L SensorManager.getDefaultSensor(TYPE_PROXIMITY) returns only the
 * wake-up variant (frameworks/base/core/java/android/hardware/SensorManager.java, lines 499–517). Without it the
 * screen-off during a call (DisplayPowerController.loadProximitySensor, lines 1734–1742 → SensorUtils.findSensor →
 * getDefaultSensor) does not find the sensor. From HAL 1_3 on, the wake-up bit is taken from the HAL as it is
 * (frameworks/native/libs/sensor/Sensor.cpp, lines 308–310). */
static const struct sensor_desc k_sen[S_COUNT] = {
    [S_ACCEL] = {D_ACCEL, SENSOR_TYPE_ACCELEROMETER, "Accelerometer", SENSOR_STRING_TYPE_ACCELEROMETER,
                 SENSOR_FLAG_CONTINUOUS_MODE},
    [S_MAG] = {D_MAG, SENSOR_TYPE_MAGNETIC_FIELD, "Magnetometer", SENSOR_STRING_TYPE_MAGNETIC_FIELD,
               SENSOR_FLAG_CONTINUOUS_MODE},
    [S_MAG_UNCAL] = {D_MAG, SENSOR_TYPE_MAGNETIC_FIELD_UNCALIBRATED, "Magnetometer Uncalibrated",
                     SENSOR_STRING_TYPE_MAGNETIC_FIELD_UNCALIBRATED, SENSOR_FLAG_CONTINUOUS_MODE},
    [S_GYRO] = {D_GYRO, SENSOR_TYPE_GYROSCOPE, "Gyroscope", SENSOR_STRING_TYPE_GYROSCOPE, SENSOR_FLAG_CONTINUOUS_MODE},
    [S_LIGHT] = {D_LIGHT, SENSOR_TYPE_LIGHT, "Light Sensor", SENSOR_STRING_TYPE_LIGHT, SENSOR_FLAG_ON_CHANGE_MODE},
    [S_PROX] = {D_PROX, SENSOR_TYPE_PROXIMITY, "Proximity Sensor", SENSOR_STRING_TYPE_PROXIMITY,
                SENSOR_FLAG_ON_CHANGE_MODE | SENSOR_FLAG_WAKE_UP},
};

struct dev {
    int fd;              /* -1: absent */
    char sys[96];        /* /sys/class/input/inputN */
    int32_t val[3];      /* last value of each axis (event units) */
    bool changed;        /* an ABS value changed in this sample */
    bool dropped;        /* after SYN_DROPPED: discard up to the next SYN_REPORT, then refill with EVIOCGABS */
    unsigned enabled;    /* sensors switched on (1 << S_*) */
    unsigned first;      /* sensors that must report the first sample after switching on (on-change sensors) */
    int min_us, max_us, cur_ms;
    float range, res, power_ma;
    char chip[24];
};

static struct {
    struct sensors_poll_device_1 dev;
    pthread_mutex_t lock;
    int wake[2];
    struct dev d[D_COUNT];
    int64_t period_ns[S_COUNT], last_ts[S_COUNT];
    int flushq[MAX_FLUSH], nflush;
    struct magcal cal;
    bool cal_loaded;
    struct sensor_t list[S_COUNT];
    int nlist;
    char names[S_COUNT][64];
} g = {.lock = PTHREAD_MUTEX_INITIALIZER, .wake = {-1, -1}};
static pthread_once_t g_once = PTHREAD_ONCE_INIT;

static int64_t now_ns(clockid_t id) {
    struct timespec t;
    clock_gettime(id, &t);
    return (int64_t)t.tv_sec * NS_PER_S + t.tv_nsec;
}

static int read_attr(const char *dir, const char *attr, char *buf, size_t len) {
    char p[160];
    ssize_t n;
    int fd;

    snprintf(p, sizeof(p), "%s/%s", dir, attr);
    fd = open(p, O_RDONLY | O_CLOEXEC);
    if (fd < 0) return -errno;
    n = read(fd, buf, len - 1);
    close(fd);
    if (n < 0) return -errno;
    while (n > 0 && (buf[n - 1] == '\n' || buf[n - 1] == ' ')) n--;
    buf[n] = '\0';
    return (int)n;
}

static long read_long(const char *dir, const char *attr, long def) {
    char b[32], *end;
    long v;

    if (read_attr(dir, attr, b, sizeof(b)) <= 0) return def;
    v = strtol(b, &end, 10);
    return end == b ? def : v;
}

static int write_long(const struct dev *d, const char *attr, long v) {
    char p[160], b[24];
    int fd, len, err = 0;

    snprintf(p, sizeof(p), "%s/%s", d->sys, attr);
    len = snprintf(b, sizeof(b), "%ld\n", v);
    fd = open(p, O_WRONLY | O_TRUNC | O_CLOEXEC);
    if (fd < 0 || write(fd, b, len) != len) err = -errno;
    if (fd >= 0) close(fd);
    if (err) ALOGE("%s <- %ld: %s", p, v, strerror(-err));
    return err;
}

/* Fill the axis values from the kernel's current ones. An axis that did not change sends no event, so these are
 * the baseline. */
static void seed(int k) {
    struct dev *d = &g.d[k];
    struct input_absinfo ai;

    for (int i = 0; i < k_dev[k].naxes; i++)
        if (ioctl(d->fd, EVIOCGABS(k_dev[k].codes[i]), &ai) == 0) d->val[i] = ai.value;
}

static int open_event(const char *sysdir) {
    DIR *dir = opendir(sysdir);
    struct dirent *e;
    char p[64];
    int fd = -1;

    if (!dir) return -1;
    while ((e = readdir(dir))) {
        if (strncmp(e->d_name, "event", 5)) continue;
        snprintf(p, sizeof(p), Q20_DEV_INPUT "/%.16s", e->d_name);
        fd = open(p, O_RDONLY | O_NONBLOCK | O_CLOEXEC);
        if (fd < 0) ALOGE("%s: %s (group input? init.q20-sensors.rc)", p, strerror(errno));
        break;
    }
    closedir(dir);
    return fd;
}

static const char *vendor_of(const char *chip) {
    if (!strncmp(chip, "LIS", 3) || !strncmp(chip, "L3G", 3)) return "STMicroelectronics";
    if (!strncmp(chip, "MPU", 3)) return "InvenSense";
    if (!strncmp(chip, "AMI", 3)) return "Aichi Steel";
    if (!strncmp(chip, "RPR", 3)) return "ROHM";
    return "BlackBerry Q20";
}

static void discover(void) {
    DIR *dir = opendir(Q20_SYS_INPUT);
    struct dirent *e;

    if (!dir) {
        ALOGE("%s: %s", Q20_SYS_INPUT, strerror(errno));
        return;
    }
    while ((e = readdir(dir))) {
        char sysdir[96], name[32];
        long r, res, pw;
        int k, clk = CLOCK_MONOTONIC;
        struct dev *d;

        if (strncmp(e->d_name, "input", 5)) continue;
        snprintf(sysdir, sizeof(sysdir), Q20_SYS_INPUT "/%.16s", e->d_name);
        if (read_attr(sysdir, "name", name, sizeof(name)) <= 0) continue;
        for (k = 0; k < D_COUNT && strcmp(name, k_dev[k].name); k++) {
        }
        if (k == D_COUNT || g.d[k].fd >= 0) continue;
        d = &g.d[k];
        d->fd = open_event(sysdir);
        if (d->fd < 0) continue;
        /* This kernel's default is already MONOTONIC. Set it once more in case that changed (failure is harmless:
         * if a time is ahead of BOOTTIME, sample_ts below replaces it with the time of the read). */
        ioctl(d->fd, EVIOCSCLOCKID, &clk);
        snprintf(d->sys, sizeof(d->sys), "%s", sysdir);
        d->min_us = (int)read_long(sysdir, "min_delay_us", k_dev[k].def_min_us);
        d->max_us = (int)read_long(sysdir, "max_delay_us", k_dev[k].def_max_us);
        if (d->min_us <= 0) d->min_us = k_dev[k].def_min_us;
        if (d->max_us < d->min_us) d->max_us = d->min_us;
        r = read_long(sysdir, "range", 0);
        res = read_long(sysdir, "resolution", 0);
        pw = read_long(sysdir, "power_ua", 0);
        d->range = r > 0 ? (float)r * k_dev[k].scale : k_dev[k].def_range;
        d->res = res > 0 ? (float)res * k_dev[k].scale : k_dev[k].def_res;
        if (k == D_PROX) d->range = d->res = PROX_FAR_CM; /* the 0/1 signal is reported in cm */
        d->power_ma = pw > 0 ? (float)pw / 1000.0f : 0.1f;
        if (read_attr(sysdir, "chip", d->chip, sizeof(d->chip)) <= 0) snprintf(d->chip, sizeof(d->chip), "Q20");
        /* If the service died and came back, a sensor may still be on in the kernel. Start with it off so that the
         * two agree (SensorDevice calls activate(0) on every sensor at start, but this HAL's state is already off
         * then, so nothing is written). */
        write_long(d, "enable", 0);
        seed(k);
        ALOGI("%s: %s %s, range %g res %g, %d..%d us, %.3f mA", name, sysdir, d->chip, (double)d->range,
              (double)d->res, d->min_us, d->max_us, (double)d->power_ma);
    }
    closedir(dir);

    for (int s = 0; s < S_COUNT; s++) {
        const struct sensor_desc *sd = &k_sen[s];
        struct dev *d = &g.d[sd->dev];
        struct sensor_t *t;

        if (d->fd < 0) continue;
        t = &g.list[g.nlist++];
        snprintf(g.names[s], sizeof(g.names[s]), "%s %s", d->chip, sd->what);
        t->name = g.names[s];
        t->vendor = vendor_of(d->chip);
        t->version = 1;
        t->handle = s + 1;
        t->type = sd->type;
        t->maxRange = d->range;
        t->resolution = d->res;
        t->power = d->power_ma;
        /* minDelay of an on-change sensor is 0 (hardware/libhardware/include/hardware/sensors.h, lines 454–460) */
        t->minDelay = (sd->flags & SENSOR_FLAG_ON_CHANGE_MODE) ? 0 : d->min_us;
        t->maxDelay = d->max_us;
        t->stringType = sd->stype;
        t->requiredPermission = "";
        t->flags = sd->flags;
    }
    ALOGI("%d sensor(s)%s", g.nlist, g.nlist ? "" : " (kernel q20_sensors=on?)");
}

static void init_once(void) {
    for (int k = 0; k < D_COUNT; k++) g.d[k].fd = -1;
    for (int s = 0; s < S_COUNT; s++) g.period_ns[s] = DEFAULT_PERIOD_NS;
    if (pipe2(g.wake, O_NONBLOCK | O_CLOEXEC)) {
        ALOGE("pipe2: %s", strerror(errno));
        g.wake[0] = g.wake[1] = -1;
    }
    magcal_init(&g.cal);
    discover();
}

/* Write the shortest period the enabled sensors ask for, within the kernel's limits, to poll_delay. Called with the
 * lock held. If it fails (no write permission because the ueventd rule did not apply) the sensor runs at the
 * kernel's default period: only a log line. */
static void apply_rate(int k) {
    struct dev *d = &g.d[k];
    int64_t p = INT64_MAX, us;
    int ms;

    for (int s = 0; s < S_COUNT; s++)
        if (k_sen[s].dev == k && (d->enabled & (1u << s)) && g.period_ns[s] < p) p = g.period_ns[s];
    if (p == INT64_MAX) return;
    us = p / 1000;
    if (us < d->min_us) us = d->min_us;
    if (us > d->max_us) us = d->max_us;
    ms = (int)((us + 999) / 1000);
    if (ms < 1) ms = 1;
    if (ms != d->cur_ms && write_long(d, "poll_delay", ms) == 0) d->cur_ms = ms;
}

static int sensor_of(int handle) {
    int s = handle - 1;
    return (s >= 0 && s < S_COUNT && g.d[k_sen[s].dev].fd >= 0) ? s : -1;
}

static int q20_activate(struct sensors_poll_device_t *dev, int handle, int enabled) {
    int s = sensor_of(handle), k, err = 0;
    unsigned bit, was;
    struct dev *d;

    if (s < 0) return -EINVAL;
    k = k_sen[s].dev;
    d = &g.d[k];
    bit = 1u << s;
    pthread_mutex_lock(&g.lock);
    was = d->enabled;
    if (enabled) {
        d->enabled |= bit;
        d->first |= bit;
    } else {
        d->enabled &= ~bit;
        d->first &= ~bit;
    }
    if (k == D_MAG && !was && d->enabled) {
        if (!g.cal_loaded) {
            int lerr = magcal_load(&g.cal, Q20_MAGCAL_FILE);
            if (lerr && lerr != -ENOENT) ALOGW("%s: %s", Q20_MAGCAL_FILE, strerror(-lerr));
            g.cal_loaded = true;
        }
        magcal_start(&g.cal);
    }
    if (k == D_MAG && was && !d->enabled) magcal_save(&g.cal, Q20_MAGCAL_FILE);
    if (d->enabled) apply_rate(k);
    if (!was && d->enabled) {
        seed(k);
        err = write_long(d, "enable", 1);
    } else if (was && !d->enabled) {
        err = write_long(d, "enable", 0);
    }
    if (err) d->enabled = was; /* undo the state if the kernel could not be told */
    pthread_mutex_unlock(&g.lock);
    ALOGD("activate %d(%s) %d -> %d", handle, g.names[s], enabled, err);
    return err;
}

/* There is no FIFO: the maximum report latency is ignored and only the period changes (the rule for a HAL without
 * batching). */
static int q20_batch(struct sensors_poll_device_1 *dev, int handle, int flags, int64_t period_ns, int64_t timeout) {
    int s = sensor_of(handle);

    if (s < 0) return -EINVAL;
    pthread_mutex_lock(&g.lock);
    g.period_ns[s] = period_ns > 0 ? period_ns : 0;
    if (g.d[k_sen[s].dev].enabled) apply_rate(k_sen[s].dev);
    pthread_mutex_unlock(&g.lock);
    return 0;
}

static int q20_set_delay(struct sensors_poll_device_t *dev, int handle, int64_t ns) {
    return q20_batch(&g.dev, handle, 0, ns, 0);
}

/* Emits one META_DATA_FLUSH_COMPLETE, as if an empty FIFO had been flushed. -EINVAL for a sensor that is off (the
 * flush rule in sensors.h). */
static int q20_flush(struct sensors_poll_device_1 *dev, int handle) {
    int s = sensor_of(handle), err = 0;

    if (s < 0) return -EINVAL;
    pthread_mutex_lock(&g.lock);
    if (!(g.d[k_sen[s].dev].enabled & (1u << s)))
        err = -EINVAL;
    else if (g.nflush == MAX_FLUSH)
        err = -EBUSY;
    else
        g.flushq[g.nflush++] = handle;
    pthread_mutex_unlock(&g.lock);
    if (!err && write(g.wake[1], "f", 1) < 0 && errno != EAGAIN) ALOGE("wake: %s", strerror(errno));
    return err;
}

static int64_t sample_ts(const struct input_event *x, int64_t boot, int64_t off) {
    int64_t ts = (int64_t)x->input_event_sec * NS_PER_S + (int64_t)x->input_event_usec * 1000 + off;

    /* A time in the future, or more than 10 s old, was stamped by another clock: use the time of the read. */
    return (ts > boot || ts < boot - 10 * NS_PER_S) ? boot : ts;
}

/* One SYN_REPORT → one event for each enabled sensor. Called with the lock held. */
static int emit(int k, int64_t ts, sensors_event_t *data, int n, int count) {
    struct dev *d = &g.d[k];
    float sc = k_dev[k].scale, raw[3] = {0, 0, 0};

    if (k == D_MAG && d->enabled) {
        for (int i = 0; i < 3; i++) raw[i] = (float)d->val[i] * sc;
        magcal_update(&g.cal, raw);
    }
    for (int s = 0; s < S_COUNT; s++) {
        const struct sensor_desc *sd = &k_sen[s];
        unsigned bit = 1u << s;
        sensors_event_t *e;

        if (sd->dev != k || !(d->enabled & bit)) continue;
        /* On-change (light, proximity): report only a sample whose value changed and the first one after switching on. */
        if ((sd->flags & SENSOR_FLAG_ON_CHANGE_MODE) && !d->changed && !(d->first & bit)) continue;
        d->first &= ~bit;
        if (n >= count) continue; /* does not happen: the read size is limited to (count − n) / 2 */
        g.last_ts[s] = ts > g.last_ts[s] ? ts : g.last_ts[s] + 1;
        e = &data[n++];
        memset(e, 0, sizeof(*e));
        e->version = sizeof(*e);
        e->sensor = s + 1;
        e->type = sd->type;
        e->timestamp = g.last_ts[s];
        switch (s) {
            case S_ACCEL:
                for (int i = 0; i < 3; i++) e->acceleration.v[i] = (float)d->val[i] * sc;
                e->acceleration.status = SENSOR_STATUS_ACCURACY_HIGH;
                break;
            case S_GYRO:
                for (int i = 0; i < 3; i++) e->gyro.v[i] = (float)d->val[i] * sc;
                e->gyro.status = SENSOR_STATUS_ACCURACY_HIGH;
                break;
            case S_MAG:
                for (int i = 0; i < 3; i++) e->magnetic.v[i] = raw[i] - g.cal.bias[i];
                e->magnetic.status = (int8_t)g.cal.accuracy;
                break;
            case S_MAG_UNCAL:
                for (int i = 0; i < 3; i++) {
                    e->uncalibrated_magnetic.uncalib[i] = raw[i];
                    e->uncalibrated_magnetic.bias[i] = g.cal.bias[i];
                }
                break;
            case S_LIGHT:
                e->light = (float)d->val[0] * sc;
                break;
            case S_PROX:
                e->distance = d->val[0] ? d->range : 0.0f;
                break;
        }
    }
    return n;
}

static int read_dev(int k, int64_t boot, int64_t off, sensors_event_t *data, int n, int count) {
    struct dev *d = &g.d[k];
    struct input_event ev[READ_BATCH];
    /* One SYN_REPORT yields at most two events (calibrated and uncalibrated magnetometer), and one SYN is at least
     * one input_event. */
    int room = (count - n) / 2;
    ssize_t r;

    if (room == 0 && n == 0) room = 1;
    if (room == 0) return n;
    if (room > READ_BATCH) room = READ_BATCH;
    r = read(d->fd, ev, room * sizeof(ev[0]));
    if (r < 0) {
        if (errno != EAGAIN && errno != EINTR) ALOGE("%s: read: %s", k_dev[k].name, strerror(errno));
        return n;
    }
    for (int i = 0; i < (int)(r / (ssize_t)sizeof(ev[0])); i++) {
        const struct input_event *x = &ev[i];

        if (x->type == EV_SYN && x->code == SYN_DROPPED) {
            d->dropped = true;
        } else if (d->dropped) {
            if (x->type == EV_SYN && x->code == SYN_REPORT) {
                d->dropped = false;
                seed(k);
            }
        } else if (x->type == EV_ABS) {
            for (int a = 0; a < k_dev[k].naxes; a++)
                if (k_dev[k].codes[a] == x->code && d->val[a] != x->value) {
                    d->val[a] = x->value;
                    d->changed = true;
                }
        } else if (x->type == EV_SYN && x->code == SYN_REPORT) {
            n = emit(k, sample_ts(x, boot, off), data, n, count);
            d->changed = false;
        }
    }
    return n;
}

static int q20_poll(struct sensors_poll_device_t *dev, sensors_event_t *data, int count) {
    if (count <= 0) return -EINVAL;
    for (;;) {
        struct pollfd pfd[D_COUNT + 1];
        int map[D_COUNT + 1], np = 0, n = 0, timeout;
        int64_t boot, off;

        pthread_mutex_lock(&g.lock);
        pfd[np].fd = g.wake[0];
        pfd[np].events = POLLIN;
        map[np++] = -1;
        for (int k = 0; k < D_COUNT; k++) {
            if (g.d[k].fd < 0) continue;
            pfd[np].fd = g.d[k].fd;
            pfd[np].events = POLLIN;
            map[np++] = k;
        }
        timeout = g.nflush ? 0 : -1; /* do not block while a flush is still owed */
        pthread_mutex_unlock(&g.lock);

        if (poll(pfd, np, timeout) < 0) {
            if (errno == EINTR) continue;
            ALOGE("poll: %s", strerror(errno));
            return -errno;
        }
        pthread_mutex_lock(&g.lock);
        if (pfd[0].revents & POLLIN) {
            char b[16];
            while (read(g.wake[0], b, sizeof(b)) > 0) {
            }
        }
        boot = now_ns(CLOCK_BOOTTIME);
        off = boot - now_ns(CLOCK_MONOTONIC);
        for (int i = 1; i < np; i++) {
            int k = map[i];

            if (pfd[i].revents & (POLLERR | POLLHUP | POLLNVAL)) {
                /* The device is gone (removed in the kernel). Waiting on it again would make poll return at once: a busy loop. */
                ALOGE("%s: revents %#x, closing", k_dev[k].name, pfd[i].revents);
                close(g.d[k].fd);
                g.d[k].fd = -1;
            } else if (pfd[i].revents & POLLIN) {
                n = read_dev(k, boot, off, data, n, count);
            }
        }
        /* A flush-complete goes after the samples that were in the kernel buffer until then. */
        while (g.nflush > 0 && n < count) {
            sensors_event_t *e = &data[n++];

            memset(e, 0, sizeof(*e));
            e->version = META_DATA_VERSION;
            e->type = SENSOR_TYPE_META_DATA;
            e->meta_data.what = META_DATA_FLUSH_COMPLETE;
            e->meta_data.sensor = g.flushq[0];
            memmove(g.flushq, g.flushq + 1, --g.nflush * sizeof(g.flushq[0]));
        }
        pthread_mutex_unlock(&g.lock);
        if (n > 0) return n;
    }
}

static int q20_close(struct hw_device_t *dev) {
    pthread_mutex_lock(&g.lock);
    for (int k = 0; k < D_COUNT; k++) {
        if (g.d[k].fd >= 0 && g.d[k].enabled) write_long(&g.d[k], "enable", 0);
        g.d[k].enabled = g.d[k].first = 0;
    }
    magcal_save(&g.cal, Q20_MAGCAL_FILE);
    pthread_mutex_unlock(&g.lock);
    return 0;
}

static int q20_get_list(struct sensors_module_t *module, struct sensor_t const **list) {
    pthread_once(&g_once, init_once);
    *list = g.list;
    return g.nlist;
}

static int q20_open(const struct hw_module_t *module, const char *id, struct hw_device_t **out) {
    if (strcmp(id, SENSORS_HARDWARE_POLL)) return -EINVAL;
    pthread_once(&g_once, init_once);
    if (g.wake[0] < 0) return -EIO;
    g.dev.common.tag = HARDWARE_DEVICE_TAG;
    g.dev.common.version = SENSORS_DEVICE_API_VERSION_1_3;
    g.dev.common.module = (struct hw_module_t *)module;
    g.dev.common.close = q20_close;
    g.dev.activate = q20_activate;
    g.dev.setDelay = q20_set_delay;
    g.dev.poll = q20_poll;
    g.dev.batch = q20_batch;
    g.dev.flush = q20_flush;
    *out = &g.dev.common;
    return 0;
}

static struct hw_module_methods_t q20_methods = {.open = q20_open};

struct sensors_module_t HAL_MODULE_INFO_SYM = {
    .common =
        {
            .tag = HARDWARE_MODULE_TAG,
            .module_api_version = SENSORS_MODULE_API_VERSION_0_1,
            .hal_api_version = HARDWARE_HAL_API_VERSION,
            .id = SENSORS_HARDWARE_MODULE_ID,
            .name = "BlackBerry Q20 sensors (evdev)",
            .author = "The bb2droid Authors",
            .methods = &q20_methods,
        },
    .get_sensors_list = q20_get_list,
};
