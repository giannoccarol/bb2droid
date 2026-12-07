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

# BB10's own Wi-Fi and Bluetooth files that Android needs, as they are in BB10 10.3.3.3216. They are
# BlackBerry's and Broadcom's and may not be passed on, so no release carries them: the installer
# has the phone copy them into the card's firmware area (installer/phone/firmware.sh), and they
# never pass through the computer. Android reads them from there at boot and checks them against
# the same values (the vendor image's list).
#   slot -> ((variant, size in bytes, SHA-256), ...)
#   wifi-fw    /lib/firmware/bcm/firmware_bcm4334.bin
#   wifi-cal   /lib/firmware/bcm/bcm_cfg_bcm4334_<variant>.ini: the Wi-Fi calibration (NVRAM) text.
#              The stock image carries one per hardware variant and BB10 links the one the phone
#              needs into /var/wlan/; a variant is listed here once it is known to work
#   bt-patch   /lib/firmware/bluetooth/BCM_BCM4334_R044_Nevada.hcd
# A file that is missing or matches no entry is not copied: Android then runs without Wi-Fi, or
# with Bluetooth on the chip's own firmware. tools/wifi-diagnostics/stage-wifi-firmware.sh and the
# device tree's list hold the same values (a host test compares them).
RADIO = {
    'wifi-fw': (('-', 402240, '88b544951be2bbea9c50177ef8cb86480235301d1015e1e63ac14ddd4360b48a'),),
    'wifi-cal': (('classicrow_7', 1831, '87f76029ea4899fdf42819d473dad524ba968a509c17cff8f040a30c1c942225'),),
    'bt-patch': (('-', 55295, '99856a92be72df50df6bf67a675073ed1a7eb950de1f2b5ef33fd6635db5d460'),),
}
RADIO_SLOTS = ('wifi-fw', 'wifi-cal', 'bt-patch')


def radio_pins():
    """The pins as arguments for the phone-side script: <slot>=<sha256>:<size>, one per known file."""
    return ['%s=%s:%d' % (slot, sha256, size) for slot in RADIO_SLOTS for _variant, size, sha256 in RADIO[slot]]


# Refusal thresholds. Both are estimates, not measured limits.
MIN_BATTERY_PCT = 30
MIN_FREE_KB = 32 * 1024

# Addresses of BB10's USB networking: the phone is always .1 and gives the computer .2.
PHONE_ADDRESS = '169.254.0.1'
HOST_ADDRESS = '169.254.0.2'
