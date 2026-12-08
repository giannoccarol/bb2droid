// SPDX-License-Identifier: Apache-2.0
// Copyright The bb2droid Authors

/*
 * Host test of sensors.q20 (../sensors.c, ../magcal.c). run.sh builds it on Linux with the stand-in headers of
 * stub/ and with the HAL's paths pointed into a scratch folder:
 *   Q20_SYS_INPUT    <root>/sys   a fake /sys/class/input: one inputN folder per kernel input device, with the
 *                                 attribute files the kernel driver provides and an empty eventN folder
 *   Q20_DEV_INPUT    <root>/dev   one FIFO per device in place of /dev/input/eventN; the test writes struct
 *                                 input_event records into it as the kernel would
 *   Q20_MAGCAL_FILE  <root>/mag.cal
 * The HAL is used only through its module structure, as android.hardware.sensors@1.0-impl uses it. Every case
 * runs in a child process of its own (the HAL keeps its state in globals, set up once per process) with a fresh
 * scratch folder and a time limit. EVIOCGABS and EVIOCSCLOCKID fail on a FIFO, so the HAL starts every axis at 0.
 *
 *   test_sensors [case ...]     all cases when none is named; exit status 0 when every case passed
 */
#define _GNU_SOURCE 1
#include <errno.h>
#include <fcntl.h>
#include <linux/input.h>
#include <math.h>
#include <pthread.h>
#include <signal.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <sys/wait.h>
#include <time.h>
#include <unistd.h>

#include <hardware/sensors.h>

#ifndef Q20_TEST_ROOT
#error Q20_TEST_ROOT must name the scratch folder (run.sh sets it)
#endif

FILE *q20_test_log;
extern struct sensors_module_t HAL_MODULE_INFO_SYM;

/* Handles of the HAL: sensor index + 1 (S_ACCEL, S_MAG, S_MAG_UNCAL, S_GYRO, S_LIGHT, S_PROX in sensors.c). */
enum { H_ACCEL = 1, H_MAG, H_MAG_UNCAL, H_GYRO, H_LIGHT, H_PROX };

/* The kernel devices of board-q20-sensor-chips.c with plausible attribute values (event units). */
struct fake {
    const char *name, *chip;
    long min_us, max_us, range, res, power_ua;
};
enum { F_ACCEL, F_GYRO, F_MAG, F_LIGHT, F_PROX, F_COUNT };
static const struct fake k_fake[F_COUNT] = {
    [F_ACCEL] = {"q20-accel", "LIS3DSH", 10000, 1000000, 39226600, 1197, 11},
    [F_GYRO] = {"q20-gyro", "MPU-3050", 10000, 1000000, 34906585, 1065, 6100},
    [F_MAG] = {"q20-mag", "AMI306", 20000, 1000000, 1200000, 167, 460},
    [F_LIGHT] = {"q20-light", "RPR-0400", 100000, 1000000, 10000000, 1000, 200},
    [F_PROX] = {"q20-prox", "RPR-0400", 100000, 1000000, 1, 1, 200000},
};

static int g_fd[F_COUNT];     /* write end of each event FIFO (opened read-write, so the HAL never sees EOF) */
static int g_failed;
static const char *g_case;
static sensors_poll_device_1_t *g_dev;

#define CHECK(cond, ...)                                              \
    do {                                                              \
        if (!(cond)) {                                                \
            fprintf(stderr, "FAIL %s line %d: ", g_case, __LINE__);   \
            fprintf(stderr, __VA_ARGS__);                             \
            fputc('\n', stderr);                                      \
            g_failed = 1;                                             \
        }                                                             \
    } while (0)
#define NEAR(a, b) (fabs((double)(a) - (double)(b)) < 1e-3)

static void path_of(char *out, size_t len, const char *fmt, ...) {
    va_list ap;
    int n = snprintf(out, len, "%s/", Q20_TEST_ROOT);

    va_start(ap, fmt);
    vsnprintf(out + n, len - n, fmt, ap);
    va_end(ap);
}

static void put(const char *path, const char *fmt, ...) {
    FILE *f = fopen(path, "w");
    va_list ap;

    if (!f) {
        perror(path);
        exit(2);
    }
    va_start(ap, fmt);
    vfprintf(f, fmt, ap);
    va_end(ap);
    fclose(f);
}

static void get(const char *path, char *buf, size_t len) {
    FILE *f = fopen(path, "r");
    size_t n = f ? fread(buf, 1, len - 1, f) : 0;

    if (f) fclose(f);
    buf[n] = '\0';
    while (n > 0 && (buf[n - 1] == '\n' || buf[n - 1] == ' ')) buf[--n] = '\0';
}

