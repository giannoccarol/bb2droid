/*
 * SPDX-License-Identifier: Apache-2.0
 * Copyright The bb2droid Authors
 *
 * BlackBerry Classic (Q20): Thermal HAL 2.0 service. The same start-up as
 * hardware/interfaces/thermal/2.0/default/service.cpp (AOSP).
 */
#define LOG_TAG "android.hardware.thermal@2.0-service.classic"

#include <android-base/logging.h>
#include <hidl/HidlTransportSupport.h>

#include "Thermal.h"

using ::android::OK;
using ::android::status_t;
using ::android::hardware::configureRpcThreadpool;
using ::android::hardware::joinRpcThreadpool;
using ::android::hardware::thermal::V2_0::IThermal;
using ::android::hardware::thermal::V2_0::implementation::Thermal;

int main(int /* argc */, char** /* argv */) {
    android::sp<IThermal> service = new Thermal();

    configureRpcThreadpool(1, true /* callerWillJoin */);
    status_t status = service->registerAsService();
    if (status != OK) {
        LOG(ERROR) << "Could not register the Thermal HAL (" << status << ")";
        return 1;
    }
    LOG(INFO) << "Thermal HAL started";
    joinRpcThreadpool();
    LOG(ERROR) << "Thermal HAL left the thread pool";
    return 1;
}
