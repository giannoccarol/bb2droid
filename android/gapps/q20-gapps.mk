# SPDX-License-Identifier: Apache-2.0
# Copyright The bb2droid Authors
#
# Optional product fragment for Google Play services from a user-supplied MindTheGapps
# 12.1.0 arm package. Google apps are not part of this repository and are never part of
# images published by the project. install-device-tree.sh places this file at
# vendor/q20-gapps/q20-gapps.mk in the source tree only when BB2DROID_GAPPS_ZIP is set; the
# device tree inherits it when the file exists and Q20_WITH_GMS is true.
#
# LineageOS's own WITH_GMS=true is not used. That switch inherits the Google partner
# package (vendor/partner_gms/products/gms.mk, see vendor/lineage/config/partner_gms.mk),
# which this device does not have; the vendor tree of MindTheGapps is likewise inherited
# directly by a device makefile. So the same is done with a switch of the device tree.
#
# Sets (first column of proprietary-files-gapps.txt):
#   Q20_GMS_SET=core (default)  GmsCore, Phonesky (Play Store), GoogleServicesFramework, the
#                               contacts and calendar sync adapters, PartnerSetup, two
#                               overlays, the permission allow-lists, default permissions
#                               and sysconfig. About 165 MB.
#   Q20_GMS_SET=full            everything under system/ in the zip (Velvet at 218 MB, the
#                               Google setup wizard, speech services and more). About 480 MB.
#
# No properties are added; the MindTheGapps installer adds none either.
# ro.com.google.clientidbase, which GMS reads, is already set to android-google by
# vendor/lineage/config/common.mk. The build fingerprint and the product name are left as
# they are: the device does not pretend to be another one.
#

Q20_GMS_SET ?= core
Q20_GAPPS_DIR := vendor/q20-gapps/proprietary/system

PRODUCT_PACKAGES += \
    q20-gapps-GmsCore \
    q20-gapps-Phonesky \
    q20-gapps-GooglePartnerSetup \
    q20-gapps-GoogleCalendarSyncAdapter \
    q20-gapps-GoogleContactsSyncAdapter \
    q20-gapps-GoogleServicesFramework \
    q20-gapps-GmsOverlay \
    q20-gapps-GmsSettingsProviderOverlay

# Permission allow-lists. LineageOS sets ro.control_privapp_permissions=enforce
# (vendor/lineage/config/common.mk), so system_server stops during boot when a priv-app
# requests a signature|privileged permission that is not listed here.
# check-privapp.py verifies after a build that every permission the APKs request is in
# these two files.
PRODUCT_COPY_FILES += \
    $(Q20_GAPPS_DIR)/product/etc/permissions/privapp-permissions-google-product.xml:$(TARGET_COPY_OUT_PRODUCT)/etc/permissions/privapp-permissions-google-product.xml \
    $(Q20_GAPPS_DIR)/system_ext/etc/permissions/privapp-permissions-google-system-ext.xml:$(TARGET_COPY_OUT_SYSTEM_EXT)/etc/permissions/privapp-permissions-google-system-ext.xml \
    $(Q20_GAPPS_DIR)/product/etc/default-permissions/default-permissions-google.xml:$(TARGET_COPY_OUT_PRODUCT)/etc/default-permissions/default-permissions-google.xml \
    $(Q20_GAPPS_DIR)/product/etc/default-permissions/default-permissions-mtg.xml:$(TARGET_COPY_OUT_PRODUCT)/etc/default-permissions/default-permissions-mtg.xml \
    $(Q20_GAPPS_DIR)/product/etc/sysconfig/google.xml:$(TARGET_COPY_OUT_PRODUCT)/etc/sysconfig/google.xml \
    $(Q20_GAPPS_DIR)/product/etc/sysconfig/google_build.xml:$(TARGET_COPY_OUT_PRODUCT)/etc/sysconfig/google_build.xml \
    $(Q20_GAPPS_DIR)/product/etc/sysconfig/google-hiddenapi-package-allowlist.xml:$(TARGET_COPY_OUT_PRODUCT)/etc/sysconfig/google-hiddenapi-package-allowlist.xml \
    $(Q20_GAPPS_DIR)/product/etc/sysconfig/d2d_cable_migration_feature.xml:$(TARGET_COPY_OUT_PRODUCT)/etc/sysconfig/d2d_cable_migration_feature.xml \
    $(Q20_GAPPS_DIR)/product/etc/security/fsverity/gms_fsverity_cert.der:$(TARGET_COPY_OUT_PRODUCT)/etc/security/fsverity/gms_fsverity_cert.der

ifeq ($(Q20_GMS_SET),full)
PRODUCT_PACKAGES += \
    q20-gapps-Velvet \
    q20-gapps-SetupWizard \
    q20-gapps-GoogleRestore \
    q20-gapps-MarkupGoogle \
    q20-gapps-talkback \
    q20-gapps-SpeechServicesByGoogle \
    q20-gapps-PrebuiltExchange3Google \
    q20-gapps-AndroidAutoStub \
    q20-gapps-GoogleFeedback
# The two .so files are ELF, so this relies on
# BUILD_BROKEN_ELF_PREBUILT_PRODUCT_COPY_FILES := true in BoardConfig.mk.
PRODUCT_COPY_FILES += \
    $(Q20_GAPPS_DIR)/product/app/MarkupGoogle/lib/arm/libsketchology_native.so:$(TARGET_COPY_OUT_PRODUCT)/app/MarkupGoogle/lib/arm/libsketchology_native.so \
    $(Q20_GAPPS_DIR)/product/lib/libjni_latinimegoogle.so:$(TARGET_COPY_OUT_PRODUCT)/lib/libjni_latinimegoogle.so \
    $(Q20_GAPPS_DIR)/product/etc/permissions/com.google.android.dialer.support.xml:$(TARGET_COPY_OUT_PRODUCT)/etc/permissions/com.google.android.dialer.support.xml \
    $(Q20_GAPPS_DIR)/product/framework/com.google.android.dialer.support.jar:$(TARGET_COPY_OUT_PRODUCT)/framework/com.google.android.dialer.support.jar
else ifneq ($(Q20_GMS_SET),core)
$(error Q20_GMS_SET=$(Q20_GMS_SET): must be core or full)
endif
