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
 * The motor of the BlackBerry Classic, as its motion sensor feels it with the phone on a
 * table. Strengths go up to 1, the peak acceleration at full speed. First guesses, to be measured.
 */
struct Point {
    float strength;
    float value;
};

/* How long the motor is driven for a pulse, in ms */
constexpr Point kPulseMs[] = {
        {0.00f, 0}, {0.05f, 16}, {0.14f, 24}, {0.32f, 32}, {0.64f, 45}, {1.00f, 60},
};
/* The voltage of a steady vibration, in tenths of a volt */
constexpr Point kVoltage[] = {
        {0.70f, 25}, {1.00f, 30},
};
/* What a pulse is driven with: BB10's highest */
constexpr int32_t kFullLevel = 30;

/* How long the motor takes to stop after a pulse: nothing brakes it */
constexpr int32_t kCoastMs = 40;
/* Vibrations shorter than this never reach the speed they ask for: they are pulses */
constexpr int32_t kShortMs = 60;
/* What the motor needs before it is felt at all, added to the pulses asked by length */
constexpr int32_t kLeadMs = 12;

}  // namespace vibrator
}  // namespace hardware
}  // namespace android
}  // namespace aidl
