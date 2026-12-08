// SPDX-License-Identifier: Apache-2.0
// Copyright The bb2droid Authors
// Stand-in for the generated header of IThermalChangedCallback, for the host test of the Thermal HAL only
// (see hidl/Status.h). types: the fields and values of hardware/interfaces/thermal/1.0 and 2.0 types.hal.
#pragma once

#include <hidl/Status.h>

#include <cmath>
#include <string>

namespace android {
namespace hardware {
namespace thermal {
namespace V1_0 {
enum class TemperatureType : int32_t { UNKNOWN = -1, CPU = 0, GPU = 1, BATTERY = 2, SKIN = 3 };
enum class CoolingType : uint32_t { FAN_RPM = 0 };
enum class ThermalStatusCode : uint32_t { SUCCESS = 0, FAILURE = 1 };
struct ThermalStatus {
    ThermalStatusCode code;
    hidl_string debugMessage;
};
struct Temperature {
    TemperatureType type;
    hidl_string name;
    float currentValue;
    float throttlingThreshold;
    float shutdownThreshold;
    float vrThrottlingThreshold;
};
struct CoolingDevice {
    CoolingType type;
    hidl_string name;
    float currentValue;
};
struct CpuUsage {
    hidl_string name;
    uint64_t active;
    uint64_t total;
    bool isOnline;
};
}  // namespace V1_0

namespace V2_0 {
enum class TemperatureType : int32_t {
    UNKNOWN = -1, CPU = 0, GPU = 1, BATTERY = 2, SKIN = 3, USB_PORT = 4, POWER_AMPLIFIER = 5,
    BCL_VOLTAGE = 6, BCL_CURRENT = 7, BCL_PERCENTAGE = 8, NPU = 9,
};
enum class CoolingType : uint32_t { FAN, BATTERY, CPU, GPU, MODEM, NPU, COMPONENT };
enum class ThrottlingSeverity : uint32_t { NONE = 0, LIGHT, MODERATE, SEVERE, CRITICAL, EMERGENCY, SHUTDOWN };
struct Temperature {
    TemperatureType type;
    hidl_string name;
    float value;
    ThrottlingSeverity throttlingStatus;
};
struct TemperatureThreshold {
    TemperatureType type;
    hidl_string name;
    hidl_array<float, 7> hotThrottlingThresholds;
    hidl_array<float, 7> coldThrottlingThresholds;
    float vrThrottlingThreshold;
};
struct CoolingDevice {
    CoolingType type;
    hidl_string name;
    uint64_t value;
};
inline std::string toString(TemperatureType t) { return std::to_string(static_cast<int32_t>(t)); }

struct IThermalChangedCallback {
    virtual ~IThermalChangedCallback() {}
    virtual Return<void> notifyThrottling(const Temperature& temperature) = 0;
};
}  // namespace V2_0
}  // namespace thermal
}  // namespace hardware
}  // namespace android
