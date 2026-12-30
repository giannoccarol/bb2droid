/*
 * SPDX-License-Identifier: Apache-2.0
 * Copyright The bb2droid Authors
 * Copyright The LineageOS Project
 *
 * The vibrator service of the Lumia 950 (msft/cityman_mainline, vibrator/), which began as
 * davigamer987's of the OnePlus 2 (oneplus2_mainline), on Android 11's interface and on the
 * timed_output device of board-q20-vib.c instead of a force feedback input device.
 */

#include "Vibrator.h"

#include "Motor.h"

#include <android-base/logging.h>
#include <fcntl.h>
#include <unistd.h>

#include <algorithm>
#include <cmath>
#include <cstdio>
#include <initializer_list>
#include <iterator>
#include <utility>

namespace aidl {
namespace android {
namespace hardware {
namespace vibrator {

namespace {

constexpr char kEnable[] = "/sys/devices/virtual/timed_output/vibrator/enable";
constexpr char kLevel[] = "/sys/devices/virtual/timed_output/vibrator/vtg_level";

/*
 * The motor is a weight that turns, with no frequency of its own: a short pulse
 * is stronger only because it is longer. Motor.h has what it does on this phone.
 */

/* The least that can be felt */
constexpr float kMinStrength = 0.07f;
/* Weaker than this is silence */
constexpr float kNoStrength = 0.02f;
/* An amplitude that comes within this time from on() is that of the whole vibration */
constexpr int32_t kFirstAmplitudeMs = 5;
/* One vibration lasts at most 15 s, the most the kernel takes */
constexpr int32_t kMaxMs = 15000;
/* How often a strength that changes is brought up to date */
constexpr int32_t kRampStepMs = 12;

constexpr int32_t kCompositionDelayMaxMs = 10000;
constexpr int32_t kCompositionSizeMax = 256;

template <size_t N>
float interpolate(const Point (&points)[N], float at, float Point::*from, float Point::*to) {
    if (at <= points[0].*from) return points[0].*to;
    for (size_t i = 1; i < N; i++) {
        const Point &a = points[i - 1], &b = points[i];
        if (at <= b.*from)
            return a.*to + (b.*to - a.*to) * (at - a.*from) / (b.*from - a.*from);
    }
    return points[N - 1].*to;
}

int32_t pulseMs(float strength) {
    return std::lround(interpolate(kPulseMs, strength, &Point::strength, &Point::value));
}

float pulseStrength(int32_t ms) {
    return interpolate(kPulseMs, ms, &Point::value, &Point::strength);
}

/* The voltage for a steady vibration, 0 for none */
int32_t level(float strength) {
    if (strength < kNoStrength) return 0;
    return std::lround(interpolate(kVoltage, strength, &Point::strength, &Point::value));
}

bool put(int fd, int32_t value) {
    char text[12];
    const int length = snprintf(text, sizeof(text), "%d", value);
    return pwrite(fd, text, length, 0) == length;
}

using Steps = std::vector<Vibrator::Step>;

void addPulse(Steps* steps, int32_t atMs, float strength) {
    if (strength >= kNoStrength) steps->push_back({atMs, kFullLevel, pulseMs(strength), true});
}

/* A vibration that goes from a strength to another, and on to a third if there is one */
void addRamp(Steps* steps, int32_t atMs, int32_t ms, std::initializer_list<float> strengths) {
    const auto last = strengths.size() - 1;
    for (int32_t t = 0; t < ms; t += kRampStepMs) {
        const float at = float(t) * last / ms;
        const float from = strengths.begin()[size_t(at)], to = strengths.begin()[size_t(at) + 1];
        steps->push_back({atMs + t, level(from + (to - from) * (at - size_t(at))), ms, t == 0});
    }
}

/* Strength at full scale. The ones that rise or fall have a length of their own, in ms */
struct Primitive {
    CompositePrimitive id;
    float strength;
    int32_t rampMs;
};

/*
 * Weaker than on the Lumias: this motor has no brake, so what is stronger is longer, and
 * from some 60 ms on it is felt as a buzz and no longer as a click.
 */
constexpr Primitive kPrimitives[] = {
        {CompositePrimitive::NOOP, 0.0f, 0},
        {CompositePrimitive::CLICK, 0.32f, 0},
        {CompositePrimitive::THUD, 0.54f, 0},
        {CompositePrimitive::SPIN, 0.80f, 150},
        {CompositePrimitive::QUICK_RISE, 1.00f, 150},
        {CompositePrimitive::SLOW_RISE, 1.00f, 500},
        {CompositePrimitive::QUICK_FALL, 1.00f, 100},
        {CompositePrimitive::LIGHT_TICK, 0.10f, 0},
};

const Primitive* findPrimitive(CompositePrimitive id) {
    auto it = std::find_if(std::begin(kPrimitives), std::end(kPrimitives),
                           [id](const Primitive& p) { return p.id == id; });
    return it == std::end(kPrimitives) ? nullptr : it;
}

/* From the start until the motor is at rest again */
int32_t primitiveMs(const Primitive& primitive) {
    if (primitive.id == CompositePrimitive::NOOP) return 0;
    return (primitive.rampMs ?: pulseMs(primitive.strength)) + kCoastMs;
}

void addPrimitive(Steps* steps, int32_t atMs, const Primitive& primitive, float scale) {
    /* The scale starts from the least that can be felt */
    const float strength = kMinStrength + (primitive.strength - kMinStrength) * scale;
    const int32_t ms = primitive.rampMs;

    switch (primitive.id) {
        case CompositePrimitive::NOOP:
            break;
        case CompositePrimitive::SPIN:
            addRamp(steps, atMs, ms, {kMinStrength, strength, kMinStrength});
            break;
        case CompositePrimitive::QUICK_RISE:
        case CompositePrimitive::SLOW_RISE:
            addRamp(steps, atMs, ms, {kMinStrength, strength});
            break;
        case CompositePrimitive::QUICK_FALL:
            addRamp(steps, atMs, ms, {strength, kMinStrength});
            break;
        default:
            addPulse(steps, atMs, strength);
            break;
    }
}

struct Predefined {
    Effect id;
    float light;
    float medium;
    float strong;
    int32_t againMs; /* when a second pulse starts */
};

constexpr Predefined kEffects[] = {
        {Effect::CLICK, 0.12f, 0.20f, 0.32f, 0},
        {Effect::DOUBLE_CLICK, 0.12f, 0.20f, 0.32f, 130},
        {Effect::TICK, 0.08f, 0.12f, 0.20f, 0},
        {Effect::THUD, 0.32f, 0.45f, 0.54f, 0},
        {Effect::POP, 0.08f, 0.12f, 0.20f, 0},
        {Effect::HEAVY_CLICK, 0.20f, 0.32f, 0.45f, 0},
        {Effect::TEXTURE_TICK, 0.07f, 0.08f, 0.12f, 0},
};

ndk::ScopedAStatus unsupported() {
    return ndk::ScopedAStatus::fromExceptionCode(EX_UNSUPPORTED_OPERATION);
}

}  // namespace

Vibrator::Vibrator() : mThread(&Vibrator::loop, this) {}

bool Vibrator::openLocked() {
    if (mEnable.ok()) return true;

    ::android::base::unique_fd enable(open(kEnable, O_WRONLY | O_CLOEXEC));
    ::android::base::unique_fd level(open(kLevel, O_WRONLY | O_CLOEXEC));
    if (!enable.ok() || !level.ok()) {
        /* The kernel was started without q20_vib=on, or found another power chip */
        PLOG(ERROR) << "No motor";
        return false;
    }
    mEnable = std::move(enable);
    mLevel = std::move(level);
    return true;
}

/*
 * The kernel stops the motor by itself at the end of the time given to it. That time
 * counts from the write, a step's from the start of its drive.
 */
bool Vibrator::stepLocked(const Step& step) {
    const auto now = Clock::now();
    if (step.start) mDriveStart = now;
    const int32_t leftMs =
            step.driveMs -
            std::chrono::duration_cast<std::chrono::milliseconds>(now - mDriveStart).count();
    if (!step.level || leftMs <= 0) return put(mEnable.get(), 0);
    return put(mLevel.get(), step.level) && put(mEnable.get(), leftMs);
}

bool Vibrator::stopLocked() {
    if (!mEnable.ok() || put(mEnable.get(), 0)) return true;

    PLOG(ERROR) << "Can't stop the motor";
    mEnable.reset();
    return false;
}

/* The callback is told by the thread, whether the vibration came to its end or not */
void Vibrator::finishLocked() {
    if (!mVibration.running) return;
    mVibration.running = false;
    if (mVibration.callback) mCompleted.push_back(std::move(mVibration.callback));
    mChanged.notify_one();
}

ndk::ScopedAStatus Vibrator::startLocked(std::vector<Step> steps, int32_t totalMs,
                                         const std::shared_ptr<IVibratorCallback>& callback) {
    finishLocked();
    mOnMs = 0;

    size_t next = 0;
    if (!steps.empty() && steps[0].atMs == 0) {
        /* From here and not from the thread, so that a failure reaches the caller */
        for (int attempt = 0;; attempt++) {
            if (!openLocked()) return ndk::ScopedAStatus::fromExceptionCode(EX_ILLEGAL_STATE);
            if (stepLocked(steps[0])) break;
            PLOG(ERROR) << "Can't vibrate";
            mEnable.reset();
            if (attempt) return ndk::ScopedAStatus::fromExceptionCode(EX_ILLEGAL_STATE);
        }
        next = 1;
    }
    mVibration = {std::move(steps), next, totalMs, Clock::now(), callback, true};
    mChanged.notify_one();
    return ndk::ScopedAStatus::ok();
}

void Vibrator::loop() {
    std::unique_lock<std::mutex> lock(mLock);
    ::android::base::ScopedLockAssertion assumeLocked(mLock);

    for (;;) {
        if (!mCompleted.empty()) {
            auto completed = std::exchange(mCompleted, {});
            lock.unlock();
            for (const auto& callback : completed)
                if (!callback->onComplete().isOk()) LOG(ERROR) << "onComplete failed";
            lock.lock();
            continue;
        }
        if (!mVibration.running) {
            mChanged.wait(lock);
            continue;
        }

        const bool last = mVibration.next == mVibration.steps.size();
        const auto when = mVibration.start +
                          std::chrono::milliseconds(last ? mVibration.totalMs
                                                         : mVibration.steps[mVibration.next].atMs);
        if (Clock::now() < when) {
            mChanged.wait_until(lock, when);
        } else if (last) {
            finishLocked();
        } else if (!openLocked() || !stepLocked(mVibration.steps[mVibration.next++])) {
            PLOG(ERROR) << "Can't go on with the vibration";
            mEnable.reset();
            finishLocked();
        }
    }
}

ndk::ScopedAStatus Vibrator::getCapabilities(int32_t* _aidl_return) {
    *_aidl_return = IVibrator::CAP_ON_CALLBACK | IVibrator::CAP_PERFORM_CALLBACK |
                    IVibrator::CAP_AMPLITUDE_CONTROL | IVibrator::CAP_COMPOSE_EFFECTS;
    return ndk::ScopedAStatus::ok();
}

ndk::ScopedAStatus Vibrator::off() {
    std::lock_guard<std::mutex> lock(mLock);
    finishLocked();
    mOnMs = 0;
    mAmplitude = 1.0f;
    /* A pulse is longer than the time it was asked for: it ends by itself, in a moment */
    if (Clock::now() < mPulseEnd) return ndk::ScopedAStatus::ok();
    return stopLocked() ? ndk::ScopedAStatus::ok()
                        : ndk::ScopedAStatus::fromExceptionCode(EX_ILLEGAL_STATE);
}

/* on() at an amplitude: a pulse of the right length, or the right voltage for as long as asked */
Vibrator::Step Vibrator::onStep(int32_t timeoutMs, float amplitude) {
    if (timeoutMs >= kShortMs)
        return {0, level(amplitude), std::min(timeoutMs, kMaxMs), true};
    const float strength = amplitude * pulseStrength(timeoutMs + kLeadMs);
    if (strength < kNoStrength) return {0, 0, timeoutMs, true};
    return {0, kFullLevel, pulseMs(strength), true};
}

ndk::ScopedAStatus Vibrator::on(int32_t timeoutMs,
                                const std::shared_ptr<IVibratorCallback>& callback) {
    if (timeoutMs <= 0) return ndk::ScopedAStatus::fromExceptionCode(EX_ILLEGAL_ARGUMENT);

    std::lock_guard<std::mutex> lock(mLock);
    const Step step = onStep(timeoutMs, mAmplitude);
    ndk::ScopedAStatus status = startLocked({step}, timeoutMs, callback);
    if (status.isOk()) {
        mOnMs = timeoutMs;
        mPulseEnd = timeoutMs < kShortMs
                            ? Clock::now() + std::chrono::milliseconds(step.driveMs)
                            : Clock::time_point();
    }
    return status;
}

ndk::ScopedAStatus Vibrator::setAmplitude(float amplitude) {
    if (!(amplitude > 0.0f && amplitude <= 1.0f))
        return ndk::ScopedAStatus::fromExceptionCode(EX_ILLEGAL_ARGUMENT);

    std::lock_guard<std::mutex> lock(mLock);
    const float before = std::exchange(mAmplitude, amplitude);
    if (!mVibration.running || !mOnMs || !mEnable.ok()) return ndk::ScopedAStatus::ok();

    Step step = onStep(mOnMs, amplitude);
    step.start = false;
    if (mOnMs < kShortMs) {
        /*
         * The framework says how strong right after on(): that is the pulse to
         * play. Later on, along a waveform, a stronger part is a pulse of its
         * own, and a weaker one leaves the pulse under way to its end.
         */
        const auto now = Clock::now();
        const int32_t elapsedMs =
                std::chrono::duration_cast<std::chrono::milliseconds>(now - mVibration.start)
                        .count();
        auto from = mVibration.start;
        if (elapsedMs >= kFirstAmplitudeMs) {
            if (amplitude <= before) return ndk::ScopedAStatus::ok();
            step = onStep(std::max(1, mOnMs - elapsedMs), amplitude);
            from = now;
        }
        mPulseEnd = from + std::chrono::milliseconds(step.driveMs);
    }
    if (!stepLocked(step)) {
        PLOG(ERROR) << "Can't change the strength";
        return ndk::ScopedAStatus::fromExceptionCode(EX_ILLEGAL_STATE);
    }
    return ndk::ScopedAStatus::ok();
}

ndk::ScopedAStatus Vibrator::getSupportedEffects(std::vector<Effect>* _aidl_return) {
    _aidl_return->clear();
    for (const Predefined& effect : kEffects) _aidl_return->push_back(effect.id);
    return ndk::ScopedAStatus::ok();
}

ndk::ScopedAStatus Vibrator::perform(Effect id, EffectStrength strength,
                                     const std::shared_ptr<IVibratorCallback>& callback,
                                     int32_t* _aidl_return) {
    auto effect = std::find_if(std::begin(kEffects), std::end(kEffects),
                               [id](const Predefined& e) { return e.id == id; });
    if (effect == std::end(kEffects)) return unsupported();

    float level;
    switch (strength) {
        case EffectStrength::LIGHT:
            level = effect->light;
            break;
        case EffectStrength::MEDIUM:
            level = effect->medium;
            break;
        case EffectStrength::STRONG:
            level = effect->strong;
            break;
        default:
            return unsupported();
    }

    std::vector<Step> steps;
    addPulse(&steps, 0, level);
    if (effect->againMs) addPulse(&steps, effect->againMs, level);
    const int32_t totalMs = effect->againMs + pulseMs(level) + kCoastMs;

    std::lock_guard<std::mutex> lock(mLock);
    ndk::ScopedAStatus status = startLocked(std::move(steps), totalMs, callback);
    if (status.isOk()) {
        mPulseEnd = Clock::now() + std::chrono::milliseconds(pulseMs(level));
        *_aidl_return = totalMs;
    }
    return status;
}

ndk::ScopedAStatus Vibrator::setExternalControl(bool) {
    return unsupported();
}

ndk::ScopedAStatus Vibrator::getCompositionDelayMax(int32_t* _aidl_return) {
    *_aidl_return = kCompositionDelayMaxMs;
    return ndk::ScopedAStatus::ok();
}

ndk::ScopedAStatus Vibrator::getCompositionSizeMax(int32_t* _aidl_return) {
    *_aidl_return = kCompositionSizeMax;
    return ndk::ScopedAStatus::ok();
}

ndk::ScopedAStatus Vibrator::getSupportedPrimitives(std::vector<CompositePrimitive>* _aidl_return) {
    _aidl_return->clear();
    for (const Primitive& primitive : kPrimitives) _aidl_return->push_back(primitive.id);
    return ndk::ScopedAStatus::ok();
}

ndk::ScopedAStatus Vibrator::getPrimitiveDuration(CompositePrimitive id, int32_t* _aidl_return) {
    const Primitive* primitive = findPrimitive(id);
    if (!primitive) return unsupported();
    *_aidl_return = primitiveMs(*primitive);
    return ndk::ScopedAStatus::ok();
}

ndk::ScopedAStatus Vibrator::compose(const std::vector<CompositeEffect>& composite,
                                     const std::shared_ptr<IVibratorCallback>& callback) {
    if (composite.empty() || composite.size() > kCompositionSizeMax)
        return ndk::ScopedAStatus::fromExceptionCode(EX_ILLEGAL_ARGUMENT);

    std::vector<Step> steps;
    int32_t atMs = 0;
    for (const CompositeEffect& effect : composite) {
        if (effect.delayMs < 0 || effect.delayMs > kCompositionDelayMaxMs ||
            !(effect.scale >= 0.0f && effect.scale <= 1.0f))
            return ndk::ScopedAStatus::fromExceptionCode(EX_ILLEGAL_ARGUMENT);
        const Primitive* primitive = findPrimitive(effect.primitive);
        if (!primitive) return unsupported();

        atMs += effect.delayMs;
        addPrimitive(&steps, atMs, *primitive, effect.scale);
        atMs += primitiveMs(*primitive);
    }

    std::lock_guard<std::mutex> lock(mLock);
    mPulseEnd = {};
    return startLocked(std::move(steps), atMs, callback);
}

ndk::ScopedAStatus Vibrator::getSupportedAlwaysOnEffects(std::vector<Effect>* _aidl_return) {
    _aidl_return->clear();
    return ndk::ScopedAStatus::ok();
}

ndk::ScopedAStatus Vibrator::alwaysOnEnable(int32_t, Effect, EffectStrength) {
    return unsupported();
}

ndk::ScopedAStatus Vibrator::alwaysOnDisable(int32_t) {
    return unsupported();
}

}  // namespace vibrator
}  // namespace hardware
}  // namespace android
}  // namespace aidl
