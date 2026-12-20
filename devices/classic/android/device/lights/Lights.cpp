// SPDX-License-Identifier: Apache-2.0
// Copyright The bb2droid Authors

/*
 * BlackBerry Classic (Q20): the binder side of the lights HAL. Every light has its LightType number as its id
 * (LightsService of 12L finds the system lights by id). What a request does: q20_lights.h.
 */
#include "Lights.h"

#include <errno.h>

#include "q20_lights.h"

namespace aidl {
namespace android {
namespace hardware {
namespace light {

ndk::ScopedAStatus Lights::setLightState(int id, const HwLightState& state) {
    struct q20_light_state request;

    request.color = static_cast<uint32_t>(state.color);
    request.flash = static_cast<int>(state.flashMode);
    request.on_ms = state.flashOnMs;
    request.off_ms = state.flashOffMs;
    // A write that failed (a kernel without the node) is logged by q20_lights.c and is no error here, as with
    // lights.msm8960: the framework would log one for every brightness step.
    if (q20_lights_set(id, &request) == -EINVAL) {
        return ndk::ScopedAStatus::fromExceptionCode(EX_UNSUPPORTED_OPERATION);
    }
    return ndk::ScopedAStatus::ok();
}

ndk::ScopedAStatus Lights::getLights(std::vector<HwLight>* lights) {
    for (int i = 0; i < q20_lights_count; i++) {
        HwLight light;

        light.id = q20_lights_types[i];
        light.ordinal = 0;
        light.type = static_cast<LightType>(q20_lights_types[i]);
        lights->push_back(light);
    }
    return ndk::ScopedAStatus::ok();
}

}  // namespace light
}  // namespace hardware
}  // namespace android
}  // namespace aidl
