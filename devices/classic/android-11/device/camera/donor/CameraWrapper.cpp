// SPDX-License-Identifier: Apache-2.0
// Copyright (C) 2012-2016 The CyanogenMod Project
// Copyright (C) 2017-2020 The LineageOS Project
// Copyright The bb2droid Authors

/*
 * BlackBerry Classic (Q20): camera.msm8960, the HAL1 wrapper of Q20_CAMERA_HAL=donor. /vendor/lib/hw/camera.msm8960.so
 *
 * hw_get_module("camera") finds it through ro.hardware.camera=msm8960 (camera/donor/camera-donor.prop). It wraps
 * Motorola's HAL1 camera.vendor.msm8960.so (Moto X 2013, Android 5.1), found with
 * hw_get_module_by_class("camera", "vendor"), and runs inside cameraserver through the passthrough legacy provider
 * (camera/donor/donor.mk has the whole chain).
 *
 * Adapted from:
 *   - LineageOS android_device_sony_huashan, lineage-18.1 ecddb29fe764, camera/CameraWrapper.cpp: the wrapper
 *     structure on Android 11 and the wait for the sensor service before the vendor open;
 *   - CyanogenMod android_device_motorola_msm8960dt-common, cm-13.0 d3f86be37fa0, camera/CameraWrapper.cpp: the
 *     fix-up for this vendor HAL (video stabilisation forced off) and the direct pass-through of the callbacks.
 * Sony's parameter mappings (sony-iso, sony-is, ...) are left out: Motorola's HAL uses the AOSP keys.
 *
 * What it adds for the Classic:
 *   - Module API 2.4 with the torch of camera/torch.c (the kernel's /sys/class/leds/torch, as camera.q20 of the torch
 *     build), so that the Quick Settings tile switches it without opening the camera. The vendor HAL's own flash path
 *     cannot work here: it drives Motorola's flash through the daemon and the kernel's camera flash commands, and the
 *     Classic's flash chip is driven by the q20-torch kernel driver alone. Each camera keeps device API 1.0: for a
 *     module of API 2.0 or later the provider takes device_version from get_camera_info and ignores the static
 *     characteristics below device API 3.0 (CameraModule::getCameraInfo, LegacyCameraProviderImpl_2_4::
 *     checkCameraVersion of lineage-18.1).
 *   - flash-mode for the torch camera handled here: supported values "off,torch" (cameraserver's HAL1 device reports a
 *     flash unit when the list holds "torch": CameraProviderManager DeviceInfo1), flash-mode=torch from an app
 *     (video light) switches the torch node, and the key is not passed to the vendor HAL. Photo flash (on, auto) is
 *     not offered.
 *   - The torch states the module API asks for: NOT_AVAILABLE while a device of the torch camera is open (a camera
 *     that opens takes over its flash unit; the torch goes off first), AVAILABLE_OFF after it closes.
 * Return values of set_torch_mode() follow camera.c: only -EINVAL, -EBUSY and -EUSERS, the ones the framework turns
 * into exceptions that the flashlight tile catches.
 *
 * Log tag camera.msm8960 (logcat -s camera.msm8960); define LOG_PARAMETERS to log the parameters before and after
 * the fix-ups.
 */

// #define LOG_NDEBUG 0
// #define LOG_PARAMETERS

#include <errno.h>
#include <pthread.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include <camera/CameraParameters.h>
#include <hardware/camera.h>
#include <hardware/hardware.h>
#include <log/log.h>
#include <sensor/Sensor.h>
#include <sensor/SensorManager.h>
#include <utils/Mutex.h>
#include <utils/String16.h>
#include <utils/String8.h>

#include "torch.h"

using android::CameraParameters;
using android::Mutex;
using android::String16;
using android::String8;