/* The value of attribute attr of fake device k, as the HAL left it. */
static const char *attr(int k, const char *name) {
    static char buf[4][64];
    static int turn;
    char p[256];

    turn = (turn + 1) % 4;
    path_of(p, sizeof(p), "sys/input%d/%s", k, name);
    get(p, buf[turn], sizeof(buf[turn]));
    return buf[turn];
}

/* A fresh fake tree with the devices whose bit is set in mask, plus a device the HAL must leave alone. */
static void make_tree(unsigned mask) {
    char p[256];

    path_of(p, sizeof(p), "sys");
    mkdir(p, 0755);
    path_of(p, sizeof(p), "dev");
    mkdir(p, 0755);
    for (int k = 0; k < F_COUNT; k++) {
        const struct fake *f = &k_fake[k];

        g_fd[k] = -1;
        if (!(mask & (1u << k))) continue;
        path_of(p, sizeof(p), "sys/input%d", k);
        mkdir(p, 0755);
        path_of(p, sizeof(p), "sys/input%d/event%d", k, k);
        mkdir(p, 0755);
#define ATTR(n, ...)                                    \
    path_of(p, sizeof(p), "sys/input%d/" n, k);         \
    put(p, __VA_ARGS__)
        ATTR("name", "%s\n", f->name);
        ATTR("chip", "%s\n", f->chip);
        ATTR("min_delay_us", "%ld\n", f->min_us);
        ATTR("max_delay_us", "%ld\n", f->max_us);
        ATTR("range", "%ld\n", f->range);
        ATTR("resolution", "%ld\n", f->res);
        ATTR("power_ua", "%ld\n", f->power_ua);
        ATTR("enable", "1\n"); /* left on by an earlier service: the HAL must switch it off */
        ATTR("poll_delay", "200\n");
#undef ATTR
        path_of(p, sizeof(p), "dev/event%d", k);
        if (mkfifo(p, 0600)) {
            perror(p);
            exit(2);
        }
        g_fd[k] = open(p, O_RDWR | O_NONBLOCK | O_CLOEXEC);
        if (g_fd[k] < 0) {
            perror(p);
            exit(2);
        }
    }
    /* Another input device (the holster switch): no sensor, no event node needed. */
    path_of(p, sizeof(p), "sys/input9");
    mkdir(p, 0755);
    path_of(p, sizeof(p), "sys/input9/name");
    put(p, "q20-hall\n");
}

static int64_t mono_ns(void) {
    struct timespec t;

    clock_gettime(CLOCK_MONOTONIC, &t);
    return (int64_t)t.tv_sec * 1000000000LL + t.tv_nsec;
}

/* One input_event into the FIFO of device k, stamped with time t (ns, CLOCK_MONOTONIC) or now when t is 0. */
static void ev_at(int k, int type, int code, int value, int64_t t) {
    struct input_event e;

    memset(&e, 0, sizeof(e));
    if (!t) t = mono_ns();
    e.time.tv_sec = t / 1000000000LL;
    e.time.tv_usec = (t % 1000000000LL) / 1000;
    e.type = type;
    e.code = code;
    e.value = value;
    if (write(g_fd[k], &e, sizeof(e)) != (ssize_t)sizeof(e)) {
        perror("write event");
        exit(2);
    }
}

static void ev(int k, int type, int code, int value) { ev_at(k, type, code, value, 0); }

static unsigned g_serial;
/* One kernel sample: the ABS values given (code, value pairs ending in -1), MSC_SERIAL, SYN_REPORT. */
static void sample(int k, ...) {
    va_list ap;
    int code;

    va_start(ap, k);
    while ((code = va_arg(ap, int)) >= 0) ev(k, EV_ABS, code, va_arg(ap, int));
    va_end(ap);
    ev(k, EV_MSC, MSC_SERIAL, (int)++g_serial);
    ev(k, EV_SYN, SYN_REPORT, 0);
}

static int poll_events(sensors_event_t *data, int count) {
    return g_dev->v0.poll(&g_dev->v0, data, count);
}

/* Reads until want events have arrived (several poll calls when needed). */
static int poll_exact(sensors_event_t *data, int want, int count_per_call) {
    int n = 0;

    while (n < want) {
        int got = poll_events(data + n, count_per_call < want - n ? count_per_call : want - n);
        if (got <= 0) return got;
        n += got;
    }
    return n;
}

/* Proves that nothing else is pending for a sensor that is on: a flush, and one poll with room for many events (as
 * SensorService polls) must return its completion alone. */
static void expect_nothing_more(int handle) {
    sensors_event_t e[64];
    int n;

    CHECK(g_dev->flush(g_dev, handle) == 0, "flush %d", handle);
    n = poll_events(e, 64);
    CHECK(n == 1 && e[0].type == SENSOR_TYPE_META_DATA && e[0].meta_data.what == META_DATA_FLUSH_COMPLETE &&
              e[0].meta_data.sensor == handle,
          "expected only the flush completion of %d, got type %d sensor %d", handle, n == 1 ? e[0].type : -1,
          n == 1 ? e[0].sensor : -1);
}

