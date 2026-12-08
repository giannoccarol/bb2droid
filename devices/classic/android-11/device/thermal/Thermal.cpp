/*
 * SPDX-License-Identifier: Apache-2.0
 * Copyright The bb2droid Authors
 *
 * BlackBerry Classic (Q20): Thermal HAL 2.0. Two temperatures: "soc" (type CPU, the hottest TSENS
 * zone) and "battery" (type BATTERY, the q20_battery zone, present only with q20_batt=on,...,adc).
 * Thresholds and their reasons: q20th_thresholds() in q20_thermal.c. A thread reads both every
 * 5 seconds and sends notifyThrottling() to the registered callbacks when a severity changes;
 * ThermalManagerService then updates the thermal status and, at SHUTDOWN, shuts Android down.
 * No cooling devices (no cpufreq driver, the second core cannot be taken off line) and no CPU
 * usage list.
 * The registration code is the one of hardware/interfaces/thermal/2.0/default (AOSP).
 */
#define LOG_TAG "android.hardware.thermal@2.0-service.classic"

#include "Thermal.h"

#include <algorithm>
#include <chrono>
#include <cmath>
#include <thread>

#include <android-base/logging.h>
#include <hidl/HidlTransportSupport.h>

namespace android {
namespace hardware {
namespace thermal {
namespace V2_0 {
namespace implementation {

using ::android::hardware::interfacesEqual;
using ::android::hardware::thermal::V1_0::ThermalStatus;
using ::android::hardware::thermal::V1_0::ThermalStatusCode;

// hotThrottlingThresholds has one entry per ThrottlingSeverity value, NONE to SHUTDOWN.
static_assert(Q20TH_NSEV == 7, "one threshold per ThrottlingSeverity value");

static constexpr auto kPollInterval = std::chrono::milliseconds(Q20TH_POLL_MS);

static float toDegC(int mdeg) {
    return mdeg == Q20TH_UNUSED ? NAN : mdeg / 1000.0f;
}

Thermal::Thermal() {
    q20th_scan(Q20TH_THERMAL_DIR, &zones_);
    for (int i = 0; i < Q20TH_NSENSOR; ++i) last_severity_[i] = Q20TH_NONE;
    LOG(INFO) << "zones: tsens " << zones_.tsens[0] << " " << zones_.tsens[1] << " "
              << zones_.tsens[2] << " " << zones_.tsens[3] << " " << zones_.tsens[4]
              << ", battery " << zones_.battery << "; SoC calibration "
              << (q20th_estimate(Q20TH_CAL_FILE) ? "estimate (thresholds 10 C lower)" : "fuse or cmdline");
    std::thread(&Thermal::pollLoop, this).detach();
}

void Thermal::readAll(Reading out[Q20TH_NSENSOR]) {
    std::lock_guard<std::mutex> _lock(sensor_mutex_);
    bool estimate = q20th_estimate(Q20TH_CAL_FILE);

    // The zones are registered once at boot; scan again only while none was found.
    if (zones_.battery < 0 && zones_.tsens[0] < 0 && zones_.tsens[1] < 0 && zones_.tsens[2] < 0 &&
        zones_.tsens[3] < 0 && zones_.tsens[4] < 0)
        q20th_scan(Q20TH_THERMAL_DIR, &zones_);
    for (int i = 0; i < Q20TH_NSENSOR; ++i) {
        Reading& r = out[i];
        int mdeg = 0;

        r.type = i == Q20TH_BATTERY ? TemperatureType::BATTERY : TemperatureType::CPU;
        r.name = i == Q20TH_BATTERY ? "battery" : "soc";
        q20th_thresholds(i, estimate ? 1 : 0, r.thresholds);
        r.valid = q20th_read(Q20TH_THERMAL_DIR, &zones_, i, &mdeg) == 0;
        r.degc = mdeg / 1000.0f;
        r.severity = r.valid ? q20th_severity(r.thresholds, mdeg, last_severity_[i]) : Q20TH_NONE;
    }
}

void Thermal::pollLoop() {
    for (;;) {
        Reading now[Q20TH_NSENSOR];
        std::vector<Temperature_2_0> changed;

        readAll(now);
        {
            std::lock_guard<std::mutex> _lock(sensor_mutex_);
            for (int i = 0; i < Q20TH_NSENSOR; ++i) {
                if (!now[i].valid || now[i].severity == last_severity_[i]) continue;
                LOG(INFO) << now[i].name << " " << now[i].degc << " C: severity "
                          << last_severity_[i] << " -> " << now[i].severity;
                last_severity_[i] = now[i].severity;
                Temperature_2_0 t;
                t.type = now[i].type;
                t.name = now[i].name;
                t.value = now[i].degc;
                t.throttlingStatus = static_cast<ThrottlingSeverity>(now[i].severity);
                changed.push_back(t);
            }
        }
        if (!changed.empty()) {
            std::vector<CallbackSetting> callbacks;
            {
                std::lock_guard<std::mutex> _lock(thermal_callback_mutex_);
                callbacks = callbacks_;
            }
            for (const auto& t : changed) {
                for (const auto& c : callbacks) {
                    if (c.is_filter_type && c.type != t.type) continue;
                    Return<void> ret = c.callback->notifyThrottling(t);
                    if (!ret.isOk()) LOG(ERROR) << "notifyThrottling failed: " << ret.description();
                }
            }
        }
        std::this_thread::sleep_for(kPollInterval);
    }
}

// Methods from ::android::hardware::thermal::V1_0::IThermal follow.
Return<void> Thermal::getTemperatures(getTemperatures_cb _hidl_cb) {
    ThermalStatus status;
    Reading now[Q20TH_NSENSOR];
    std::vector<Temperature_1_0> temperatures;

    status.code = ThermalStatusCode::SUCCESS;
    readAll(now);
    for (int i = 0; i < Q20TH_NSENSOR; ++i) {
        if (!now[i].valid) continue;
        Temperature_1_0 t;
        t.type = static_cast<::android::hardware::thermal::V1_0::TemperatureType>(now[i].type);
        t.name = now[i].name;
        t.currentValue = now[i].degc;
        t.throttlingThreshold = toDegC(now[i].thresholds[Q20TH_SEVERE]);
        t.shutdownThreshold = toDegC(now[i].thresholds[Q20TH_SHUTDOWN]);
        t.vrThrottlingThreshold = NAN;
        temperatures.push_back(t);
    }
    _hidl_cb(status, temperatures);
    return Void();
}

Return<void> Thermal::getCpuUsages(getCpuUsages_cb _hidl_cb) {
    ThermalStatus status;
    status.code = ThermalStatusCode::SUCCESS;
    std::vector<::android::hardware::thermal::V1_0::CpuUsage> cpu_usages;
    _hidl_cb(status, cpu_usages);
    return Void();
}

Return<void> Thermal::getCoolingDevices(getCoolingDevices_cb _hidl_cb) {
    ThermalStatus status;
    status.code = ThermalStatusCode::SUCCESS;
    std::vector<::android::hardware::thermal::V1_0::CoolingDevice> cooling_devices;
    _hidl_cb(status, cooling_devices);
    return Void();
}

// Methods from ::android::hardware::thermal::V2_0::IThermal follow.
Return<void> Thermal::getCurrentTemperatures(bool filterType, TemperatureType type,
                                             getCurrentTemperatures_cb _hidl_cb) {
    ThermalStatus status;
    Reading now[Q20TH_NSENSOR];
    std::vector<Temperature_2_0> temperatures;

    status.code = ThermalStatusCode::SUCCESS;
    readAll(now);
    for (int i = 0; i < Q20TH_NSENSOR; ++i) {
        if (!now[i].valid || (filterType && now[i].type != type)) continue;
        Temperature_2_0 t;
        t.type = now[i].type;
        t.name = now[i].name;
        t.value = now[i].degc;
        t.throttlingStatus = static_cast<ThrottlingSeverity>(now[i].severity);
        temperatures.push_back(t);
    }
    if (filterType && temperatures.empty()) {
        status.code = ThermalStatusCode::FAILURE;
        status.debugMessage = "No temperature of that type can be read";
    }
    _hidl_cb(status, temperatures);
    return Void();
}

Return<void> Thermal::getTemperatureThresholds(bool filterType, TemperatureType type,
                                               getTemperatureThresholds_cb _hidl_cb) {
    ThermalStatus status;
    Reading now[Q20TH_NSENSOR];
    std::vector<TemperatureThreshold> temperature_thresholds;

    status.code = ThermalStatusCode::SUCCESS;
    readAll(now);
    for (int i = 0; i < Q20TH_NSENSOR; ++i) {
        // The battery zone exists only with q20_batt=on,...,adc: no thresholds without it.
        if (i == Q20TH_BATTERY && !now[i].valid) continue;
        if (filterType && now[i].type != type) continue;
        TemperatureThreshold th;
        th.type = now[i].type;
        th.name = now[i].name;
        for (int s = 0; s < Q20TH_NSEV; ++s) {
            th.hotThrottlingThresholds[s] = toDegC(now[i].thresholds[s]);
            th.coldThrottlingThresholds[s] = NAN;
        }
        th.vrThrottlingThreshold = NAN;
        temperature_thresholds.push_back(th);
    }
    if (filterType && temperature_thresholds.empty()) {
        status.code = ThermalStatusCode::FAILURE;
        status.debugMessage = "No temperature of that type";
    }
    _hidl_cb(status, temperature_thresholds);
    return Void();
}

Return<void> Thermal::getCurrentCoolingDevices(bool filterType, CoolingType type,
                                               getCurrentCoolingDevices_cb _hidl_cb) {
    ThermalStatus status;
    std::vector<::android::hardware::thermal::V2_0::CoolingDevice> cooling_devices;

    (void)type;
    status.code = ThermalStatusCode::SUCCESS;
    if (filterType) {
        status.code = ThermalStatusCode::FAILURE;
        status.debugMessage = "No cooling devices";
    }
    _hidl_cb(status, cooling_devices);
    return Void();
}

Return<void> Thermal::registerThermalChangedCallback(const sp<IThermalChangedCallback>& callback,
                                                     bool filterType, TemperatureType type,
                                                     registerThermalChangedCallback_cb _hidl_cb) {
    ThermalStatus status;
    if (callback == nullptr) {
        status.code = ThermalStatusCode::FAILURE;
        status.debugMessage = "Invalid nullptr callback";
        LOG(ERROR) << status.debugMessage;
        _hidl_cb(status);
        return Void();
    } else {
        status.code = ThermalStatusCode::SUCCESS;
    }
    std::lock_guard<std::mutex> _lock(thermal_callback_mutex_);
    if (std::any_of(callbacks_.begin(), callbacks_.end(), [&](const CallbackSetting& c) {
            return interfacesEqual(c.callback, callback);
        })) {
        status.code = ThermalStatusCode::FAILURE;
        status.debugMessage = "Same callback interface registered already";
        LOG(ERROR) << status.debugMessage;
    } else {
        callbacks_.emplace_back(callback, filterType, type);
        LOG(INFO) << "A callback has been registered to ThermalHAL, isFilter: " << filterType
                  << " Type: " << android::hardware::thermal::V2_0::toString(type);
    }
    _hidl_cb(status);
    return Void();
}

Return<void> Thermal::unregisterThermalChangedCallback(
        const sp<IThermalChangedCallback>& callback, unregisterThermalChangedCallback_cb _hidl_cb) {
    ThermalStatus status;
    if (callback == nullptr) {
        status.code = ThermalStatusCode::FAILURE;
        status.debugMessage = "Invalid nullptr callback";
        LOG(ERROR) << status.debugMessage;
        _hidl_cb(status);
        return Void();
    } else {
        status.code = ThermalStatusCode::SUCCESS;
    }
    bool removed = false;
    std::lock_guard<std::mutex> _lock(thermal_callback_mutex_);
    callbacks_.erase(
            std::remove_if(callbacks_.begin(), callbacks_.end(),
                           [&](const CallbackSetting& c) {
                               if (interfacesEqual(c.callback, callback)) {
                                   LOG(INFO) << "A callback has been unregistered from ThermalHAL, isFilter: "
                                             << c.is_filter_type << " Type: "
                                             << android::hardware::thermal::V2_0::toString(c.type);
                                   removed = true;
                                   return true;
                               }
                               return false;
                           }),
            callbacks_.end());
    if (!removed) {
        status.code = ThermalStatusCode::FAILURE;
        status.debugMessage = "The callback was not registered before";
        LOG(ERROR) << status.debugMessage;
    }
    _hidl_cb(status);
    return Void();
}

}  // namespace implementation
}  // namespace V2_0
}  // namespace thermal
}  // namespace hardware
}  // namespace android
