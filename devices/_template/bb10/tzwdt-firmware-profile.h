/* SPDX-License-Identifier: Apache-2.0 */
/* Copyright The bb2droid Authors */
/*
 * tzwdt-firmware-profile.h — PER-FIRMWARE PROFILE of tzwdt-state. TEMPLATE: no values.
 *
 *   Phone:     <model>
 *   Firmware:  <BB10 version>
 *
 * Define every name listed below from an analysis of the two stock executables of that firmware
 * build, and delete the #error line. devices/classic/bb10/tzwdt-firmware-profile.h shows the
 * form and explains each name. Its values belong to BB10 10.3.3.3216 on the Classic only: the
 * tool refuses to run when the hashes do not match the phone.
 */
#ifndef TZWDT_FIRMWARE_PROFILE_H
#define TZWDT_FIRMWARE_PROFILE_H

#error "devices/_template is a skeleton: copy it to devices/<name> and fill in the values"

/* The daemon that pets the TrustZone watchdog: BIDE_NAME, BIDE_FILE, BIDE_SIZE, BIDE_TEXT,
 * BIDE_WDT, BIDE_WDT_COUNTER, BIDE_WDT_HASH, BIDE_WDT_BYTES, BIDE_TIMER, BIDE_WFLAG,
 * WDT_PERIOD_S, BIDE_SHA256[32] */
/* The resource manager that passes commands to TrustZone: TZ_NAME, TZ_FILE, TZ_SIZE, TZ_TEXT,
 * TZ_BUF, TZ_BUF_BYTES, SCM_ID_PET, TZ_SHA256[32] */

#endif
