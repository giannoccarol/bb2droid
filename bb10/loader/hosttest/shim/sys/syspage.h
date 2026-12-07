/* SPDX-License-Identifier: Apache-2.0
 * Copyright The bb2droid Authors
 *
 * Host flow test stand-in for the QNX <sys/syspage.h>: only what handoff-loader.c uses. The field names
 * follow the real header; the layout does not (the tool only goes through the macros). */
#ifndef SHIM_SYSPAGE_H
#define SHIM_SYSPAGE_H
#include <stdint.h>
struct qtime_entry {
    uint64_t cycles_per_sec;
    unsigned long nsec_inc, timer_rate, timer_load, flags;
    long timer_scale, intr;
};
struct cpuinfo_entry {
    uint32_t cpu, speed, flags;
};
struct arm_cpu_entry {
    uint64_t (*clock_cycles)(void);
};
struct system_private_entry {
    struct syspage_entry *kern_syspageptr;
};
struct syspage_entry {
    unsigned short size, total_size, type, num_cpu;
    struct qtime_entry qtime[1];
    struct cpuinfo_entry cpuinfo[2];
    struct arm_cpu_entry arm_cpu[1];
    struct system_private_entry system_private[1];
    uint32_t callout_code[24];
};
extern struct syspage_entry *_syspage_ptr;
#define SYSPAGE_ENTRY(field) (&_syspage_ptr->field[0])
#define SYSPAGE_CPU_ENTRY(cpu, field) (&_syspage_ptr->cpu##_##field[0])
#endif
