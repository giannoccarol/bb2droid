/* SPDX-License-Identifier: Apache-2.0 */
/* Copyright The bb2droid Authors */

/*
 * tzwdt-firmware-profile.h — PER-FIRMWARE PROFILE of tzwdt-state (bb10/tz-watchdog-state).
 *
 *   Phone:     BlackBerry Classic (SQC100-1)
 *   Firmware:  BB10 10.3.3.3216
 *
 * Everything in tzwdt-state that is true for one firmware build only is in this file: the identity
 * (size, SHA-256) of the two stock executables the tool reads, and the places inside their loaded
 * images where the state of the TrustZone watchdog is kept. Another phone or
 * another firmware version needs its own copy of this file with its own values.
 *
 * The tool cannot work without these values, and they are also its safety catch: before it
 * interprets a single byte it hashes both files under /proc/boot and compares the mapped program
 * text of both processes with the files. If either differs from what is recorded here it refuses
 * (exit status 6), so the offsets are never applied to a build they do not belong to.
 *
 * All offsets are from the load address of the executable (both are position independent).
 */
#ifndef TZWDT_FIRMWARE_PROFILE_H
#define TZWDT_FIRMWARE_PROFILE_H

#include <stdint.h>

/* ---- bide-msm8x60: the stock integrity daemon that pets the TrustZone watchdog ---- */
#define BIDE_NAME "bide-msm8x60"            /* process name */
#define BIDE_FILE "/proc/boot/bide-msm8x60" /* the executable in the boot image */
#define BIDE_SIZE 99874u                    /* file size in bytes */
#define BIDE_TEXT 0x16080u                  /* length of the first loadable segment (read-only, executable,
                                               no text relocations): the part compared with the file */
#define BIDE_WDT 0x18e74u                   /* the daemon's watchdog state block: the path of the address
                                               space it hashes (0x100 bytes), then the counter, then the
                                               token buffer */
#define BIDE_WDT_COUNTER 0x100u             /* within the block: 32-bit counter of the last pet sent */
#define BIDE_WDT_HASH 0x104u                /* within the block: 32-byte buffer that holds the memory hash
                                               and then the token while a pet is made; zeroed after a pet
                                               that TrustZone accepted */
#define BIDE_WDT_BYTES 0x124u               /* size of the block */
#define BIDE_TIMER 0x182c0u                 /* id of the periodic pet timer; -1 until the daemon has
                                               registered with TrustZone and created the timer */
#define BIDE_WFLAG 0x18910u                 /* one byte: set when the daemon was started with -w */
#define WDT_PERIOD_S 480u                   /* period of the pet timer, seconds */
static const uint8_t BIDE_SHA256[32] = {
    0x3e, 0x5c, 0xf9, 0x2e, 0xec, 0x8f, 0xda, 0x52, 0x25, 0x97, 0xa9, 0xc5, 0xd3, 0x78, 0x07, 0x24,
    0x77, 0x01, 0x97, 0x13, 0xce, 0x2d, 0x3f, 0x50, 0x64, 0xd5, 0xb7, 0xe5, 0x12, 0xe8, 0x9c, 0x50};

/* ---- trustzone-msm8x60: the stock resource manager that passes commands to TrustZone ---- */
#define TZ_NAME "trustzone-msm8x60"
#define TZ_FILE "/proc/boot/trustzone-msm8x60"
#define TZ_SIZE 49980u                      /* file size in bytes */
#define TZ_TEXT 0xa45cu                     /* length of the first loadable segment */
#define TZ_BUF 0xc1ecu                      /* two words: virtual, then physical address of the 64 KiB
                                               buffer the manager shares with TrustZone (SCM buffer) */
#define TZ_BUF_BYTES 0x10000u               /* size of that buffer */
#define SCM_ID_PET 0x0003F840u             /* command id of the watchdog pet: service 254, command 0x40 */
static const uint8_t TZ_SHA256[32] = {
    0xb3, 0x61, 0x92, 0xc3, 0x57, 0x93, 0x84, 0x19, 0x2b, 0x99, 0x58, 0x5d, 0x36, 0x2d, 0xf4, 0xed,
    0x02, 0xba, 0xcc, 0x86, 0x08, 0x0d, 0x48, 0x6a, 0x6e, 0xaf, 0x8b, 0x5f, 0x62, 0xb8, 0xdb, 0x4e};

#endif