static int activate(int handle, int on) { return g_dev->v0.activate(&g_dev->v0, handle, on); }
static int batch(int handle, int64_t ns) { return g_dev->batch(g_dev, handle, 0, ns, 0); }

static const struct sensor_t *g_list;
static int open_hal(void) {
    struct hw_device_t *d = NULL;
    int n = HAL_MODULE_INFO_SYM.get_sensors_list(&HAL_MODULE_INFO_SYM, &g_list);
    int err = HAL_MODULE_INFO_SYM.common.methods->open(&HAL_MODULE_INFO_SYM.common, SENSORS_HARDWARE_POLL, &d);

    if (err || !d) {
        fprintf(stderr, "FAIL %s: open %d\n", g_case, err);
        exit(1);
    }
    g_dev = (sensors_poll_device_1_t *)d;
    return n;
}

static const struct sensor_t *find(int handle, int n) {
    for (int i = 0; i < n; i++)
        if (g_list[i].handle == handle) return &g_list[i];
    return NULL;
}

/* ---------------------------------------------------------------------------------------------- cases */

static void case_list(void) {
    static const struct {
        int handle, type;
        uint32_t flags;
        const char *name, *vendor;
        float range, res;
        int min_delay;
    } want[] = {
        {H_ACCEL, SENSOR_TYPE_ACCELEROMETER, SENSOR_FLAG_CONTINUOUS_MODE, "LIS3DSH Accelerometer",
         "STMicroelectronics", 39.2266f, 0.001197f, 10000},
        {H_MAG, SENSOR_TYPE_MAGNETIC_FIELD, SENSOR_FLAG_CONTINUOUS_MODE, "AMI306 Magnetometer", "Aichi Steel",
         1200.0f, 0.167f, 20000},
        {H_MAG_UNCAL, SENSOR_TYPE_MAGNETIC_FIELD_UNCALIBRATED, SENSOR_FLAG_CONTINUOUS_MODE,
         "AMI306 Magnetometer Uncalibrated", "Aichi Steel", 1200.0f, 0.167f, 20000},
        {H_GYRO, SENSOR_TYPE_GYROSCOPE, SENSOR_FLAG_CONTINUOUS_MODE, "MPU-3050 Gyroscope", "InvenSense",
         34.906585f, 0.001065f, 10000},
        {H_LIGHT, SENSOR_TYPE_LIGHT, SENSOR_FLAG_ON_CHANGE_MODE, "RPR-0400 Light Sensor", "ROHM", 10000.0f, 1.0f, 0},
        {H_PROX, SENSOR_TYPE_PROXIMITY, SENSOR_FLAG_ON_CHANGE_MODE | SENSOR_FLAG_WAKE_UP, "RPR-0400 Proximity Sensor",
         "ROHM", 5.0f, 5.0f, 0},
    };
    int n;

    make_tree((1u << F_COUNT) - 1);
    n = open_hal();
    CHECK(n == 6, "%d sensors, want 6", n);
    CHECK(g_dev->common.version == SENSORS_DEVICE_API_VERSION_1_3, "device version %#x", g_dev->common.version);
    for (size_t i = 0; i < sizeof(want) / sizeof(want[0]); i++) {
        const struct sensor_t *s = find(want[i].handle, n);

        CHECK(s != NULL, "no sensor with handle %d", want[i].handle);
        if (!s) continue;
        CHECK(s->type == want[i].type, "handle %d type %d", s->handle, s->type);
        CHECK(s->flags == want[i].flags, "handle %d flags %#x", s->handle, s->flags);
        CHECK(!strcmp(s->name, want[i].name), "handle %d name '%s'", s->handle, s->name);
        CHECK(!strcmp(s->vendor, want[i].vendor), "handle %d vendor '%s'", s->handle, s->vendor);
        CHECK(fabs(s->maxRange - want[i].range) < 1e-3 * want[i].range, "handle %d maxRange %g", s->handle,
              (double)s->maxRange);
        CHECK(fabs(s->resolution - want[i].res) < 1e-3 * want[i].res, "handle %d resolution %g", s->handle,
              (double)s->resolution);
        CHECK(s->minDelay == want[i].min_delay, "handle %d minDelay %d", s->handle, s->minDelay);
        CHECK(s->maxDelay == 1000000, "handle %d maxDelay %d", s->handle, s->maxDelay);
        CHECK(s->stringType && s->requiredPermission, "handle %d strings", s->handle);
    }
    /* A device left on by an earlier service is switched off when the HAL starts. */
    for (int k = 0; k < F_COUNT; k++) CHECK(!strcmp(attr(k, "enable"), "0"), "device %d enable '%s'", k, attr(k, "enable"));
}

