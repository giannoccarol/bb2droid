// SPDX-License-Identifier: Apache-2.0
// Copyright The bb2droid Authors

/*
 * Stand-in for <log/log.h> of liblog, for the host test of the lights HAL only. The test counts the error
 * lines (q20_test_errors) and keeps the last one (q20_test_last_error).
 */
#pragma once

#include <stdio.h>

extern int q20_test_errors;
extern char q20_test_last_error[256];

#define ALOGE(...)                                                                      \
    do {                                                                                \
        q20_test_errors++;                                                              \
        snprintf(q20_test_last_error, sizeof(q20_test_last_error), __VA_ARGS__);        \
    } while (0)
