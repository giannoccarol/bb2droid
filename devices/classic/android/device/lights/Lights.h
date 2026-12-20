// SPDX-License-Identifier: Apache-2.0
// Copyright The bb2droid Authors

/* BlackBerry Classic (Q20): the binder side of the lights HAL (android.hardware.light.ILights/default). */
#pragma once

#include <aidl/android/hardware/light/BnLights.h>

namespace aidl {
namespace android {
namespace hardware {
namespace light {

class Lights : public BnLights {
    ndk::ScopedAStatus setLightState(int id, const HwLightState& state) override;
    ndk::ScopedAStatus getLights(std::vector<HwLight>* lights) override;
};

}  // namespace light
}  // namespace hardware
}  // namespace android
}  // namespace aidl