static void case_absent_devices(void) {
    int n;

    make_tree((1u << F_COUNT) - 1 - (1u << F_GYRO));
    n = open_hal();
    CHECK(n == 5, "%d sensors without the gyroscope, want 5", n);
    CHECK(find(H_GYRO, n) == NULL, "a gyroscope without its device");
    CHECK(activate(H_GYRO, 1) == -EINVAL, "activate of the absent gyroscope");
    CHECK(batch(H_GYRO, 20000000) == -EINVAL, "batch of the absent gyroscope");
    CHECK(activate(99, 1) == -EINVAL && activate(0, 1) == -EINVAL, "activate of unknown handles");
}

static void case_no_devices(void) {
    char p[256], line[4096];
    FILE *f;
    int found = 0;

    make_tree(0);
    CHECK(open_hal() == 0, "sensors without any device");
    path_of(p, sizeof(p), "log.txt");
    f = fopen(p, "r");
    while (f && fgets(line, sizeof(line), f)) found |= strstr(line, "0 sensor(s) (kernel q20_sensors=on?)") != NULL;
    if (f) fclose(f);
    CHECK(found, "no log line that names q20_sensors=on");
}

static void case_rate_and_enable(void) {
    make_tree((1u << F_COUNT) - 1);
    open_hal();
    CHECK(batch(H_ACCEL, 20000000) == 0, "batch");
    CHECK(activate(H_ACCEL, 1) == 0, "activate");
    CHECK(!strcmp(attr(F_ACCEL, "enable"), "1"), "enable '%s'", attr(F_ACCEL, "enable"));
    CHECK(!strcmp(attr(F_ACCEL, "poll_delay"), "20"), "poll_delay '%s' for 20 ms", attr(F_ACCEL, "poll_delay"));
    batch(H_ACCEL, 1000000); /* below min_delay_us 10000 */
    CHECK(!strcmp(attr(F_ACCEL, "poll_delay"), "10"), "poll_delay '%s', want the minimum 10", attr(F_ACCEL, "poll_delay"));
    batch(H_ACCEL, 5000000000LL); /* above max_delay_us */
    CHECK(!strcmp(attr(F_ACCEL, "poll_delay"), "1000"), "poll_delay '%s', want the maximum 1000",
          attr(F_ACCEL, "poll_delay"));
    /* Two sensors on one device: the shorter period wins, the device stays on until both are off. */
    batch(H_MAG, 100000000);
    batch(H_MAG_UNCAL, 40000000);
    activate(H_MAG, 1);
    activate(H_MAG_UNCAL, 1);
    CHECK(!strcmp(attr(F_MAG, "poll_delay"), "40"), "mag poll_delay '%s', want 40", attr(F_MAG, "poll_delay"));
    activate(H_MAG_UNCAL, 0);
    CHECK(!strcmp(attr(F_MAG, "enable"), "1"), "mag switched off with one of its sensors still on");
    activate(H_MAG, 0);
    CHECK(!strcmp(attr(F_MAG, "enable"), "0"), "mag still on with both sensors off");
    CHECK(activate(H_ACCEL, 0) == 0 && !strcmp(attr(F_ACCEL, "enable"), "0"), "accel off");
    CHECK(g_dev->flush(g_dev, H_ACCEL) == -EINVAL, "flush of a sensor that is off");
}

static void case_unchanged_axes_kept(void) {
    sensors_event_t e[4];

    make_tree((1u << F_COUNT) - 1);
    open_hal();
    activate(H_ACCEL, 1);
    sample(F_ACCEL, ABS_X, 1000, ABS_Y, 2000, ABS_Z, 9806650, -1);
    CHECK(poll_exact(e, 1, 4) == 1, "first sample");
    CHECK(e[0].sensor == H_ACCEL && e[0].type == SENSOR_TYPE_ACCELEROMETER, "sensor %d type %d", e[0].sensor, e[0].type);
    CHECK(NEAR(e[0].acceleration.v[0], 0.001) && NEAR(e[0].acceleration.v[1], 0.002) &&
              NEAR(e[0].acceleration.v[2], 9.80665),
          "values %g %g %g", (double)e[0].acceleration.v[0], (double)e[0].acceleration.v[1],
          (double)e[0].acceleration.v[2]);
    CHECK(e[0].acceleration.status == SENSOR_STATUS_ACCURACY_HIGH, "status %d", e[0].acceleration.status);
    /* The input core sends only the axes that changed. */
    sample(F_ACCEL, ABS_Y, 5000, -1);
    CHECK(poll_exact(e, 1, 4) == 1, "second sample");
    CHECK(NEAR(e[0].acceleration.v[0], 0.001) && NEAR(e[0].acceleration.v[1], 0.005) &&
              NEAR(e[0].acceleration.v[2], 9.80665),
          "values after a Y-only sample %g %g %g", (double)e[0].acceleration.v[0], (double)e[0].acceleration.v[1],
          (double)e[0].acceleration.v[2]);
    /* A sample in which no axis changed is still a sample for a continuous sensor. */
    sample(F_ACCEL, -1);
    CHECK(poll_exact(e, 1, 4) == 1 && NEAR(e[0].acceleration.v[1], 0.005), "unchanged sample");
    expect_nothing_more(H_ACCEL);
}

