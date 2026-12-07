/* SPDX-License-Identifier: Apache-2.0
 * Copyright The bb2droid Authors
 *
 * Host flow test stand-in for the QNX <sys/neutrino.h>: only what handoff-loader.c uses. */
#ifndef SHIM_NEUTRINO_H
#define SHIM_NEUTRINO_H
#include <stdint.h>
#define _NTO_TCTL_IO_PRIV 1
#define _NTO_TCTL_RUNMASK 4
int ThreadCtl(int command, void *data);
uint64_t ClockCycles(void);
#endif
