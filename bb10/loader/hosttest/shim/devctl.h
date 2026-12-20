/* SPDX-License-Identifier: Apache-2.0
 * Copyright The bb2droid Authors
 *
 * Host flow test stand-in for the QNX <devctl.h>: only what handoff-loader.c uses. */
#ifndef SHIM_DEVCTL_H
#define SHIM_DEVCTL_H
#include <stddef.h>
int devctl(int fd, int command, void *data, size_t bytes, int *info);
#endif
