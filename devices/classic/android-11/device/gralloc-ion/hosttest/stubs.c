// SPDX-License-Identifier: Apache-2.0
// Copyright The bb2droid Authors
/*
 * Implementations of the shimmed property API: every lookup reads the
 * environment variable BB2_PROP_<key>; missing means "not set" and the caller's
 * default applies, exactly like an unset property on the device.
 */
#define _GNU_SOURCE
#include <cutils/properties.h>
#include <errno.h>
#include <stdlib.h>
#include <string.h>

#define PROP_ENV_PREFIX "BB2_PROP_"

static const char* prop_env(const char* key)
{
    size_t n = strlen(PROP_ENV_PREFIX) + strlen(key) + 1;
    char* name = (char*)malloc(n);
    if (!name)
        return NULL;
    memcpy(name, PROP_ENV_PREFIX, strlen(PROP_ENV_PREFIX));
    strcpy(name + strlen(PROP_ENV_PREFIX), key);
    const char* v = getenv(name);
    free(name);
    return v;
}

int property_get(const char* key, char* value, const char* default_value)
{
    const char* v = prop_env(key);
    if (!v || !*v) {
        if (!default_value)
            value[0] = '\0';
        else {
            strncpy(value, default_value, 92);
            value[91] = '\0';
        }
    } else {
        strncpy(value, v, 92);
        value[91] = '\0';
    }
    return (int)strlen(value);
}

int8_t property_get_bool(const char* key, int8_t default_value)
{
    const char* v = prop_env(key);
    if (!v || !*v)
        return default_value;
    return (strcmp(v, "1") == 0 || strcasecmp(v, "y") == 0 ||
            strcasecmp(v, "yes") == 0 || strcasecmp(v, "true") == 0 ||
            strcasecmp(v, "on") == 0);
}

int32_t property_get_int32(const char* key, int32_t default_value)
{
    const char* v = prop_env(key);
    if (!v || !*v)
        return default_value;
    return (int32_t)atoi(v);
}