static void case_count_splitting(void) {
    sensors_event_t e[16];
    int n;

    make_tree((1u << F_COUNT) - 1);
    open_hal();
    activate(H_GYRO, 1);
    for (int i = 1; i <= 10; i++) sample(F_GYRO, ABS_X, i * 1000, -1);
    /* Three events per call at most: nothing may be lost or reordered. */
    n = poll_exact(e, 10, 3);
    CHECK(n == 10, "%d events", n);
    for (int i = 0; i < n; i++) {
        CHECK(e[i].sensor == H_GYRO && NEAR(e[i].gyro.v[0], (i + 1) * 0.001), "event %d: sensor %d x %g", i,
              e[i].sensor, (double)e[i].gyro.v[0]);
        if (i) CHECK(e[i].timestamp > e[i - 1].timestamp, "timestamps not increasing at %d", i);
    }
    /* One call with room for a single event. */
    sample(F_GYRO, ABS_Y, 7, -1);
    CHECK(poll_events(e, 1) == 1 && NEAR(e[0].gyro.v[1], 7e-6), "single-event poll");
    expect_nothing_more(H_GYRO);
}

static void case_timestamps(void) {
    sensors_event_t e[8];
    struct timespec b, m;
    int64_t t = mono_ns() - 5000000, off;

    make_tree((1u << F_COUNT) - 1);
    open_hal();
    activate(H_ACCEL, 1);
    /* Two samples with the same kernel time: the second is still later. */
    ev_at(F_ACCEL, EV_ABS, ABS_X, 1, t);
    ev_at(F_ACCEL, EV_SYN, SYN_REPORT, 0, t);
    ev_at(F_ACCEL, EV_ABS, ABS_X, 2, t);
    ev_at(F_ACCEL, EV_SYN, SYN_REPORT, 0, t);
    CHECK(poll_events(e, 8) == 2, "two samples in one poll");
    clock_gettime(CLOCK_BOOTTIME, &b);
    clock_gettime(CLOCK_MONOTONIC, &m);
    off = ((int64_t)b.tv_sec - m.tv_sec) * 1000000000LL + (b.tv_nsec - m.tv_nsec);
    /* The kernel's time (CLOCK_MONOTONIC, microseconds) moved to CLOCK_BOOTTIME. */
    CHECK(llabs(e[0].timestamp - (t / 1000 * 1000 + off)) < 2000000, "timestamp %lld, want about %lld",
          (long long)e[0].timestamp, (long long)(t + off));
    CHECK(e[1].timestamp == e[0].timestamp + 1, "second timestamp %lld after %lld", (long long)e[1].timestamp,
          (long long)e[0].timestamp);
    /* A time stamped by another clock (here: zero) is replaced with the time of the read. */
    ev_at(F_ACCEL, EV_SYN, SYN_REPORT, 0, 1);
    CHECK(poll_exact(e, 1, 4) == 1, "sample with a foreign time");
    clock_gettime(CLOCK_BOOTTIME, &b);
    CHECK(e[0].timestamp <= (int64_t)b.tv_sec * 1000000000LL + b.tv_nsec &&
              e[0].timestamp > (int64_t)b.tv_sec * 1000000000LL + b.tv_nsec - 1000000000LL,
          "foreign time not replaced: %lld", (long long)e[0].timestamp);
}

static void case_flush_order(void) {
    sensors_event_t e[64];
    int n;

    make_tree((1u << F_COUNT) - 1);
    open_hal();
    activate(H_ACCEL, 1);
    sample(F_ACCEL, ABS_X, 1, -1);
    sample(F_ACCEL, ABS_X, 2, -1);
    CHECK(g_dev->flush(g_dev, H_ACCEL) == 0, "flush");
    /* With room for many events, as SensorService polls: the HAL reads at most half the room in input events per
     * device and call, so with very little room a flush completion can pass samples still in the kernel buffer. */
    n = poll_events(e, 64);
    CHECK(n == 3, "%d events", n);
    CHECK(e[0].type == SENSOR_TYPE_ACCELEROMETER && e[1].type == SENSOR_TYPE_ACCELEROMETER &&
              NEAR(e[1].acceleration.v[0], 2e-6),
          "the samples first");
    CHECK(e[2].type == SENSOR_TYPE_META_DATA && e[2].version == META_DATA_VERSION &&
              e[2].meta_data.what == META_DATA_FLUSH_COMPLETE && e[2].meta_data.sensor == H_ACCEL,
          "then the flush completion (type %d)", e[2].type);
}

