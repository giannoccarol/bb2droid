// SPDX-License-Identifier: Apache-2.0
// Copyright The bb2droid Authors

/*
 * Stand-in for <hardware/sensors.h> of libhardware, for the host test of sensors.q20 only (run.sh next to this
 * folder). It declares just what sensors.c and magcal.c use, under the same names. The numbers are the documented
 * values of the Android sensor HAL (sensor types, flags, accuracy, meta data); the structure layouts are simplified
 * and are not the ABI of libhardware. Never used for the build of the HAL itself (Android.bp takes
 * libhardware_headers).
 */
#pragma once

#include <stdint.h>

#define MAKE_TAG_CONSTANT(A, B, C, D) (((A) << 24) | ((B) << 16) | ((C) << 8) | (D))
#define HARDWARE_MODULE_TAG MAKE_TAG_CONSTANT('H', 'W', 'M', 'T')
#define HARDWARE_DEVICE_TAG MAKE_TAG_CONSTANT('H', 'W', 'D', 'T')
#define HARDWARE_HAL_API_VERSION 0x0100

struct hw_module_t;
struct hw_device_t;

struct hw_module_methods_t {
    int (*open)(const struct hw_module_t *module, const char *id, struct hw_device_t **device);
};

struct hw_module_t {
    uint32_t tag;
    uint16_t module_api_version;
    uint16_t hal_api_version;
    const char *id;
    const char *name;
    const char *author;
    struct hw_module_methods_t *methods;
    void *dso;
};

struct hw_device_t {
    uint32_t tag;
    uint32_t version;
    struct hw_module_t *module;
    int (*close)(struct hw_device_t *device);
};

#define SENSORS_HARDWARE_MODULE_ID "sensors"
#define SENSORS_HARDWARE_POLL "poll"
#define SENSORS_MODULE_API_VERSION_0_1 0x0001
#define SENSORS_DEVICE_API_VERSION_1_3 0x01030001

#define SENSOR_TYPE_META_DATA 0
#define SENSOR_TYPE_ACCELEROMETER 1
#define SENSOR_TYPE_MAGNETIC_FIELD 2
#define SENSOR_TYPE_GYROSCOPE 4
#define SENSOR_TYPE_LIGHT 5
#define SENSOR_TYPE_PROXIMITY 8
#define SENSOR_TYPE_MAGNETIC_FIELD_UNCALIBRATED 14

#define SENSOR_STRING_TYPE_ACCELEROMETER "android.sensor.accelerometer"
#define SENSOR_STRING_TYPE_MAGNETIC_FIELD "android.sensor.magnetic_field"
#define SENSOR_STRING_TYPE_GYROSCOPE "android.sensor.gyroscope"
#define SENSOR_STRING_TYPE_LIGHT "android.sensor.light"
#define SENSOR_STRING_TYPE_PROXIMITY "android.sensor.proximity"
#define SENSOR_STRING_TYPE_MAGNETIC_FIELD_UNCALIBRATED "android.sensor.magnetic_field_uncalibrated"

#define SENSOR_FLAG_WAKE_UP 1u
#define SENSOR_FLAG_CONTINUOUS_MODE 0u
#define SENSOR_FLAG_ON_CHANGE_MODE 2u

#define SENSOR_STATUS_UNRELIABLE 0
#define SENSOR_STATUS_ACCURACY_LOW 1
#define SENSOR_STATUS_ACCURACY_MEDIUM 2
#define SENSOR_STATUS_ACCURACY_HIGH 3

#define META_DATA_FLUSH_COMPLETE 1
#define META_DATA_VERSION 2

typedef struct {
    float v[3];
    int8_t status;
} sensors_vec_t;

typedef struct {
    float uncalib[3];
    float bias[3];
} uncalibrated_event_t;

typedef struct {
    int32_t what;
    int32_t sensor;
} meta_data_event_t;

typedef struct sensors_event_t {
    int32_t version;
    int32_t sensor;
    int32_t type;
    int32_t reserved0;
    int64_t timestamp;
    union {
        float data[16];
        sensors_vec_t acceleration;
        sensors_vec_t magnetic;
        sensors_vec_t gyro;
        float distance;
        float light;
        uncalibrated_event_t uncalibrated_magnetic;
        meta_data_event_t meta_data;
    };
    uint32_t flags;
} sensors_event_t;

struct sensor_t {
    const char *name;
    const char *vendor;
    int version;
    int handle;
    int type;
    float maxRange;
    float resolution;
    float power;
    int32_t minDelay;
    uint32_t fifoReservedEventCount;
    uint32_t fifoMaxEventCount;
    const char *stringType;
    const char *requiredPermission;
    int32_t maxDelay;
    uint32_t flags;
};

struct sensors_module_t {
    struct hw_module_t common;
    int (*get_sensors_list)(struct sensors_module_t *module, struct sensor_t const **list);
};

struct sensors_poll_device_t {
    struct hw_device_t common;
    int (*activate)(struct sensors_poll_device_t *dev, int sensor_handle, int enabled);
    int (*setDelay)(struct sensors_poll_device_t *dev, int sensor_handle, int64_t sampling_period_ns);
    int (*poll)(struct sensors_poll_device_t *dev, sensors_event_t *data, int count);
};

typedef struct sensors_poll_device_1 {
    union {
        struct sensors_poll_device_t v0;
        struct {
            struct hw_device_t common;
            int (*activate)(struct sensors_poll_device_t *dev, int sensor_handle, int enabled);
            int (*setDelay)(struct sensors_poll_device_t *dev, int sensor_handle, int64_t sampling_period_ns);
            int (*poll)(struct sensors_poll_device_t *dev, sensors_event_t *data, int count);
        };
    };
    int (*batch)(struct sensors_poll_device_1 *dev, int sensor_handle, int flags, int64_t sampling_period_ns,
                 int64_t max_report_latency_ns);
    int (*flush)(struct sensors_poll_device_1 *dev, int sensor_handle);
} sensors_poll_device_1_t;
