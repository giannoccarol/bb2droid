// SPDX-License-Identifier: Apache-2.0
// Copyright The bb2droid Authors
/*
 * Host shim for <cutils/properties.h>: property reads come from the environment
 * (BB2_PROP_<key>), so a test can drive ro.hardware.camera and friends. The
 * implementations live in stubs.c.
 */
#ifndef SHIM_CUTILS_PROPERTIES_H_
#define SHIM_CUTILS_PROPERTIES_H_

#include <stdint.h>

#define PROPERTY_VALUE_MAX 92

#ifdef __cplusplus
extern "C" {
#endif

int property_get(const char* key, char* value, const char* default_value);
int8_t property_get_bool(const char* key, int8_t default_value);
int32_t property_get_int32(const char* key, int32_t default_value);

#ifdef __cplusplus
}
#endif

#endif /* SHIM_CUTILS_PROPERTIES_H_ */