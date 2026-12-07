# SPDX-License-Identifier: Apache-2.0
# Copyright The bb2droid Authors
#
# Optional: installs the APKs of a user-supplied MindTheGapps 12.1.0 arm package into the
# system image, byte for byte. Google apps are not part of this repository and are never
# part of images published by the project; this file only takes effect when the user ran
# install-device-tree.sh with BB2DROID_GAPPS_ZIP set, which places it at vendor/q20-gapps/Android.mk
# in the source tree together with the extracted files.
#
# Why prebuilt ETC modules that copy the file, and not app modules (android_app_import):
#   - The APKs are already signed by Google or MindTheGapps. If the build changes a single
#     byte, the v2/v3 signature breaks. Soong's android_app_import uncompresses the dex of
#     privileged apps and repacks the APK (java/app_import.go shouldUncompressDex:
#     UncompressPrivAppDex defaults to true), which changes the bytes.
#   - The MindTheGapps installer (update-binary) also just copies the files into system
#     (0644 root:root, system_file). Copying them as ETC prebuilts gives the same result
#     inside the build. Mode and SELinux label are the build's fs_config and file_contexts
#     defaults (0644 root:root; /system/product and /system/system_ext -> system_file).
#   - PRODUCT_COPY_FILES does not accept .apk (build/make/core/Makefile
#     check-product-copy-files).
#   - No dexpreopt. The Play Store soon installs a newer GmsCore into /data, after which an
#     odex in system is of no use. On first boot PackageManager compiles to
#     /data/dalvik-cache with the verify filter.
#
# Which modules are installed is decided by PRODUCT_PACKAGES in q20-gapps.mk
# (Q20_GMS_SET=core|full). File list and sha256 values: proprietary-files-gapps.txt
#

LOCAL_PATH := $(call my-dir)

# --- core ---------------------------------------------------------------------------------

include $(CLEAR_VARS)
LOCAL_MODULE := q20-gapps-GmsCore
LOCAL_MODULE_CLASS := ETC
LOCAL_MODULE_TAGS := optional
LOCAL_SRC_FILES := proprietary/system/product/priv-app/GmsCore/GmsCore.apk
LOCAL_MODULE_STEM := GmsCore
LOCAL_MODULE_SUFFIX := .apk
LOCAL_MODULE_PATH := $(TARGET_OUT_PRODUCT)/priv-app/GmsCore
include $(BUILD_PREBUILT)

include $(CLEAR_VARS)
LOCAL_MODULE := q20-gapps-Phonesky
LOCAL_MODULE_CLASS := ETC
LOCAL_MODULE_TAGS := optional
LOCAL_SRC_FILES := proprietary/system/product/priv-app/Phonesky/Phonesky.apk
LOCAL_MODULE_STEM := Phonesky
LOCAL_MODULE_SUFFIX := .apk
LOCAL_MODULE_PATH := $(TARGET_OUT_PRODUCT)/priv-app/Phonesky
include $(BUILD_PREBUILT)

include $(CLEAR_VARS)
LOCAL_MODULE := q20-gapps-GooglePartnerSetup
LOCAL_MODULE_CLASS := ETC
LOCAL_MODULE_TAGS := optional
LOCAL_SRC_FILES := proprietary/system/product/priv-app/GooglePartnerSetup/GooglePartnerSetup.apk
LOCAL_MODULE_STEM := GooglePartnerSetup
LOCAL_MODULE_SUFFIX := .apk
LOCAL_MODULE_PATH := $(TARGET_OUT_PRODUCT)/priv-app/GooglePartnerSetup
include $(BUILD_PREBUILT)

include $(CLEAR_VARS)
LOCAL_MODULE := q20-gapps-GoogleCalendarSyncAdapter
LOCAL_MODULE_CLASS := ETC
LOCAL_MODULE_TAGS := optional
LOCAL_SRC_FILES := proprietary/system/product/app/GoogleCalendarSyncAdapter/GoogleCalendarSyncAdapter.apk
LOCAL_MODULE_STEM := GoogleCalendarSyncAdapter
LOCAL_MODULE_SUFFIX := .apk
LOCAL_MODULE_PATH := $(TARGET_OUT_PRODUCT)/app/GoogleCalendarSyncAdapter
include $(BUILD_PREBUILT)

