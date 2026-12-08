// SPDX-License-Identifier: Apache-2.0
// Copyright The bb2droid Authors
// Stand-in for <hidl/HidlTransportSupport.h>, for the host test of the Thermal HAL only (see hidl/Status.h).
#pragma once

#include <hidl/Status.h>

namespace android {
namespace hardware {

template <typename A, typename B>
bool interfacesEqual(const sp<A>& a, const sp<B>& b) {
    return a.get() == b.get();
}
inline void configureRpcThreadpool(size_t, bool) {}
inline void joinRpcThreadpool() {}

}  // namespace hardware
}  // namespace android
