// SPDX-License-Identifier: Apache-2.0
// Copyright The bb2droid Authors
/*
 * Host shim for <log/log.h>: ALOG* go to stderr, off unless BB2_VERBOSE is set.
 * Only what gralloc.cpp uses. The real <log/log.h> does not exist in a
 * partially checked out tree.
 */
#ifndef SHIM_LOG_LOG_H_
#define SHIM_LOG_LOG_H_

#include <stdio.h>
#include <stdlib.h>

#ifdef __cplusplus
extern "C" {
#endif

static inline int shim_verbose(void)
{
    static int v = -1;
    if (v < 0)
        v = getenv("BB2_VERBOSE") ? atoi(getenv("BB2_VERBOSE")) : 0;
    return v;
}

#ifdef __cplusplus
}
#endif

#define SHIM_ALOG(lvl, fmt, ...)                                                     \
    do {                                                                             \
        if (shim_verbose() >= (lvl))                                                  \
            fprintf(stderr, "[%s] " fmt "\n", #lvl, ##__VA_ARGS__);                   \
    } while (0)

#define ALOGV(fmt, ...) SHIM_ALOG(2, fmt, ##__VA_ARGS__)
#define ALOGD(fmt, ...) SHIM_ALOG(2, fmt, ##__VA_ARGS__)
#define ALOGI(fmt, ...) SHIM_ALOG(1, fmt, ##__VA_ARGS__)
#define ALOGW(fmt, ...) SHIM_ALOG(0, fmt, ##__VA_ARGS__)
#define ALOGE(fmt, ...) SHIM_ALOG(0, fmt, ##__VA_ARGS__)

#define ALOG_IF(cond, fmt, ...) SHIM_ALOG(0, fmt, ##__VA_ARGS__)
#define LOG_ALWAYS_FATAL_IF(cond, fmt, ...)                                          \
    do {                                                                             \
        if (cond) {                                                                  \
            fprintf(stderr, "FATAL: " fmt "\n", ##__VA_ARGS__);                       \
            abort();                                                                 \
        }                                                                            \
    } while (0)

#endif /* SHIM_LOG_LOG_H_ */