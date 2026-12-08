// SPDX-License-Identifier: Apache-2.0
// Copyright The bb2droid Authors

/*
 * Stand-in for the HIDL headers, for the host test of the Thermal HAL only (run.sh next to this folder). It
 * declares just what Thermal.cpp and service.cpp use, under the same names, so that they can be compiled and
 * their calls exercised on the computer. It is not libhidl: no binder, no transport. Never used for the build
 * of the HAL itself (Android.bp takes the generated headers of android.hardware.thermal@2.0).
 */
#pragma once

#include <cstddef>
#include <cstdint>
#include <functional>
#include <memory>
#include <string>
#include <vector>

namespace android {

typedef int32_t status_t;
enum { OK = 0 };

template <typename T>
class sp {
  public:
    sp() {}
    sp(std::nullptr_t) {}
    sp(T* p) : p_(p) {}
    template <typename U>
    sp(const sp<U>& o) : p_(std::static_pointer_cast<T>(o.shared())) {}
    T* operator->() const { return p_.get(); }
    T* get() const { return p_.get(); }
    bool operator==(std::nullptr_t) const { return !p_; }
    bool operator!=(std::nullptr_t) const { return !!p_; }
    const std::shared_ptr<T>& shared() const { return p_; }

  private:
    std::shared_ptr<T> p_;
};

namespace hardware {

class hidl_string : public std::string {
  public:
    hidl_string() {}
    hidl_string(const char* s) : std::string(s) {}
    hidl_string& operator=(const char* s) {
        std::string::operator=(s);
        return *this;
    }
};

template <typename T>
class hidl_vec : public std::vector<T> {
  public:
    hidl_vec() {}
    hidl_vec(const std::vector<T>& v) : std::vector<T>(v) {}
};

template <typename T, size_t N>
struct hidl_array {
    T v[N];
    T& operator[](size_t i) { return v[i]; }
    const T& operator[](size_t i) const { return v[i]; }
};

template <typename T>
class Return;
template <>
class Return<void> {
  public:
    Return() {}
    bool isOk() const { return true; }
    std::string description() const { return "ok"; }
};
inline Return<void> Void() { return Return<void>(); }

}  // namespace hardware
}  // namespace android