static void *poll_thread(void *arg) {
    sensors_event_t *e = arg;

    return (void *)(intptr_t)poll_events(e, 4);
}

static void case_flush_wakes_poll(void) {
    sensors_event_t e[4];
    pthread_t th;
    void *ret;
    struct timespec pause = {0, 200000000};

    make_tree((1u << F_COUNT) - 1);
    open_hal();
    activate(H_LIGHT, 1);
    pthread_create(&th, NULL, poll_thread, e);
    nanosleep(&pause, NULL); /* poll() is now blocked: no device has data */
    CHECK(g_dev->flush(g_dev, H_LIGHT) == 0, "flush");
    pthread_join(th, &ret);
    CHECK((intptr_t)ret == 1 && e[0].type == SENSOR_TYPE_META_DATA && e[0].meta_data.sensor == H_LIGHT,
          "the blocked poll returned %d events", (int)(intptr_t)ret);
}

static void case_on_change_first_report(void) {
    sensors_event_t e[4];

    make_tree((1u << F_COUNT) - 1);
    open_hal();
    activate(H_LIGHT, 1);
    activate(H_PROX, 1);
    /* The first sample after switching on is reported even though its value (0) did not change. */
    sample(F_LIGHT, -1);
    CHECK(poll_exact(e, 1, 4) == 1 && e[0].sensor == H_LIGHT && NEAR(e[0].light, 0), "first light sample");
    sample(F_LIGHT, ABS_MISC, 523000, -1);
    CHECK(poll_exact(e, 1, 4) == 1 && NEAR(e[0].light, 523), "light %g", (double)e[0].light);
    /* Unchanged: not reported. */
    sample(F_LIGHT, ABS_MISC, 523000, -1);
    sample(F_LIGHT, -1);
    expect_nothing_more(H_LIGHT);
    sample(F_LIGHT, ABS_MISC, 10000, -1);
    CHECK(poll_exact(e, 1, 4) == 1 && NEAR(e[0].light, 10), "light after a change %g", (double)e[0].light);
    /* Off and on again: the next sample is reported once more. */
    activate(H_LIGHT, 0);
    activate(H_LIGHT, 1);
    sample(F_LIGHT, ABS_MISC, 10000, -1);
    CHECK(poll_exact(e, 1, 4) == 1 && NEAR(e[0].light, 10), "first sample after switching on again");
    /* Proximity: kernel 0 = near -> 0 cm, 1 = far -> maxRange. */
    sample(F_PROX, ABS_DISTANCE, 1, -1);
    CHECK(poll_exact(e, 1, 4) == 1 && e[0].sensor == H_PROX && NEAR(e[0].distance, 5), "far %g", (double)e[0].distance);
    sample(F_PROX, ABS_DISTANCE, 0, -1);
    CHECK(poll_exact(e, 1, 4) == 1 && NEAR(e[0].distance, 0), "near %g", (double)e[0].distance);
}

static void case_syn_dropped(void) {
    sensors_event_t e[4];

    make_tree((1u << F_COUNT) - 1);
    open_hal();
    activate(H_ACCEL, 1);
    sample(F_ACCEL, ABS_X, 11, ABS_Z, 33, -1);
    CHECK(poll_exact(e, 1, 4) == 1, "sample before the overflow");
    /* The kernel buffer overflowed: everything up to the next SYN_REPORT is discarded and makes no event. */
    ev(F_ACCEL, EV_SYN, SYN_DROPPED, 0);
    ev(F_ACCEL, EV_ABS, ABS_X, 999);
    ev(F_ACCEL, EV_SYN, SYN_REPORT, 0);
    sample(F_ACCEL, ABS_Y, 22, -1);
    CHECK(poll_exact(e, 1, 4) == 1, "sample after the overflow");
    CHECK(NEAR(e[0].acceleration.v[0], 11e-6) && NEAR(e[0].acceleration.v[1], 22e-6) &&
              NEAR(e[0].acceleration.v[2], 33e-6),
          "values %g %g %g (the discarded X must not show)", (double)e[0].acceleration.v[0],
          (double)e[0].acceleration.v[1], (double)e[0].acceleration.v[2]);
    expect_nothing_more(H_ACCEL);
}

/* One magnetometer sample in µT; returns the calibrated and uncalibrated events. */
static void mag_sample(double x, double y, double z, sensors_event_t *cal, sensors_event_t *uncal) {
    sensors_event_t e[4];
    int n;

    sample(F_MAG, ABS_X, (int)lround(x * 1000), ABS_Y, (int)lround(y * 1000), ABS_Z, (int)lround(z * 1000), -1);
    n = poll_exact(e, 2, 4);
    CHECK(n == 2, "magnetometer events %d", n);
    for (int i = 0; i < n; i++) {
        if (e[i].sensor == H_MAG && cal) *cal = e[i];
        if (e[i].sensor == H_MAG_UNCAL && uncal) *uncal = e[i];
    }
}

