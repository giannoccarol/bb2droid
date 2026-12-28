# SPDX-License-Identifier: Apache-2.0
# Copyright The bb2droid Authors
#
# BlackBerry Classic (Q20, SQC100-1): LineageOS 19.1 product definition
#
# Modelled on:
#   flo 19.1   followmsi/android_device_asus_flo@309119c1 lineage_flo.mk
#              (common_mini_tablet_wifionly.mk + aosp_base.mk + product_launched_with_j_mr2.mk)
#   blue 18.1  LineageOS/android_device_sony_blue-common@5da31ee (Go profile, 1 GiB RAM)
#   htc 19.1   htc-msm8960-dev/android_device_htc_msm8960-common@8cf25d2 msm8960.mk (go_defaults.mk, 2 GiB RAM)
#

# Off, the telephony packages are left out. Set to true (the standard flavour fixes it so; dev only
# when asked), this switches to common_mini_phone.mk +
# aosp_base_telephony.mk, and device.mk and BoardConfig.mk add the RIL (libril-q20 in ril/,
# upstream's QMI RIL), its access and policy ("Telephony" in both). The kernel needs q20_modem= on its command line.
Q20_WITH_TELEPHONY ?= false

ifeq ($(Q20_WITH_TELEPHONY),true)
$(call inherit-product, vendor/lineage/config/common_mini_phone.mk)
$(call inherit-product, $(SRC_TARGET_DIR)/product/aosp_base_telephony.mk)
else
# The same combination as flo 19.1. Despite "tablet" in the name, it holds only common_mini.mk + LatinIME
# (LineageOS-UL/android_vendor_lineage@41e277ea config/common_mini_tablet_wifionly.mk).
$(call inherit-product, vendor/lineage/config/common_mini_tablet_wifionly.mk)
$(call inherit-product, $(SRC_TARGET_DIR)/product/aosp_base.mk)
endif

# Device-specific configuration
$(call inherit-product, device/blackberry/classic/device.mk)

# Apps added on top of LineageOS (launcher, app store)
$(call inherit-product, device/blackberry/classic/apps.mk)

## Everything below must come after all inherits
PRODUCT_DEVICE := classic
PRODUCT_NAME := lineage_classic
PRODUCT_BRAND := BlackBerry
PRODUCT_MODEL := Classic
PRODUCT_MANUFACTURER := BlackBerry

# The phone never had a stock Android build, so there is no fingerprint to imitate. The default
# fingerprint made by the build is used.
# Play device certification goes through "register an uncertified device" (GSF ID, done by the user).
# No number that identifies a phone (serial number and the like) is written here.