include $(CLEAR_VARS)
LOCAL_MODULE := q20-gapps-GoogleContactsSyncAdapter
LOCAL_MODULE_CLASS := ETC
LOCAL_MODULE_TAGS := optional
LOCAL_SRC_FILES := proprietary/system/product/app/GoogleContactsSyncAdapter/GoogleContactsSyncAdapter.apk
LOCAL_MODULE_STEM := GoogleContactsSyncAdapter
LOCAL_MODULE_SUFFIX := .apk
LOCAL_MODULE_PATH := $(TARGET_OUT_PRODUCT)/app/GoogleContactsSyncAdapter
include $(BUILD_PREBUILT)

include $(CLEAR_VARS)
LOCAL_MODULE := q20-gapps-GoogleServicesFramework
LOCAL_MODULE_CLASS := ETC
LOCAL_MODULE_TAGS := optional
LOCAL_SRC_FILES := proprietary/system/system_ext/priv-app/GoogleServicesFramework/GoogleServicesFramework.apk
LOCAL_MODULE_STEM := GoogleServicesFramework
LOCAL_MODULE_SUFFIX := .apk
LOCAL_MODULE_PATH := $(TARGET_OUT_SYSTEM_EXT)/priv-app/GoogleServicesFramework
include $(BUILD_PREBUILT)

# Two static runtime resource overlays (isStatic=true, priority 1337). Targets: android, com.android.providers.settings.
include $(CLEAR_VARS)
LOCAL_MODULE := q20-gapps-GmsOverlay
LOCAL_MODULE_CLASS := ETC
LOCAL_MODULE_TAGS := optional
LOCAL_SRC_FILES := proprietary/system/product/overlay/GmsOverlay.apk
LOCAL_MODULE_STEM := GmsOverlay
LOCAL_MODULE_SUFFIX := .apk
LOCAL_MODULE_PATH := $(TARGET_OUT_PRODUCT)/overlay
include $(BUILD_PREBUILT)

include $(CLEAR_VARS)
LOCAL_MODULE := q20-gapps-GmsSettingsProviderOverlay
LOCAL_MODULE_CLASS := ETC
LOCAL_MODULE_TAGS := optional
LOCAL_SRC_FILES := proprietary/system/product/overlay/GmsSettingsProviderOverlay.apk
LOCAL_MODULE_STEM := GmsSettingsProviderOverlay
LOCAL_MODULE_SUFFIX := .apk
LOCAL_MODULE_PATH := $(TARGET_OUT_PRODUCT)/overlay
include $(BUILD_PREBUILT)

# --- full ---------------------------------------------------------------------------------

include $(CLEAR_VARS)
LOCAL_MODULE := q20-gapps-Velvet
LOCAL_MODULE_CLASS := ETC
LOCAL_MODULE_TAGS := optional
LOCAL_SRC_FILES := proprietary/system/product/priv-app/Velvet/Velvet.apk
LOCAL_MODULE_STEM := Velvet
LOCAL_MODULE_SUFFIX := .apk
LOCAL_MODULE_PATH := $(TARGET_OUT_PRODUCT)/priv-app/Velvet
include $(BUILD_PREBUILT)

include $(CLEAR_VARS)
LOCAL_MODULE := q20-gapps-SetupWizard
LOCAL_MODULE_CLASS := ETC
LOCAL_MODULE_TAGS := optional
LOCAL_SRC_FILES := proprietary/system/system_ext/priv-app/SetupWizard/SetupWizard.apk
LOCAL_MODULE_STEM := SetupWizard
LOCAL_MODULE_SUFFIX := .apk
LOCAL_MODULE_PATH := $(TARGET_OUT_SYSTEM_EXT)/priv-app/SetupWizard
include $(BUILD_PREBUILT)