static void case_magcal_restore(void) {
    sensors_event_t c, u;
    char p[256];

    make_tree((1u << F_COUNT) - 1);
    path_of(p, sizeof(p), "mag.cal");
    put(p, "q20-magcal 1 10.0 -20.0 30.0 3\n");
    open_hal();
    activate(H_MAG, 1);
    activate(H_MAG_UNCAL, 1);
    mag_sample(60, 0, 0, &c, &u);
    CHECK(NEAR(c.magnetic.v[0], 50) && NEAR(c.magnetic.v[1], 20) && NEAR(c.magnetic.v[2], -30),
          "calibrated %g %g %g", (double)c.magnetic.v[0], (double)c.magnetic.v[1], (double)c.magnetic.v[2]);
    /* The accuracy read back is capped at MEDIUM until it is confirmed again. */
    CHECK(c.magnetic.status == SENSOR_STATUS_ACCURACY_MEDIUM, "status %d", c.magnetic.status);
    CHECK(NEAR(u.uncalibrated_magnetic.uncalib[0], 60) && NEAR(u.uncalibrated_magnetic.bias[0], 10) &&
              NEAR(u.uncalibrated_magnetic.bias[1], -20) && NEAR(u.uncalibrated_magnetic.bias[2], 30),
          "uncalibrated %g bias %g %g %g", (double)u.uncalibrated_magnetic.uncalib[0],
          (double)u.uncalibrated_magnetic.bias[0], (double)u.uncalibrated_magnetic.bias[1],
          (double)u.uncalibrated_magnetic.bias[2]);
}

static void case_magcal_bad_file(void) {
    sensors_event_t c;
    char p[256];

    make_tree((1u << F_COUNT) - 1);
    path_of(p, sizeof(p), "mag.cal");
    put(p, "q20-magcal 1 nan 0 0 3\n");
    open_hal();
    activate(H_MAG, 1);
    activate(H_MAG_UNCAL, 1);
    mag_sample(60, 0, 0, &c, NULL);
    CHECK(NEAR(c.magnetic.v[0], 60) && c.magnetic.status == SENSOR_STATUS_UNRELIABLE,
          "a damaged file was used: %g status %d", (double)c.magnetic.v[0], c.magnetic.status);
}

static void case_magcal_accuracy_and_save(void) {
    static const double b[3] = {100, -50, 20}, r = 45;
    sensors_event_t c;
    char p[256], text[128];

    make_tree((1u << F_COUNT) - 1);
    open_hal();
    activate(H_MAG, 1);
    activate(H_MAG_UNCAL, 1);
    /* Turned through all six directions in an Earth-like field of 45 µT around a hard-iron offset b. */
    for (int axis = 0; axis < 3; axis++)
        for (int sign = 1; sign >= -1; sign -= 2) {
            double v[3] = {b[0], b[1], b[2]};

            v[axis] += sign * r;
            mag_sample(v[0], v[1], v[2], &c, NULL);
        }
    CHECK(c.magnetic.status == SENSOR_STATUS_ACCURACY_HIGH, "status %d after a full turn", c.magnetic.status);
    CHECK(NEAR(c.magnetic.v[0], 0) && NEAR(c.magnetic.v[1], 0) && NEAR(c.magnetic.v[2], -r),
          "calibrated %g %g %g", (double)c.magnetic.v[0], (double)c.magnetic.v[1], (double)c.magnetic.v[2]);
    /* Saved when the magnetometer is switched off. */
    activate(H_MAG_UNCAL, 0);
    activate(H_MAG, 0);
    path_of(p, sizeof(p), "mag.cal");
    get(p, text, sizeof(text));
    CHECK(!strcmp(text, "q20-magcal 1 100.000 -50.000 20.000 3"), "saved '%s'", text);
}

static void case_magcal_magnet(void) {
    sensors_event_t c;
    char p[256];

    make_tree((1u << F_COUNT) - 1);
    path_of(p, sizeof(p), "mag.cal");
    put(p, "q20-magcal 1 100.0 -50.0 20.0 3\n");
    open_hal();
    activate(H_MAG, 1);
    activate(H_MAG_UNCAL, 1);
    mag_sample(145, -50, 20, &c, NULL);
    CHECK(c.magnetic.status == SENSOR_STATUS_ACCURACY_MEDIUM, "status %d", c.magnetic.status);
    /* A holster magnet: 300 µT off the offset. */
    mag_sample(400, -50, 20, &c, NULL);
    CHECK(c.magnetic.status == SENSOR_STATUS_UNRELIABLE, "status %d next to a magnet", c.magnetic.status);
}

