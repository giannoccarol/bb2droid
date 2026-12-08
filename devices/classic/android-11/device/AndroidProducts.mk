# SPDX-License-Identifier: Apache-2.0
# Copyright The bb2droid Authors
#
# BlackBerry Classic (Q20, SQC100-1): LineageOS 19.1
# Location in the source tree: device/blackberry/classic
#
# Modelled on: followmsi/android_device_asus_flo@309119c1 AndroidProducts.mk
#

PRODUCT_MAKEFILES := \
    $(LOCAL_DIR)/lineage_classic.mk

COMMON_LUNCH_CHOICES := \
    lineage_classic-userdebug \
    lineage_classic-eng
