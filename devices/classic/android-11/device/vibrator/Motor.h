/*
 * SPDX-License-Identifier: Apache-2.0
 * Copyright The bb2droid Authors
 */

#pragma once

#include <cstdint>

namespace aidl {
namespace android {
namespace hardware {
namespace vibrator {

/*
 * The motor of the BlackBerry Classic, as its motion sensor felt it on 2026-12-30 with the
 * phone on a table (docs/hardware/vibration.md). Strength 1 is a peak of 1 g, what the motor
 * gives at full speed.
 */
struct Point {
    float strength;
    float value;
};

/* How long the motor is driven for a pulse, in ms. Below 20 ms nothing is felt at all */
constexpr Point kPulseMs[] = {
        {0.00f, 0},  {0.04f, 20}, {0.07f, 24}, {0.09f, 28}, {0.15f, 32}, {0.24f, 38},
        {0.36f, 45}, {0.54f, 55}, {0.69f, 70}, {0.83f, 90}, {1.00f, 120},
};
/* The voltage of a steady vibration, in tenths of a volt */
constexpr Point kVoltage[] = {
        {0.78f, 25}, {0.83f, 26}, {0.87f, 27}, {0.91f, 28}, {0.94f, 29}, {0.97f, 30},
};
/* What a pulse is driven with: BB10's highest */
constexpr int32_t kFullLevel = 30;

/* How long the motor is still felt after a pulse: nothing brakes it */
constexpr int32_t kCoastMs = 40;
/* Vibrations shorter than this never reach the speed they ask for: they are pulses */
constexpr int32_t kShortMs = 90;
/* What the motor needs before it is felt at all, added to the pulses asked by length */
constexpr int32_t kLeadMs = 20;

}  // namespace vibrator
}  // namespace hardware
}  // namespace android
}  // namespace aidl
