# SPDX-License-Identifier: Apache-2.0
# Copyright The bb2droid Authors
"""What the installer knows about the one supported phone and firmware build.

BlackBerry Classic (SQC100-1), BB10 10.3.3.3216. The two stock programs below are the ones the
watchdog tool is tied to; their size and SHA-256 are the same values as in
devices/classic/bb10/tzwdt-firmware-profile.h (a host test compares the two files). A phone
whose copies differ runs another firmware build, and the installer refuses it. There is no
option to override that.
"""

DEVICE = 'classic'

# name under /proc/boot -> (size in bytes, SHA-256)
FIRMWARE = {
    'bide-msm8x60': (99874, '3e5cf92eec8fda522597a9c5d378072477019713ce2d3f5064d5b7e512e89c50'),
    'trustzone-msm8x60': (49980, 'b36192c3579384192b99585d362df4ed02bacc86080d486a6eaf8b5f62b8db4e'),
}

# Refusal thresholds. Both are estimates, not measured limits.
MIN_BATTERY_PCT = 30
MIN_FREE_KB = 32 * 1024

# Addresses of BB10's USB networking: the phone is always .1 and gives the computer .2.
PHONE_ADDRESS = '169.254.0.1'
HOST_ADDRESS = '169.254.0.2'