static void case_close_disables(void) {
    char p[256], text[128];

    make_tree((1u << F_COUNT) - 1);
    open_hal();
    activate(H_ACCEL, 1);
    activate(H_PROX, 1);
    activate(H_MAG, 1);
    activate(H_MAG_UNCAL, 1);
    mag_sample(10, 20, 30, NULL, NULL); /* no full turn: no offset worth saving */
    CHECK(g_dev->common.close(&g_dev->common) == 0, "close");
    CHECK(!strcmp(attr(F_ACCEL, "enable"), "0") && !strcmp(attr(F_PROX, "enable"), "0") &&
              !strcmp(attr(F_MAG, "enable"), "0"),
          "devices still on after close: %s %s %s", attr(F_ACCEL, "enable"), attr(F_PROX, "enable"),
          attr(F_MAG, "enable"));
    path_of(p, sizeof(p), "mag.cal");
    get(p, text, sizeof(text));
    CHECK(text[0] == '\0', "calibration file written without a calibration: '%s'", text);
}

static void case_device_gone(void) {
    sensors_event_t e[4];

    make_tree((1u << F_COUNT) - 1);
    open_hal();
    activate(H_ACCEL, 1);
    activate(H_LIGHT, 1);
    sample(F_ACCEL, ABS_X, 5, -1);
    CHECK(poll_exact(e, 1, 4) == 1, "a sample before");
    /* The device goes away: poll must not spin on it, and the sensor goes with it. A FIFO reports the hang-up to a
     * reader only for a writer that came after the reader, hence the second writer. */
    {
        char p[256];
        int late;

        path_of(p, sizeof(p), "dev/event%d", F_ACCEL);
        late = open(p, O_WRONLY | O_NONBLOCK | O_CLOEXEC);
        CHECK(late >= 0, "second writer");
        close(late);
    }
    close(g_fd[F_ACCEL]);
    g_fd[F_ACCEL] = -1;
    sample(F_LIGHT, ABS_MISC, 2000, -1);
    CHECK(poll_exact(e, 1, 4) == 1 && e[0].sensor == H_LIGHT, "the other sensor still delivers");
    CHECK(activate(H_ACCEL, 0) == -EINVAL, "the removed sensor still answers");
}

/* ---------------------------------------------------------------------------------------------- runner */

static const struct {
    const char *name;
    void (*run)(void);
} k_cases[] = {
    {"list", case_list},
    {"absent_devices", case_absent_devices},
    {"no_devices", case_no_devices},
    {"rate_and_enable", case_rate_and_enable},
    {"unchanged_axes_kept", case_unchanged_axes_kept},
    {"count_splitting", case_count_splitting},
    {"timestamps", case_timestamps},
    {"flush_order", case_flush_order},
    {"flush_wakes_poll", case_flush_wakes_poll},
    {"on_change_first_report", case_on_change_first_report},
    {"syn_dropped", case_syn_dropped},
    {"magcal_restore", case_magcal_restore},
    {"magcal_bad_file", case_magcal_bad_file},
    {"magcal_accuracy_and_save", case_magcal_accuracy_and_save},
    {"magcal_magnet", case_magcal_magnet},
    {"close_disables", case_close_disables},
    {"device_gone", case_device_gone},
};

static int run_case(int i) {
    pid_t pid;
    int status;
    char cmd[512];

    snprintf(cmd, sizeof(cmd), "rm -rf '%s' && mkdir -p '%s'", Q20_TEST_ROOT, Q20_TEST_ROOT);
    if (system(cmd)) return 1;
    fflush(NULL);
    pid = fork();
    if (pid == 0) {
        char p[256];

        alarm(10);
        g_case = k_cases[i].name;
        path_of(p, sizeof(p), "log.txt");
        q20_test_log = fopen(p, "w");
        k_cases[i].run();
        fflush(NULL);
        _exit(g_failed);
    }
    if (pid < 0 || waitpid(pid, &status, 0) != pid) return 1;
    if (WIFSIGNALED(status)) {
        fprintf(stderr, "FAIL %s: %s\n", k_cases[i].name,
                WTERMSIG(status) == SIGALRM ? "no answer within 10 s (poll blocked?)" : strsignal(WTERMSIG(status)));
        return 1;
    }
    return WEXITSTATUS(status) != 0;
}

int main(int argc, char **argv) {
    int failed = 0, ran = 0;

    for (size_t i = 0; i < sizeof(k_cases) / sizeof(k_cases[0]); i++) {
        int wanted = argc < 2;

        for (int a = 1; a < argc; a++) wanted |= !strcmp(argv[a], k_cases[i].name);
        if (!wanted) continue;
        ran++;
        if (run_case((int)i)) {
            failed++;
            printf("FAIL %s\n", k_cases[i].name);
        } else {
            printf("ok   %s\n", k_cases[i].name);
        }
    }
    printf("SENSORS-HOSTTEST pass=%d fail=%d\n", ran - failed, failed);
    return failed || !ran;
}