include $(CLEAR_VARS)
LOCAL_MODULE := q20-gapps-GoogleRestore
LOCAL_MODULE_CLASS := ETC
LOCAL_MODULE_TAGS := optional
LOCAL_SRC_FILES := proprietary/system/product/priv-app/GoogleRestore/GoogleRestore.apk
LOCAL_MODULE_STEM := GoogleRestore
LOCAL_MODULE_SUFFIX := .apk
LOCAL_MODULE_PATH := $(TARGET_OUT_PRODUCT)/priv-app/GoogleRestore
include $(BUILD_PREBUILT)

include $(CLEAR_VARS)
LOCAL_MODULE := q20-gapps-MarkupGoogle
LOCAL_MODULE_CLASS := ETC
LOCAL_MODULE_TAGS := optional
LOCAL_SRC_FILES := proprietary/system/product/app/MarkupGoogle/MarkupGoogle.apk
LOCAL_MODULE_STEM := MarkupGoogle
LOCAL_MODULE_SUFFIX := .apk
LOCAL_MODULE_PATH := $(TARGET_OUT_PRODUCT)/app/MarkupGoogle
include $(BUILD_PREBUILT)

include $(CLEAR_VARS)
LOCAL_MODULE := q20-gapps-talkback
LOCAL_MODULE_CLASS := ETC
LOCAL_MODULE_TAGS := optional
LOCAL_SRC_FILES := proprietary/system/product/app/talkback/talkback.apk
LOCAL_MODULE_STEM := talkback
LOCAL_MODULE_SUFFIX := .apk
LOCAL_MODULE_PATH := $(TARGET_OUT_PRODUCT)/app/talkback
include $(BUILD_PREBUILT)

include $(CLEAR_VARS)
LOCAL_MODULE := q20-gapps-SpeechServicesByGoogle
LOCAL_MODULE_CLASS := ETC
LOCAL_MODULE_TAGS := optional
LOCAL_SRC_FILES := proprietary/system/product/app/SpeechServicesByGoogle/SpeechServicesByGoogle.apk
LOCAL_MODULE_STEM := SpeechServicesByGoogle
LOCAL_MODULE_SUFFIX := .apk
LOCAL_MODULE_PATH := $(TARGET_OUT_PRODUCT)/app/SpeechServicesByGoogle
include $(BUILD_PREBUILT)

include $(CLEAR_VARS)
LOCAL_MODULE := q20-gapps-PrebuiltExchange3Google
LOCAL_MODULE_CLASS := ETC
LOCAL_MODULE_TAGS := optional
LOCAL_SRC_FILES := proprietary/system/product/app/PrebuiltExchange3Google/PrebuiltExchange3Google.apk
LOCAL_MODULE_STEM := PrebuiltExchange3Google
LOCAL_MODULE_SUFFIX := .apk
LOCAL_MODULE_PATH := $(TARGET_OUT_PRODUCT)/app/PrebuiltExchange3Google
include $(BUILD_PREBUILT)

include $(CLEAR_VARS)
LOCAL_MODULE := q20-gapps-AndroidAutoStub
LOCAL_MODULE_CLASS := ETC
LOCAL_MODULE_TAGS := optional
LOCAL_SRC_FILES := proprietary/system/product/priv-app/AndroidAutoStub/AndroidAutoStub.apk
LOCAL_MODULE_STEM := AndroidAutoStub
LOCAL_MODULE_SUFFIX := .apk
LOCAL_MODULE_PATH := $(TARGET_OUT_PRODUCT)/priv-app/AndroidAutoStub
include $(BUILD_PREBUILT)

include $(CLEAR_VARS)
LOCAL_MODULE := q20-gapps-GoogleFeedback
LOCAL_MODULE_CLASS := ETC
LOCAL_MODULE_TAGS := optional
LOCAL_SRC_FILES := proprietary/system/system_ext/priv-app/GoogleFeedback/GoogleFeedback.apk
LOCAL_MODULE_STEM := GoogleFeedback
LOCAL_MODULE_SUFFIX := .apk
LOCAL_MODULE_PATH := $(TARGET_OUT_SYSTEM_EXT)/priv-app/GoogleFeedback
include $(BUILD_PREBUILT)
