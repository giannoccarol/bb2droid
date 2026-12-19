/* SPDX-License-Identifier: Apache-2.0
 * Copyright The bb2droid Authors
 *
 * Host flow test stand-in for the QNX <sys/procfs.h>: the fields of the thread status that
 * handoff-loader.c prints, and the one command it sends. */
#ifndef SHIM_PROCFS_H
#define SHIM_PROCFS_H
#include <pthread.h>
#include <stdint.h>
typedef struct {
    pthread_t tid;
    uint8_t priority, real_priority, policy, state;
    uint16_t last_cpu;
} procfs_status;
#define DCMD_PROC_TIDSTATUS 0x4d500007
#endif