namespace {

/* ------------------------------------------------------------------------------------------------ state */

// Guards everything below. Never held while calling into the framework's callbacks.
Mutex gLock;
camera_module_t *gVendor;                         // Motorola's module, once loaded
const camera_module_callbacks_t *gCallbacks;      // from set_callbacks (module API 2.1+)

pthread_once_t gTorchOnce = PTHREAD_ONCE_INIT;
struct q20_torch *gTorch;                         // NULL: no torch node (or no back camera): no torch
int gTorchCamera = -1;                            // id of the vendor HAL's first back-facing camera
char gTorchCameraName[12];                        // the same id as the framework's camera id string
int gTorchCameraOpen;                             // open devices of that camera (0 or 1 in practice)
bool gTorchByParams;                              // switched on through flash-mode=torch of an open device

struct WrapperDevice {
    camera_device_t base;                         // must stay first: the framework sees this
    int id;
    camera_device_t *vendor;
    bool released;
};

WrapperDevice *wrapper(struct camera_device *device)
{
    return reinterpret_cast<WrapperDevice *>(device);
}

#define VENDOR_CALL(device, func, ...) \
    (wrapper(device)->vendor->ops->func(wrapper(device)->vendor, ##__VA_ARGS__))

// Called with gLock held.
int checkVendorModuleLocked()
{
    if (gVendor != nullptr)
        return 0;
    int rc = hw_get_module_by_class("camera", "vendor", (const hw_module_t **)&gVendor);
    if (rc != 0) {
        ALOGE("cannot load the vendor camera module camera.vendor.msm8960: %d", rc);
        gVendor = nullptr;
    }
    return rc;
}

int checkVendorModule()
{
    Mutex::Autolock lock(gLock);
    return checkVendorModuleLocked();
}

/* ------------------------------------------------------------------------------------------------ torch */

void reportTorch(int status)
{
    const camera_module_callbacks_t *callbacks;
    {
        Mutex::Autolock lock(gLock);
        callbacks = gCallbacks;
    }
    if (callbacks != nullptr && callbacks->torch_mode_status_change != nullptr)
        callbacks->torch_mode_status_change(callbacks, gTorchCameraName, status);
}

// From torch.c's report thread, never from inside q20_torch_set().
void onTorchChange(void * /* ctx */, int on)
{
    {
        Mutex::Autolock lock(gLock);
        if (gTorchCameraOpen > 0)
            return;                               // NOT_AVAILABLE while the camera is open; closing reports OFF
    }
    reportTorch(on ? TORCH_MODE_STATUS_AVAILABLE_ON : TORCH_MODE_STATUS_AVAILABLE_OFF);
}

void setupTorch()
{
    int count, rc;

    if (checkVendorModule() != 0)
        return;
    count = gVendor->get_number_of_cameras();
    for (int i = 0; i < count; i++) {
        struct camera_info info;
        memset(&info, 0, sizeof(info));
        if (gVendor->get_camera_info(i, &info) == 0 && info.facing == CAMERA_FACING_BACK) {
            gTorchCamera = i;
            break;
        }
    }
    if (gTorchCamera < 0) {
        ALOGI("the vendor HAL lists no back camera (%d cameras): no torch", count);
        return;
    }
    snprintf(gTorchCameraName, sizeof(gTorchCameraName), "%d", gTorchCamera);
    rc = q20_torch_open(&gTorch, Q20_TORCH_NODE, onTorchChange, nullptr);
    if (rc == -ENOENT)
        ALOGI("no torch node %s (a kernel without q20_torch=on): no torch", Q20_TORCH_NODE);
    else if (rc < 0)
        ALOGE("torch node %s: %s: no torch", Q20_TORCH_NODE, strerror(-rc));
    else
        ALOGI("camera %d: flash unit = the torch at %s", gTorchCamera, Q20_TORCH_NODE);
}

bool haveTorch()
{
    pthread_once(&gTorchOnce, setupTorch);
    return gTorch != nullptr;
}

bool isTorchCamera(int id)
{
    return haveTorch() && id == gTorchCamera;
}

/* ------------------------------------------------------------------------------------------------ parameters */

char *fixupGetParams(int id, const char *settings)
{
    CameraParameters params;
    params.unflatten(String8(settings));

#if defined(LOG_PARAMETERS)
    ALOGI("%s: original parameters:", __FUNCTION__);
    params.dump();
#endif

    if (isTorchCamera(id)) {
        bool lit;
        {
            Mutex::Autolock lock(gLock);
            lit = gTorchByParams;
        }
        params.set(CameraParameters::KEY_SUPPORTED_FLASH_MODES, "off,torch");
        params.set(CameraParameters::KEY_FLASH_MODE,
                   lit ? CameraParameters::FLASH_MODE_TORCH : CameraParameters::FLASH_MODE_OFF);
    }

#if defined(LOG_PARAMETERS)
    ALOGI("%s: fixed parameters:", __FUNCTION__);
    params.dump();
#endif

    return strdup(params.flatten().string());
}

char *fixupSetParams(int id, const char *settings)
{
    CameraParameters params;
    params.unflatten(String8(settings));

#if defined(LOG_PARAMETERS)
    ALOGI("%s: original parameters:", __FUNCTION__);
    params.dump();
#endif

    // Motorola's fix-up (CyanogenMod msm8960dt-common): the vendor HAL's video stabilisation stays off.
    params.set(CameraParameters::KEY_VIDEO_STABILIZATION, CameraParameters::FALSE);

    // The flash belongs to the torch node, not to the vendor HAL (see the top of this file).
    if (isTorchCamera(id)) {
        const char *mode = params.get(CameraParameters::KEY_FLASH_MODE);
        bool want = mode != nullptr && strcmp(mode, CameraParameters::FLASH_MODE_TORCH) == 0;
        Mutex::Autolock lock(gLock);
        if (want != gTorchByParams) {
            if (q20_torch_set(gTorch, want) == 0)
                gTorchByParams = want;
            else
                ALOGW("flash-mode=%s: the kernel refused the torch", mode ? mode : "(none)");
        }
        params.remove(CameraParameters::KEY_FLASH_MODE);
    }

#if defined(LOG_PARAMETERS)
    ALOGI("%s: fixed parameters:", __FUNCTION__);
    params.dump();
#endif

    return strdup(params.flatten().string());
}

/* ------------------------------------------------------------------------------------------------ device ops */

int setPreviewWindow(struct camera_device *device, struct preview_stream_ops *window)
{
    if (device == nullptr)
        return -EINVAL;
    return VENDOR_CALL(device, set_preview_window, window);
}

// Passed through unchanged (as the Motorola wrapper does): the vendor calls the framework directly, with its own
// user pointer, so several devices need no shared state here.
void setCallbacks(struct camera_device *device, camera_notify_callback notify_cb, camera_data_callback data_cb,
                  camera_data_timestamp_callback data_cb_timestamp, camera_request_memory get_memory, void *user)
{
    if (device == nullptr)
        return;
    VENDOR_CALL(device, set_callbacks, notify_cb, data_cb, data_cb_timestamp, get_memory, user);
}

void enableMsgType(struct camera_device *device, int32_t msg_type)
{
    if (device != nullptr)
        VENDOR_CALL(device, enable_msg_type, msg_type);
}

void disableMsgType(struct camera_device *device, int32_t msg_type)
{
    if (device != nullptr)
        VENDOR_CALL(device, disable_msg_type, msg_type);
}

int msgTypeEnabled(struct camera_device *device, int32_t msg_type)
{
    if (device == nullptr)
        return 0;
    return VENDOR_CALL(device, msg_type_enabled, msg_type);
}

int startPreview(struct camera_device *device)
{
    if (device == nullptr)
        return -EINVAL;
    return VENDOR_CALL(device, start_preview);
}

void stopPreview(struct camera_device *device)
{
    if (device != nullptr)
        VENDOR_CALL(device, stop_preview);
}

int previewEnabled(struct camera_device *device)
{
    if (device == nullptr)
        return -EINVAL;
    return VENDOR_CALL(device, preview_enabled);
}

int storeMetaDataInBuffers(struct camera_device *device, int enable)
{
    if (device == nullptr)
        return -EINVAL;
    return VENDOR_CALL(device, store_meta_data_in_buffers, enable);
}

int startRecording(struct camera_device *device)
{
    if (device == nullptr)
        return -EINVAL;
    return VENDOR_CALL(device, start_recording);
}

void stopRecording(struct camera_device *device)
{
    if (device != nullptr)
        VENDOR_CALL(device, stop_recording);
}

int recordingEnabled(struct camera_device *device)
{
    if (device == nullptr)
        return -EINVAL;
    return VENDOR_CALL(device, recording_enabled);
}

void releaseRecordingFrame(struct camera_device *device, const void *opaque)
{
    if (device != nullptr)
        VENDOR_CALL(device, release_recording_frame, opaque);
}

int autoFocus(struct camera_device *device)
{
    if (device == nullptr)
        return -EINVAL;
    return VENDOR_CALL(device, auto_focus);
}

int cancelAutoFocus(struct camera_device *device)
{
    if (device == nullptr)
        return -EINVAL;
    return VENDOR_CALL(device, cancel_auto_focus);
}

int takePicture(struct camera_device *device)
{
    if (device == nullptr)
        return -EINVAL;
    return VENDOR_CALL(device, take_picture);
}

int cancelPicture(struct camera_device *device)
{
    if (device == nullptr)
        return -EINVAL;
    return VENDOR_CALL(device, cancel_picture);
}

int setParameters(struct camera_device *device, const char *params)
{
    if (device == nullptr || params == nullptr)
        return -EINVAL;
    char *fixed = fixupSetParams(wrapper(device)->id, params);
    if (fixed == nullptr)
        return -ENOMEM;
    int rc = VENDOR_CALL(device, set_parameters, fixed);
    free(fixed);
    return rc;
}

char *getParameters(struct camera_device *device)
{
    if (device == nullptr)
        return nullptr;
    char *params = VENDOR_CALL(device, get_parameters);
    if (params == nullptr)
        return nullptr;
    char *fixed = fixupGetParams(wrapper(device)->id, params);
    VENDOR_CALL(device, put_parameters, params);
    return fixed;
}

// Frees what getParameters() returned (our strdup, not the vendor's buffer).
void putParameters(struct camera_device * /* device */, char *params)
{
    free(params);
}

int sendCommand(struct camera_device *device, int32_t cmd, int32_t arg1, int32_t arg2)
{
    if (device == nullptr)
        return -EINVAL;
    return VENDOR_CALL(device, send_command, cmd, arg1, arg2);
}

void release(struct camera_device *device)
{
    if (device == nullptr)
        return;
    VENDOR_CALL(device, release);
    wrapper(device)->released = true;
}

int dump(struct camera_device *device, int fd)
{
    if (device == nullptr)
        return -EINVAL;
    return VENDOR_CALL(device, dump, fd);
}

/* ------------------------------------------------------------------------------------------------ open, close */

// Huashan's wait, kept: the camera blocks until the sensor service is up and could miss the V4L events the vendor
// HAL raises meanwhile. Motorola's HAL itself uses the sensor manager (ASensorManager_*), and so do the daemon's
// libmot_sensorlistener users. It also leaves the daemon time to create its socket after the restart of
// cameraserver (init.q20.camera-donor.rc).
bool canTalkToSensorManager()
{
    android::SensorManager &sensorManager(android::SensorManager::getInstanceForPackage(String16("camera")));
    android::Sensor const *const *sensorList;
    return sensorManager.getSensorList(&sensorList) >= 0;
}

int deviceClose(hw_device_t *device)
{
    if (device == nullptr)
        return -EINVAL;
    WrapperDevice *dev = reinterpret_cast<WrapperDevice *>(device);

    if (!dev->released) {
        ALOGI("camera %d: released at close", dev->id);
        dev->vendor->ops->release(dev->vendor);
        dev->released = true;
    }
    dev->vendor->common.close(reinterpret_cast<hw_device_t *>(dev->vendor));

    bool reportOff = false;
    if (isTorchCamera(dev->id)) {
        Mutex::Autolock lock(gLock);
        if (gTorchByParams) {
            q20_torch_set(gTorch, 0);
            gTorchByParams = false;
        }
        if (--gTorchCameraOpen == 0)
            reportOff = true;
    }
    if (reportOff)
        reportTorch(TORCH_MODE_STATUS_AVAILABLE_OFF);

    ALOGI("camera %d: closed", dev->id);
    free(dev->base.ops);
    free(dev);
    return 0;
}

int deviceOpen(const hw_module_t *module, const char *name, hw_device_t **device)
{
    WrapperDevice *dev = nullptr;
    camera_device_ops_t *ops = nullptr;
    int id, count, rc;
    bool torchCamera;

    if (device != nullptr)
        *device = nullptr;
    if (name == nullptr || device == nullptr || checkVendorModule() != 0)
        return -EINVAL;

    if (!canTalkToSensorManager()) {
        ALOGW("waiting for the sensor service failed");
        return -ENODEV;
    }

    id = atoi(name);
    count = gVendor->get_number_of_cameras();
    if (id < 0 || id >= count) {
        ALOGE("camera id %d out of range (the vendor HAL has %d)", id, count);
        return -EINVAL;
    }

    // A camera that opens takes over its flash unit: the torch goes off and stays unavailable until it closes.
    torchCamera = isTorchCamera(id);
    if (torchCamera) {
        bool first;
        {
            Mutex::Autolock lock(gLock);
            first = gTorchCameraOpen++ == 0;
            if (q20_torch_is_on(gTorch))
                q20_torch_set(gTorch, 0);
            gTorchByParams = false;
        }
        if (first)
            reportTorch(TORCH_MODE_STATUS_NOT_AVAILABLE);
    }

    dev = static_cast<WrapperDevice *>(calloc(1, sizeof(*dev)));
    ops = static_cast<camera_device_ops_t *>(calloc(1, sizeof(*ops)));
    if (dev == nullptr || ops == nullptr) {
        rc = -ENOMEM;
        goto fail;
    }
    dev->id = id;

    rc = gVendor->common.methods->open(reinterpret_cast<const hw_module_t *>(gVendor), name,
                                       reinterpret_cast<hw_device_t **>(&dev->vendor));
    if (rc != 0) {
        ALOGE("camera %d: vendor open failed: %d (is mm-qcamera-daemon running?)", id, rc);
        goto fail;
    }

    dev->base.common.tag = HARDWARE_DEVICE_TAG;
    dev->base.common.version = CAMERA_DEVICE_API_VERSION_1_0;
    dev->base.common.module = const_cast<hw_module_t *>(module);
    dev->base.common.close = deviceClose;
    dev->base.ops = ops;

    ops->set_preview_window = setPreviewWindow;
    ops->set_callbacks = setCallbacks;
    ops->enable_msg_type = enableMsgType;
    ops->disable_msg_type = disableMsgType;
    ops->msg_type_enabled = msgTypeEnabled;
    ops->start_preview = startPreview;
    ops->stop_preview = stopPreview;
    ops->preview_enabled = previewEnabled;
    ops->store_meta_data_in_buffers = storeMetaDataInBuffers;
    ops->start_recording = startRecording;
    ops->stop_recording = stopRecording;
    ops->recording_enabled = recordingEnabled;
    ops->release_recording_frame = releaseRecordingFrame;
    ops->auto_focus = autoFocus;
    ops->cancel_auto_focus = cancelAutoFocus;
    ops->take_picture = takePicture;
    ops->cancel_picture = cancelPicture;
    ops->set_parameters = setParameters;
    ops->get_parameters = getParameters;
    ops->put_parameters = putParameters;
    ops->send_command = sendCommand;
    ops->release = release;
    ops->dump = dump;

    *device = &dev->base.common;
    ALOGI("camera %d: opened", id);
    return 0;

fail:
    free(ops);
    free(dev);
    if (torchCamera) {
        bool last;
        {
            Mutex::Autolock lock(gLock);
            last = --gTorchCameraOpen == 0;
        }
        if (last)
            reportTorch(TORCH_MODE_STATUS_AVAILABLE_OFF);
    }
    return rc;
}

/* ------------------------------------------------------------------------------------------------ module */

int getNumberOfCameras()
{
    if (checkVendorModule() != 0)
        return 0;
    return gVendor->get_number_of_cameras();
}

int getCameraInfo(int camera_id, struct camera_info *info)
{
    if (info == nullptr || checkVendorModule() != 0)
        return -EINVAL;
    memset(info, 0, sizeof(*info));
    int rc = gVendor->get_camera_info(camera_id, info);
    // A HAL1 device behind a module of API 2.4: the provider reads device_version and, below 3.0, nothing else of
    // the API 2 fields. The vendor module (API 1.0) does not fill them.
    info->device_version = CAMERA_DEVICE_API_VERSION_1_0;
    info->static_camera_characteristics = nullptr;
    info->resource_cost = 100;
    info->conflicting_devices = nullptr;
    info->conflicting_devices_length = 0;
    return rc;
}

int setCallbacksModule(const camera_module_callbacks_t *callbacks)
{
    Mutex::Autolock lock(gLock);
    gCallbacks = callbacks;
    return 0;
}

int setTorchMode(const char *camera_id, bool enabled)
{
    if (camera_id == nullptr || !haveTorch() || strcmp(camera_id, gTorchCameraName) != 0)
        return -EINVAL;
    {
        Mutex::Autolock lock(gLock);
        if (gTorchCameraOpen > 0)
            return -EBUSY;
    }
    return q20_torch_set(gTorch, enabled) == 0 ? 0 : -EUSERS;
}

int initModule()
{
    haveTorch();
    return 0;
}

struct hw_module_methods_t gModuleMethods = {
    .open = deviceOpen,
};

}  // namespace

camera_module_t HAL_MODULE_INFO_SYM __attribute__((visibility("default"))) = {
    .common = {
        .tag = HARDWARE_MODULE_TAG,
        .module_api_version = CAMERA_MODULE_API_VERSION_2_4,
        .hal_api_version = HARDWARE_HAL_API_VERSION,
        .id = CAMERA_HARDWARE_MODULE_ID,
        .name = "BlackBerry Classic camera wrapper (Motorola HAL1)",
        .author = "The bb2droid Authors",
        .methods = &gModuleMethods,
        .dso = nullptr,
        .reserved = {0},
    },
    .get_number_of_cameras = getNumberOfCameras,
    .get_camera_info = getCameraInfo,
    .set_callbacks = setCallbacksModule,
    .get_vendor_tag_ops = nullptr,
    .open_legacy = nullptr,
    .set_torch_mode = setTorchMode,
    .init = initModule,
    .get_physical_camera_info = nullptr,
    .is_stream_combination_supported = nullptr,
    .notify_device_state_change = nullptr,
    .reserved = {nullptr, nullptr},
};
