// SPDX-License-Identifier: Apache-2.0
// Copyright The bb2droid Authors

/*
 * BlackBerry Classic (Q20): libshim_q20_sensorlistener, for Q20_CAMERA_HAL=donor. /vendor/lib/libshim_q20_sensorlistener.so
 *
 * libmot_sensorlistener.so (Motorola, Android 5.1; loaded in mm-qcamera-daemon as a DT_NEEDED of
 * libmmcamera_frameproc.so and libmmcamera_3a_bayer.so) was built against the SensorManager of Android 5.1, which was
 * a Singleton with a public default constructor. It imports ten symbols of that class family. On Android 11 they live
 * in libsensor.so, which the library does not name, and four of them no longer exist:
 *   Singleton<SensorManager>::sLock, Singleton<SensorManager>::sInstance  defined here
 *   SensorManager::SensorManager()                                       defined here, see below
 *   SensorManager::createEventQueue()                                    defined here: createEventQueue(String8(""), 0)
 *   SensorManager::getDefaultSensor(int), SensorEventQueue::read, enableSensor, setEventRate, disableSensor, getFd
 *                                                                        same names in Android 11's libsensor, which
 *                                                                        this shim NEEDs so that they resolve
 * BoardConfigDonor.mk loads this library through TARGET_LD_SHIM_LIBS as an extra DT_NEEDED of
 * /vendor/lib/libmot_sensorlistener.so. The LineageOS 18.1 linker puts shims before the library's own DT_NEEDED
 * (bionic linker.cpp, load_library), so these definitions are found first.
 *
 * The instance: the library's inline Singleton<SensorManager>::getInstance() reads sInstance and, when it is null,
 * allocates 36 bytes (the Android 5.1 object) and calls SensorManager::SensorManager() on them. Android 11's object is
 * larger and is only made by SensorManager::getInstanceForPackage(). So sInstance is set when this library loads, to
 * the instance of that function, and getInstance() never reaches its allocation. Setting it needs the sensor service;
 * init.q20.camera-donor.rc starts the daemon after boot completes, when the service runs, and the wait below is only
 * for a daemon restarted while system_server restarts. If the service still does not answer, the default constructor
 * stops the daemon with a message rather than building an object in a block that is too small; init starts it again.
 *
 * Adapted from: the analysis of the donor files (symbols and the 36-byte allocation); the old SensorManager shims of
 * CyanogenMod msm8960dt-common cm-13.0 and Sony huashan lineage-18.1 (libshims/gui/SensorManager.cpp), which
 * re-implement the old class instead.
 */

#include <unistd.h>

#include <binder/IServiceManager.h>
#include <log/log.h>
#include <sensor/SensorEventQueue.h>
#include <sensor/SensorManager.h>
#include <utils/Mutex.h>
#include <utils/Singleton.h>
#include <utils/String16.h>
#include <utils/String8.h>

namespace {

// How long the library's load waits for the sensor service: 100 tries 100 ms apart.
constexpr int kWaitTries = 100;
constexpr useconds_t kWaitStepUs = 100000;

android::SensorManager* presetInstance()
{
    const android::String16 service("sensorservice");
    for (int i = 0; i < kWaitTries; i++) {
        if (android::defaultServiceManager()->checkService(service) != nullptr) {
            // The op package name the sensor service records for this client.
            return &android::SensorManager::getInstanceForPackage(android::String16("mm-qcamera-daemon"));
        }
        usleep(kWaitStepUs);
    }
    ALOGE("the sensor service did not answer within %d ms: libmot_sensorlistener gets no SensorManager",
          kWaitTries * static_cast<int>(kWaitStepUs / 1000));
    return nullptr;
}

}  // namespace

namespace android {

// The two statics of the library's inline Singleton<SensorManager>::getInstance(). Android 11's SensorManager is not
// a Singleton, so nothing else defines them.
template <>
Mutex Singleton<SensorManager>::sLock(Mutex::PRIVATE);
template <>
SensorManager* Singleton<SensorManager>::sInstance = presetInstance();

}  // namespace android

// The definitions below carry the Android 5.1 mangled names directly: Android 11's class does not declare these
// members. ARM EABI: "this" in r0 for the constructor; for createEventQueue() the returned sp<> is written through the
// hidden result pointer in r0 and "this" comes in r1, which is what a free function with that signature receives.
#pragma clang diagnostic push
#pragma clang diagnostic ignored "-Wreturn-type-c-linkage"

// android::SensorManager::SensorManager()
extern "C" __attribute__((visibility("default"))) void _ZN7android13SensorManagerC1Ev(void* self)
{
    LOG_ALWAYS_FATAL("libmot_sensorlistener built a SensorManager at %p: the sensor service was not there when "
                     "libshim_q20_sensorlistener loaded (see logcat above); the daemon stops and init restarts it",
                     self);
}

// android::sp<android::SensorEventQueue> android::SensorManager::createEventQueue()
extern "C" __attribute__((visibility("default"))) android::sp<android::SensorEventQueue>
_ZN7android13SensorManager16createEventQueueEv(android::SensorManager* self)
{
    return self->createEventQueue(android::String8(""), 0);
}

#pragma clang diagnostic pop
