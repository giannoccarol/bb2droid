// SPDX-License-Identifier: Apache-2.0
// Copyright The bb2droid Authors
// Stand-in for the generated header of IThermal 2.0, for the host test of the Thermal HAL only (see
// hidl/Status.h). The methods and callback signatures of hardware/interfaces/thermal/1.0 and 2.0 IThermal.hal.
#pragma once

#include <android/hardware/thermal/2.0/IThermalChangedCallback.h>

#include <functional>

namespace android {
namespace hardware {
namespace thermal {
namespace V2_0 {

struct IThermal {
    virtual ~IThermal() {}
    using getTemperatures_cb = std::function<void(const V1_0::ThermalStatus&, const hidl_vec<V1_0::Temperature>&)>;
    using getCpuUsages_cb = std::function<void(const V1_0::ThermalStatus&, const hidl_vec<V1_0::CpuUsage>&)>;
    using getCoolingDevices_cb = std::function<void(const V1_0::ThermalStatus&, const hidl_vec<V1_0::CoolingDevice>&)>;
    using getCurrentTemperatures_cb = std::function<void(const V1_0::ThermalStatus&, const hidl_vec<Temperature>&)>;
    using getTemperatureThresholds_cb =
            std::function<void(const V1_0::ThermalStatus&, const hidl_vec<TemperatureThreshold>&)>;
    using registerThermalChangedCallback_cb = std::function<void(const V1_0::ThermalStatus&)>;
    using unregisterThermalChangedCallback_cb = std::function<void(const V1_0::ThermalStatus&)>;
    using getCurrentCoolingDevices_cb = std::function<void(const V1_0::ThermalStatus&, const hidl_vec<CoolingDevice>&)>;

    virtual Return<void> getTemperatures(getTemperatures_cb _hidl_cb) = 0;
    virtual Return<void> getCpuUsages(getCpuUsages_cb _hidl_cb) = 0;
    virtual Return<void> getCoolingDevices(getCoolingDevices_cb _hidl_cb) = 0;
    virtual Return<void> getCurrentTemperatures(bool filterType, TemperatureType type,
                                                getCurrentTemperatures_cb _hidl_cb) = 0;
    virtual Return<void> getTemperatureThresholds(bool filterType, TemperatureType type,
                                                  getTemperatureThresholds_cb _hidl_cb) = 0;
    virtual Return<void> registerThermalChangedCallback(const sp<IThermalChangedCallback>& callback,
                                                        bool filterType, TemperatureType type,
                                                        registerThermalChangedCallback_cb _hidl_cb) = 0;
    virtual Return<void> unregisterThermalChangedCallback(const sp<IThermalChangedCallback>& callback,
                                                          unregisterThermalChangedCallback_cb _hidl_cb) = 0;
    virtual Return<void> getCurrentCoolingDevices(bool filterType, CoolingType type,
                                                  getCurrentCoolingDevices_cb _hidl_cb) = 0;
    status_t registerAsService() { return OK; }
};

}  // namespace V2_0
}  // namespace thermal
}  // namespace hardware
}  // namespace android
