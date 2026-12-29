# SPDX-License-Identifier: Apache-2.0
# Copyright The bb2droid Authors
#
# BlackBerry Classic (Q20, SQC100-1): product configuration
#
# The reference-tree tags ([flo][klte][jf][htc][blue]) are explained at the top of BoardConfig.mk.
#

LOCAL_PATH := device/blackberry/classic

# There is no generated vendor makefile (vendor/blackberry/classic). Blobs reach the build through
# install-device-tree.sh instead (see Q20_FIRMWARE_IN_IMAGE below and Q20_GFX_BLOBS in gfx-sw.mk).

# ---------------------------------------------------------------------------
# Basics
# ---------------------------------------------------------------------------
# A BB10 phone has no Android launch API level. Below 26 the build is non-Treble (BoardConfig.mk,
# "Treble"). 19 matches the generation of the blobs (KitKat). [flo][klte] use 18, [blue] 14.
PRODUCT_SHIPPING_API_LEVEL := 19

# The 3.4 kernel is in no FCM kernel requirement. Install the manifest without enforcing the VINTF
# compatibility check [flo][klte][jf][htc][blue].
PRODUCT_ENFORCE_VINTF_MANIFEST_OVERRIDE := true

PRODUCT_AAPT_CONFIG := normal
PRODUCT_AAPT_PREF_CONFIG := xhdpi
PRODUCT_AAPT_PREBUILT_DPI := xhdpi hdpi

# The microSD card is the internal storage. There is no separate removable card.
PRODUCT_CHARACTERISTICS := nosdcard

# Boot animation (vendor/lineage builds it for this size)
TARGET_SCREEN_HEIGHT := 720
TARGET_SCREEN_WIDTH := 720

# 2 GiB of RAM. Android Go (ro.config.low_ram=true) is not enabled; its effect on large apps is
# unknown. Only the Go build settings that help memory and storage are taken
# (build/make/target/product/go_defaults_common.mk, [flo] device-common.mk).
$(call inherit-product, frameworks/native/build/phone-xhdpi-2048-dalvik-heap.mk)
# system_server is compiled with Android 11's default filter, speed (build/soong/dexpreopt/dexpreopt.go):
# the Go setting speed-profile left most of it to the JIT and the interpreter, on a CPU that has
# no frequency scaling to hide that. The price is a larger odex of clean, evictable pages
# (docs/performance-research.md, item 9).
PRODUCT_ALWAYS_PREOPT_EXTRACTED_APK := true
# Apps compiled in full in the image. Android 11 compiles an app of the image only when it is listed
# here or brings a profile; every other one gets the filter "quicken", which leaves its code to the
# interpreter and the JIT (build/soong/dexpreopt/dexpreopt.go), and compiled code made on the phone
# later (the idle job, a night on the charger) is thrown away by every new system image. LineageOS
# lists SystemUI and Trebuchet (vendor/lineage/config); this adds the home, Mora 10 Launcher, and the
# apps a user touches most with the providers behind them: Settings and its search, the input
# method, the file picker, the installer dialogs, contacts and their provider, clock, calculator,
# the browser and the WebView, the LineageOS settings, the Bluetooth app. The list is upstream's of its
# 12L tree (2ea6d6b), with Mora 10 Launcher added; the second group is ours, since 0.3.13: the phone,
# text messages, music, camera, gallery, calendar and store apps, and the services behind them that are
# always there or start with every app that needs them. Measured on the phone with Eleven, 1512 MHz:
# from nothing to its first picture in 1.02 s instead of 1.43, and a quarter less work for the cores in
# its first five seconds. Price: more space in the system image (the 0.3.12 image had 110 MiB free) and
# a longer build.
PRODUCT_DEXPREOPT_SPEED_APPS += \
    SystemUI \
    Mora10Launcher \
    Settings \
    SettingsIntelligence \
    LatinIME \
    DocumentsUI \
    PackageInstaller \
    Contacts \
    ContactsProvider \
    DeskClock \
    ExactCalculator \
    Jelly \
    Q20WebView \
    LineageParts \
    Bluetooth
PRODUCT_DEXPREOPT_SPEED_APPS += \
    Dialer \
    messaging \
    Eleven \
    Snap \
    Gallery2 \
    Etar \
    AuroraStore \
    TeleService \
    TelephonyProvider \
    CalendarProvider \
    DownloadProvider \
    NetworkStack \
    NfcNci
PRODUCT_MINIMIZE_JAVA_DEBUG_INFO := true
PRODUCT_ART_TARGET_INCLUDE_DEBUG_BUILD := false

# Overlays
DEVICE_PACKAGE_OVERLAYS += \
    $(LOCAL_PATH)/overlay \
    $(LOCAL_PATH)/overlay-lineage

# The device overlay of framework-res is built as a runtime resource overlay in vendor
# (/vendor/overlay/framework-res__auto_generated_rro_vendor.apk), so its values change with the
# vendor image alone, without rebuilding system.
# The lineage-sdk resources (org.lineageos.platform-res: config_deviceHardwareKeys and the others in
# overlay-lineage) are compiled as a static overlay into /system/framework/org.lineageos.platform-res.apk.
# As a vendor RRO that overlay never appeared in OverlayManager on the device and the LineageOS
# button settings stayed hidden (cause not established). A static overlay takes effect whether or
# not RROs are applied; the price is that changing these values means rewriting system.
PRODUCT_ENFORCE_RRO_TARGETS := framework-res

PRODUCT_SOONG_NAMESPACES += $(LOCAL_PATH)

# ---------------------------------------------------------------------------
# Flavour: standard or dev
# ---------------------------------------------------------------------------
# devices/classic/android/flavours.json in the repository defines both. android/build/build.sh
# checks the switches and the signing keys against it and passes the name in BB2DROID_FLAVOUR.
# A build started without it (a plain `m` in the source tree) is dev.
#   - ro.vendor.q20.flavour in /vendor/build.prop (flavour/<name>.prop, added by BoardConfig.mk).
#     init.classic.rc takes its defaults from it (stay awake, setup wizard, debugfs), and
#     tools/release/assemble.py reads it back from the image.
#   - rootdir/etc/init.classic.dev.rc (dev only, "Ramdisk and init" below): the services only the
#     dev flavour starts (the USB root shell and its watcher, the logcat copy into the kernel log,
#     the GL test). A standard image has no such service.
#   - ro.lockscreen.disable.default=true (dev only, /system/build.prop): the lock screen is off
#     after a fresh installation, and Swipe, PIN, password and pattern stay selectable.
#   - standard refuses Q20_FIRMWARE_IN_IMAGE=true (below) and a build without own signing keys.
ifeq ($(BB2DROID_FLAVOUR),)
BB2DROID_FLAVOUR := dev
$(warning Q20: BB2DROID_FLAVOUR is not set; building the dev flavour)
endif
ifeq ($(filter standard dev,$(BB2DROID_FLAVOUR)),)
$(error Q20: BB2DROID_FLAVOUR must be standard or dev, not '$(BB2DROID_FLAVOUR)')
endif
# Lock screen of the dev flavour: off after a fresh installation, so that a phone on the bench
# shows the launcher after a reboot. The property is read once, when LockSettingsService creates
# its database on empty user data (LockSettingsService.Injector.getStorage), and stores
# lockscreen.disabled=1 for the owner; Settings → Security → Screen lock → Swipe writes 0 over it,
# so every stock lock type stays selectable. The overlay value config_disableLockscreenByDefault
# used before cannot be overridden that way (LockPatternUtils.isLockScreenDisabled ORs it with the
# stored value), which is why Swipe could not be chosen. A vendor property file cannot set it:
# vendor_init may not write default_prop, so it goes to /system/etc/prop.default, whose variable in
# Android 11 is PRODUCT_SYSTEM_DEFAULT_PROPERTIES. (PRODUCT_SYSTEM_PROPERTIES is Android 12's: the
# build of 11 takes it without a word and drops it.)
# The standard flavour keeps the stock behaviour (swipe lock after a fresh installation).
ifeq ($(BB2DROID_FLAVOUR),dev)
PRODUCT_SYSTEM_DEFAULT_PROPERTIES += \
    ro.lockscreen.disable.default=true
endif

# Signing. BB2DROID_SIGNING_KEYS names a key folder relative to the source tree root, holding
# releasekey, platform, shared, media, networkstack and testkey (.x509.pem and .pk8 each, as
# development/tools/make_key writes them). Apps signed with the build's own key set take their key
# from there, and the SELinux policy (mac_permissions.xml) names its platform certificate. The
# folder must be inside the source tree: Soong refuses a path outside it. android/build/run.sh
# mounts a folder of the computer read-only at vendor/bb2droid-keys for this.
# Without it the build signs with the public AOSP test keys of build/make/target/product/security,
# which the standard flavour refuses unless BB2DROID_TEST_KEYS is 1: that is for a release which
# says it is signed with them (tools/release/assemble.py --test-keys; docs/security.md, item 1 of
# the minimum bar). ro.build.tags reads dev-keys with a key folder (the build system's word for
# any keys other than the AOSP test keys), test-keys without.
ifneq ($(BB2DROID_SIGNING_KEYS),)
ifeq ($(BB2DROID_TEST_KEYS),1)
$(error Q20: BB2DROID_TEST_KEYS=1 signs with the build's default keys; give no key folder with it (BB2DROID_SIGNING_KEYS))
endif
PRODUCT_DEFAULT_DEV_CERTIFICATE := $(BB2DROID_SIGNING_KEYS)/releasekey
else ifeq ($(BB2DROID_FLAVOUR),standard)
ifneq ($(BB2DROID_TEST_KEYS),1)
$(error Q20: the standard flavour is signed with your own keys; set BB2DROID_SIGNING_KEYS, or BB2DROID_TEST_KEYS=1 for a release that says it is signed with the public AOSP test keys (android/README.md))
endif
endif

# ---------------------------------------------------------------------------
# Ramdisk and init
# ---------------------------------------------------------------------------
# The fstab is installed in several places [flo]:
#   - /fstab.classic in the ramdisk root: read by first-stage init (androidboot.hardware=classic,
#     the "/fstab." candidates of GetFstabPath in system/core/fs_mgr/fs_mgr_fstab.cpp).
#   - /vendor/etc/fstab.classic: read by the second-stage mount_all and by vold.
#   - /vendor/etc/fstab.classic.ram: for mount_all in the configuration that keeps userdata in
#     tmpfs (androidboot.q20.data=ram).
# Fork: Q20_STORAGE=emmc takes the fstab of the installation on the internal storage
# (rootdir/etc/fstab.classic.emmc, the device-mapper devices of android/emmc-init); the default sd is
# upstream's microSD fstab.
Q20_STORAGE ?= sd
ifeq ($(Q20_STORAGE),emmc)
Q20_FSTAB := $(LOCAL_PATH)/rootdir/etc/fstab.classic.emmc
else ifeq ($(Q20_STORAGE),sd)
Q20_FSTAB := $(LOCAL_PATH)/rootdir/etc/fstab.classic
else
$(error Q20: Q20_STORAGE must be sd or emmc, not '$(Q20_STORAGE)')
endif
PRODUCT_COPY_FILES += \
    $(Q20_FSTAB):$(TARGET_COPY_OUT_RAMDISK)/fstab.classic \
    $(Q20_FSTAB):$(TARGET_COPY_OUT_VENDOR)/etc/fstab.classic \
    $(LOCAL_PATH)/rootdir/etc/fstab.classic.ram:$(TARGET_COPY_OUT_VENDOR)/etc/fstab.classic.ram \
    $(LOCAL_PATH)/rootdir/etc/init.classic.rc:$(TARGET_COPY_OUT_VENDOR)/etc/init/hw/init.classic.rc \
    $(LOCAL_PATH)/rootdir/etc/init.classic.usb.rc:$(TARGET_COPY_OUT_VENDOR)/etc/init/hw/init.classic.usb.rc \
    $(LOCAL_PATH)/rootdir/etc/ueventd.classic.rc:$(TARGET_COPY_OUT_VENDOR)/ueventd.rc

# Fork: Q20_KEEP_LAYOUT names a folder, relative to the root of the source tree, with system.base_fs and vendor.base_fs:
# where the files lay in the images of the release before. tools/release/blockmap.py makes both from that release. A file
# that is in the lists gets the blocks it had, so that the update from within Android brings what changed and not what
# only moved (docs/update-from-android.md, "Files that stay where they are"). The files in the images are the same with
# and without it. The build does not notice when the content of the lists changes: run "m installclean" before.
ifneq ($(Q20_KEEP_LAYOUT),)
ifneq ($(words $(wildcard $(Q20_KEEP_LAYOUT)/system.base_fs $(Q20_KEEP_LAYOUT)/vendor.base_fs)),2)
$(error Q20: Q20_KEEP_LAYOUT=$(Q20_KEEP_LAYOUT) must be a folder with system.base_fs and vendor.base_fs (tools/release/blockmap.py makes them))
endif
PRODUCT_SYSTEM_BASE_FS_PATH := $(Q20_KEEP_LAYOUT)/system.base_fs
PRODUCT_VENDOR_BASE_FS_PATH := $(Q20_KEEP_LAYOUT)/vendor.base_fs
endif

# The dev flavour's root helpers: every service of the device tree that only the dev flavour starts
# is defined in this file, and only a dev image gets it. init.classic.rc imports it by name; in a
# standard image the import finds no file, so init knows no such service there and nothing can
# ask it to start one (a property condition on the action alone would leave the service
# definition in the image, within reach of "setprop ctl.start"). From upstream's 12L tree
# (meowingwhitey/bb2droid 0217f42).
ifeq ($(BB2DROID_FLAVOUR),dev)
PRODUCT_COPY_FILES += \
    $(LOCAL_PATH)/rootdir/etc/init.classic.dev.rc:$(TARGET_COPY_OUT_VENDOR)/etc/init/hw/init.classic.dev.rc
endif

# Boot helper script (the q20-stayon, q20-suw-skip, q20-wdt-guard services and the firmware-import,
# data-prep, data-check and wifi-mac steps of init.classic.rc).
PRODUCT_COPY_FILES += \
    $(LOCAL_PATH)/rootdir/bin/q20-boot.sh:$(TARGET_COPY_OUT_VENDOR)/bin/q20-boot.sh

# ---------------------------------------------------------------------------
# cgroup profiles
# ---------------------------------------------------------------------------
# none  : override nothing. Same as [flo][jf][htc]. Default.
# api28 : like [klte], put system/core's cgroups_28.json and task_profiles_28.json in /vendor/etc.
#         Those files define only the schedtune controller (/dev/stune). 3.4 has no schedtune, so
#         the profiles would point at a controller that does not exist instead of the cpu cgroup.
#         The klte commit (Khalvat-M/device_samsung_msm8974-common@3b74798ddd) comes from the
#         OnePlus 5 with a 4.4 kernel. Use it only as a workaround if the cpu cgroup blocks
#         SCHED_FIFO because of RT_GROUP_SCHED (a guess, not tested).
Q20_CGROUPS_OVERRIDE ?= none
ifeq ($(Q20_CGROUPS_OVERRIDE),api28)
PRODUCT_COPY_FILES += \
    system/core/libprocessgroup/profiles/cgroups_28.json:$(TARGET_COPY_OUT_VENDOR)/etc/cgroups.json \
    system/core/libprocessgroup/profiles/task_profiles_28.json:$(TARGET_COPY_OUT_VENDOR)/etc/task_profiles.json
endif

# ---------------------------------------------------------------------------
# Input: keyboard (PM8922 6x8 matrix), side keys, power key, trackpad, touch
# ---------------------------------------------------------------------------
# The file names must equal the input device names the kernel reports (characters other than
# alphanumerics, '_' and '-' become '_'); the kernel board files use exactly these names.
# pmic8xxx_pwrkey.sleep.kl is bind-mounted over the default file by init.classic.rc when the command
# line has androidboot.q20.pwrkey=sleep.
PRODUCT_COPY_FILES += \
    $(LOCAL_PATH)/keylayout/PM8922_keypad.kl:$(TARGET_COPY_OUT_VENDOR)/usr/keylayout/PM8922_keypad.kl \
    $(LOCAL_PATH)/keylayout/PM8922_keypad.kcm:$(TARGET_COPY_OUT_VENDOR)/usr/keychars/PM8922_keypad.kcm \
    $(LOCAL_PATH)/keylayout/q20-side-keys.kl:$(TARGET_COPY_OUT_VENDOR)/usr/keylayout/q20-side-keys.kl \
    $(LOCAL_PATH)/keylayout/pmic8xxx_pwrkey.kl:$(TARGET_COPY_OUT_VENDOR)/usr/keylayout/pmic8xxx_pwrkey.kl \
    $(LOCAL_PATH)/keylayout/pmic8xxx_pwrkey.sleep.kl:$(TARGET_COPY_OUT_VENDOR)/etc/q20/pmic8xxx_pwrkey.sleep.kl \
    $(LOCAL_PATH)/idc/PM8922_keypad.idc:$(TARGET_COPY_OUT_VENDOR)/usr/idc/PM8922_keypad.idc \
    $(LOCAL_PATH)/idc/BlackBerry_Classic_Trackpad.idc:$(TARGET_COPY_OUT_VENDOR)/usr/idc/BlackBerry_Classic_Trackpad.idc \
    $(LOCAL_PATH)/idc/q20-trackpad-keys.idc:$(TARGET_COPY_OUT_VENDOR)/usr/idc/q20-trackpad-keys.idc \
    $(LOCAL_PATH)/keylayout/q20-trackpad-keys.kl:$(TARGET_COPY_OUT_VENDOR)/usr/keylayout/q20-trackpad-keys.kl \
    $(LOCAL_PATH)/idc/q20-touchscreen.idc:$(TARGET_COPY_OUT_VENDOR)/usr/idc/q20-touchscreen.idc

# Action assignment for the six special keys. Keys whose action is "hot" are reported by the kernel
# on a separate device, q20-hotkeys. Android is told not to open it (excluded-input-devices.xml);
# "/vendor/bin/q20-keys.sh daemon" reads it through q20-evread.
# Services and property triggers: init.classic.rc, "Special keys".
PRODUCT_COPY_FILES += \
    $(LOCAL_PATH)/configs/excluded-input-devices.xml:$(TARGET_COPY_OUT_VENDOR)/etc/excluded-input-devices.xml \
    $(LOCAL_PATH)/rootdir/bin/q20-keys.sh:$(TARGET_COPY_OUT_VENDOR)/bin/q20-keys.sh
PRODUCT_PACKAGES += \
    q20-evread \
    Q20Keys
# Q20Keys (keysapp/): the key-settings entry in the launcher. Signed with the platform key and
# running as android.uid.system so that it can write persist.q20.key.*.

# Fork: an update of Android from within Android, on the internal storage (update/, docs/update-from-android.md).
# Q20Updater finds or takes a release zip, q20-update (root) prepares it, and BB10 puts it in place at the next restart.
# The app overrides LineageOS's Updater, which looks for builds that do not exist for this phone.
PRODUCT_PACKAGES += \
    q20-update \
    Q20Updater

# Q20 Hardware Test (org.bb2droid.hwtest): test app for sensors, keyboard, trackpad, touch, display,
# LED, battery, audio and radios, in every image of both flavours as /system/system_ext/priv-app/Q20HwTest.
# Its source is tools/hwtest-app in the repository; install-device-tree.sh copies it to hwtest-app/ of
# this tree and the build compiles it there. Signed with the build's default key
# (PRODUCT_DEFAULT_DEV_CERTIFICATE above), like every app that names no certificate. No shared user id;
# it asks for its one runtime permission (microphone) itself. Privileged for one permission since
# upstream's LED screen (CONTROL_DEVICE_LIGHTS): the allow-list below names it and no other, which
# ro.control_privapp_permissions=enforce needs. With lights.msm8960 (HIDL) the lights service of Android
# 11 offers no light to apps, so the screen's steady colours say so; its notification blink works.
PRODUCT_PACKAGES += \
    Q20HwTest
PRODUCT_COPY_FILES += \
    $(LOCAL_PATH)/configs/privapp-permissions-org.bb2droid.hwtest.xml:$(TARGET_COPY_OUT_SYSTEM_EXT)/etc/permissions/privapp-permissions-org.bb2droid.hwtest.xml

# Q20BlackShade (blackshade/): overlay of SystemUI with the black colours of the key-tile shade,
# turned on and off by SystemUI together with LineageOS's black theme
# (frameworks_base-q20-black-shade.patch). Off until the black theme is chosen.
PRODUCT_PACKAGES += \
    Q20BlackShade

# ---------------------------------------------------------------------------
# Feature declarations
# ---------------------------------------------------------------------------
PRODUCT_COPY_FILES += \
    frameworks/native/data/etc/handheld_core_hardware.xml:$(TARGET_COPY_OUT_VENDOR)/etc/permissions/handheld_core_hardware.xml \
    frameworks/native/data/etc/android.hardware.touchscreen.multitouch.jazzhand.xml:$(TARGET_COPY_OUT_VENDOR)/etc/permissions/android.hardware.touchscreen.multitouch.jazzhand.xml \
    frameworks/native/data/etc/android.hardware.wifi.xml:$(TARGET_COPY_OUT_VENDOR)/etc/permissions/android.hardware.wifi.xml \
    frameworks/native/data/etc/android.hardware.usb.accessory.xml:$(TARGET_COPY_OUT_VENDOR)/etc/permissions/android.hardware.usb.accessory.xml
# Bluetooth (with Q20_WITH_BLUETOOTH) and the sensors (with Q20_WITH_SENSORS) add their own below.
# Add these only once the hardware works (declared early, apps try to use a feature that is absent):
#   android.hardware.wifi.direct.xml
#   android.hardware.usb.host.xml                                       (after OTG is confirmed)
#   android.hardware.location.gps.xml, camera.* (not supported yet); android.hardware.telephony.gsm.xml
#   comes with Q20_WITH_TELEPHONY ("Telephony" below), android.hardware.nfc.xml with Q20_WITH_NFC ("NFC" below)

# ---------------------------------------------------------------------------
# Graphics
# ---------------------------------------------------------------------------
# Q20_GFX (BoardConfig.mk has the same default; change it through the environment):
#   sw     : software rendering. gfx-sw.mk: SwiftShader + gralloc.classic (ashmem, copied to q20fb) +
#            the HWC2OnFbAdapter of composer 2.1. Needs only /dev/graphics/fb0 from the kernel. Default.
#   adreno : refused; graphics/BoardConfigGraphics.mk stops the build (install-device-tree.sh
#            copies the repository's devices/classic/android/graphics/ to
#            device/blackberry/classic/graphics/).
# The sw build also ships the Adreno blobs, gralloc.q20ion and q20-gltest; the path is chosen at
# boot with the kernel command line androidboot.q20.gfx=sw|sw-ion|adreno (end of gfx-sw.mk;
# init.classic.rc, "Graphics path switch").
# VINTF fragment: BoardConfig.mk adds manifest_graphics_sw.xml.
Q20_GFX ?= sw
$(call inherit-product, $(LOCAL_PATH)/gfx-sw.mk)

# WebView (both flavours; from meowingwhitey/bb2droid 2a59e11, ported to Chromium 156)
#   Q20WebView (webview/Android.mk): the stock system WebView, com.android.webview, changed by
#     webview/patch-webview.py during the build: Chromium's GPU information context may fall back
#     to OpenGL ES 2.0 (without it every WebView on the Adreno 225 draws in software and shows no
#     video), and WebGL, WebGL 2 and WebGPU are off for web pages. Replaces the module webview of
#     external/chromium-webview.
#   Q20WebViewProviders (webview/providers/): overlay that makes com.android.webview the only
#     WebView provider, so that Google's WebView, which lacks the change, is never chosen.
PRODUCT_PACKAGES += \
    Q20WebView \
    Q20WebViewProviders

# ---------------------------------------------------------------------------
# Health: the AOSP default 2.1 implementation
# ---------------------------------------------------------------------------
PRODUCT_PACKAGES += \
    android.hardware.health@2.1-impl \
    android.hardware.health@2.1-service

# ---------------------------------------------------------------------------
# Keymaster and Gatekeeper: software implementations (no TEE)
# ---------------------------------------------------------------------------
# The QSEE keymaster blobs are not used: the TrustZone applications of BB10 are not the Android
# keymaster TA. Android 11 has no KeyMint; this is AOSP's software Keymaster 4.1
# (hardware/interfaces/keymaster/4.1/default, SecurityLevel::SOFTWARE), which installs its own
# VINTF fragment.
# Security weakening: keys live outside the TEE.
PRODUCT_PACKAGES += \
    android.hardware.keymaster@4.1-service \
    android.hardware.gatekeeper@1.0-service.software
# Alternatives: [flo] android.hardware.keymaster@4.0-impl + @4.0-service, [htc] @3.0-impl + @3.0-service.

# ---------------------------------------------------------------------------
# USB [flo][htc]
# ---------------------------------------------------------------------------
PRODUCT_PACKAGES += \
    android.hardware.usb@1.0-service.basic

# ---------------------------------------------------------------------------
# Wi-Fi: BCM4334 bcmdhd. The legacy HIDL service of [klte][jf][flo] (hardware/lineage/interfaces)
# ---------------------------------------------------------------------------
PRODUCT_PACKAGES += \
    android.hardware.wifi@1.0-service.legacy \
    hostapd \
    libwpa_client \
    wificond \
    wpa_supplicant \
    wpa_supplicant.conf

PRODUCT_COPY_FILES += \
    $(LOCAL_PATH)/wifi/wpa_supplicant_overlay.conf:$(TARGET_COPY_OUT_VENDOR)/etc/wifi/wpa_supplicant_overlay.conf \
    $(LOCAL_PATH)/wifi/p2p_supplicant_overlay.conf:$(TARGET_COPY_OUT_VENDOR)/etc/wifi/p2p_supplicant_overlay.conf

# Wi-Fi firmware, Wi-Fi calibration (NVRAM) file and Bluetooth patch file. They are BB10's own
# files, cannot be redistributed and are in no image by default: the installer copies them on the
# phone into the card's firmware area, and "q20-boot.sh firmware-import" puts them into
# /mnt/vendor/q20-firmware at boot after checking each against this list. A file that is missing or
# differs is not put there: Wi-Fi then stays off and Bluetooth runs the chip on its ROM firmware.
PRODUCT_COPY_FILES += \
    $(LOCAL_PATH)/wifi/q20-firmware.txt:$(TARGET_COPY_OUT_VENDOR)/etc/q20-firmware.txt
# Q20_FIRMWARE_IN_IMAGE=true (dev only; the standard flavour fixes it to false) also puts copies
# into the vendor image, for bring-up without the installer: install-device-tree.sh checks them
# against wifi/proprietary-files-wifi.txt and puts them under $(Q20_WIFI_BLOBS) in the source tree,
# and firmware-import takes them for a slot the card does not provide, after the same check.
#   $(Q20_WIFI_BLOBS)/vendor/etc/wifi/bcmdhd_sta.bin     firmware, station mode
#   $(Q20_WIFI_BLOBS)/vendor/etc/wifi/bcmdhd_apsta.bin   firmware, access-point mode
#   $(Q20_WIFI_BLOBS)/vendor/etc/wifi/nvram_net.txt      calibration (NVRAM) text
#   $(Q20_WIFI_BLOBS)/vendor/firmware/BCM4334B0.hcd      Bluetooth patch file (with Q20_WITH_BLUETOOTH)
# and, from the GPU driver files, the GPU microcode a225p5_pm4.fw (gfx-sw.mk).
Q20_FIRMWARE_IN_IMAGE ?= false
Q20_WIFI_BLOBS ?= vendor/blackberry/q20/proprietary-wifi
ifeq ($(Q20_FIRMWARE_IN_IMAGE),true)
ifeq ($(BB2DROID_FLAVOUR),standard)
$(error Q20: the standard flavour carries no BlackBerry Wi-Fi or Bluetooth file (Q20_FIRMWARE_IN_IMAGE=true))
endif
ifneq ($(wildcard $(Q20_WIFI_BLOBS)/vendor/etc/wifi/bcmdhd_sta.bin),)
PRODUCT_COPY_FILES += \
    $(Q20_WIFI_BLOBS)/vendor/etc/wifi/bcmdhd_sta.bin:$(TARGET_COPY_OUT_VENDOR)/etc/wifi/bcmdhd_sta.bin \
    $(Q20_WIFI_BLOBS)/vendor/etc/wifi/bcmdhd_apsta.bin:$(TARGET_COPY_OUT_VENDOR)/etc/wifi/bcmdhd_apsta.bin \
    $(Q20_WIFI_BLOBS)/vendor/etc/wifi/nvram_net.txt:$(TARGET_COPY_OUT_VENDOR)/etc/wifi/nvram_net.txt
else
$(warning Q20: Q20_FIRMWARE_IN_IMAGE=true but no Wi-Fi firmware in $(Q20_WIFI_BLOBS). Run install-device-tree.sh with the same switch first)
endif
endif

# ---------------------------------------------------------------------------
# Bluetooth: BCM4334 HCI UART, hardware/broadcom/libbt. On by default; Q20_WITH_BLUETOOTH=false
# leaves it out.
# ---------------------------------------------------------------------------
# The radio is off after a fresh installation (def_bluetooth_on=false, overlay/ of SettingsProvider);
# the user turns it on. What has to hold for the stack not to restart in a loop:
#   - the kernel registers the UART and the rfkill switch: q20_bt=on on the command line (both boot
#     configurations have it; tools/release/assemble.py refuses a release whose images have this
#     HAL, ro.vendor.q20.bluetooth=1, and whose command line lacks it). Without it the HAL finds no
#     UART, the stack aborts and the framework gives up after six restarts per switch-on;
#   - only a checked patch file is offered: "q20-boot.sh firmware-import" places the phone's own
#     file only when its sha256 and size are those of wifi/q20-firmware.txt. Without a file libbt
#     logs "vendor lib preload failed to open", runs the chip on its ROM firmware and reports
#     success (hardware.c); it does not stop the stack.
# What the switch brings in:
#   HAL      android.hardware.bluetooth@1.0-service(-impl) dlopens libbt-vendor. libbt is configured
#            by bluetooth/vnd_classic.txt (build time) and bluetooth/bt_vendor.conf (run time).
#            UART /dev/ttyHSL1, 3 Mbaud, low-power mode off
#   Access   bluetooth/init.q20.bluetooth.rc (chown of the UART and rfkill, address file),
#            bluetooth/sepolicy/ (added by BoardConfig.mk)
#   Address  bluetooth/q20-bt-addr.sh: a locally administered address made once on this phone and
#            kept in /data (the default), or the value of androidboot.btmacaddr when the command
#            line has one (the HAL reads ro.boot.btmacaddr). Properties: bluetooth/bluetooth.prop
#            (added by BoardConfig.mk)
#   A2DP     Bluetooth audio HAL 2.1 + audio.bluetooth.default (software SBC). Policy file: see the
#            audio section below
#   VINTF    manifest_bluetooth.xml (IBluetoothHci 1.0, IBluetoothAudioProvidersFactory 2.1), added
#            by BoardConfig.mk
Q20_WITH_BLUETOOTH ?= true
ifeq ($(Q20_WITH_BLUETOOTH),true)
PRODUCT_PACKAGES += \
    android.hardware.bluetooth@1.0-impl \
    android.hardware.bluetooth@1.0-service \
    libbt-vendor
PRODUCT_COPY_FILES += \
    frameworks/native/data/etc/android.hardware.bluetooth.xml:$(TARGET_COPY_OUT_VENDOR)/etc/permissions/android.hardware.bluetooth.xml \
    frameworks/native/data/etc/android.hardware.bluetooth_le.xml:$(TARGET_COPY_OUT_VENDOR)/etc/permissions/android.hardware.bluetooth_le.xml \
    $(LOCAL_PATH)/bluetooth/bt_vendor.conf:$(TARGET_COPY_OUT_VENDOR)/etc/bluetooth/bt_vendor.conf \
    $(LOCAL_PATH)/bluetooth/init.q20.bluetooth.rc:$(TARGET_COPY_OUT_VENDOR)/etc/init/init.q20.bluetooth.rc \
    $(LOCAL_PATH)/bluetooth/q20-bt-addr.sh:$(TARGET_COPY_OUT_VENDOR)/bin/q20-bt-addr.sh
# Bluetooth firmware patch file (.hcd) of the BCM4334: like the Wi-Fi files, the phone's own file,
# placed in /mnt/vendor/q20-firmware at boot (FW_PATCHFILE_LOCATION of bluetooth/vnd_classic.txt).
# Without it libbt brings the chip up on its ROM firmware, unpatched ("vendor lib preload failed to
# open", hardware.c). A copy in the image only with Q20_FIRMWARE_IN_IMAGE=true:
ifeq ($(Q20_FIRMWARE_IN_IMAGE),true)
ifneq ($(wildcard $(Q20_WIFI_BLOBS)/vendor/firmware/BCM4334B0.hcd),)
PRODUCT_COPY_FILES += \
    $(Q20_WIFI_BLOBS)/vendor/firmware/BCM4334B0.hcd:$(TARGET_COPY_OUT_VENDOR)/firmware/BCM4334B0.hcd
else
$(warning Q20: Q20_FIRMWARE_IN_IMAGE=true but no Bluetooth patch file at $(Q20_WIFI_BLOBS)/vendor/firmware/BCM4334B0.hcd)
endif
endif
# Time limit for HCI start-up (power, patch download, address write). Past the default 2900 ms the
# Bluetooth process aborts (system/bt hci/src/hci_layer.cc). 8 seconds also covers trials at a low
# baud rate (at 115200 the download alone takes about 5 seconds).
# The bluetooth_prop context cannot be written by vendor_init, so the value goes to /system/etc/prop.default.
PRODUCT_SYSTEM_DEFAULT_PROPERTIES += \
    bluetooth.enable_timeout_ms=8000
# A2DP: the AOSP default path. The audio HAL service also registers Bluetooth audio HAL 2.1
# (hardware/interfaces/audio/common/all-versions/default/service/service.cpp) and the stack looks
# that HAL up in the VINTF manifest (system/bt audio_hal_interface/hal_version_manager.h). No new
# SELinux allow rule is needed (the hwservice is labelled hal_audio_hwservice and bluetooth is a
# hal_audio client: system/sepolicy private/hwservice_contexts, private/bluetooth.te).
PRODUCT_PACKAGES += \
    android.hardware.bluetooth.audio@2.0-impl \
    audio.bluetooth.default
else
# Q20_WITH_BLUETOOTH=false: without the HAL, remove the feature declaration so that
# BluetoothService does not start (see the head of configs/q20-no-bluetooth.xml). handheld_core_hardware.xml declares
# android.hardware.bluetooth, so leaving the feature file out is not enough.
PRODUCT_COPY_FILES += \
    $(LOCAL_PATH)/configs/q20-no-bluetooth.xml:$(TARGET_COPY_OUT_VENDOR)/etc/permissions/q20-no-bluetooth.xml
endif

# ---------------------------------------------------------------------------
# Audio
# ---------------------------------------------------------------------------
# Q20_AUDIO_HAL picks the primary audio HAL. caf for both flavours since the release kernel has the
# sound card (kernel patch 0148); before, it was opt-in and the standard flavour fixed the stub.
# caf  : audio.primary.msm8960, the CAF HAL of hardware/qcom-caf/msm8960/audio (hal/ with the
#        msm8960 platform), for the kernel's sound card q20-classic-snd. The speaker, the earpiece
#        and the handset microphone, 48 kHz, fixed codec gains, no calibration library. Voice of
#        circuit-switched calls only behind the voice gate (Q20_WITH_TELEPHONY=true; upstream's gate
#        is the dev flavour), which adds ro.vendor.q20.audio.voice=true (audio/voice.prop,
#        BoardConfig.mk "Audio") and needs a kernel started with q20_audio_voice=on (kernel
#        patches 0169-0172, in both Android configurations since 0217).
#        Files in audio/:
#          mixer_paths.xml                      codec and DSP settings of the speaker, earpiece
#                                               ("handset"), microphone and use-case paths
#                                               ("voice-call" among them)
#          audio_platform_info.xml              only the primary output and input may open the card,
#                                               and the voice-call use case PCM device 3
#          primary_audio_policy_configuration.xml  the policy's primary module (speaker, built-in mic)
#          primary_audio_policy_configuration_voice.xml  the same plus the earpiece; installed in
#                                               its place behind the voice gate (below)
#          voice.prop                           ro.vendor.q20.audio.voice=true (voice gate only)
#        Build switches in BoardConfig.mk ("Audio"); the voice-call switches come from patches of
#        android/lineage-18.1/series.txt (apply them first). Host test: audio/hosttest/.
#        The files are copies of upstream's 12L ones (commits c141f21, c236e73, ba0e3d7). Needs a kernel
#        with upstream's audio patches (upstream 0081-0091, 0094, 0095; 0099-0109, 0112, 0113 of the
#        fork's series; in both Android configurations since 0148) and a command line with
#        q20_audio=play,pll4vote,rebootbus,adoptsat q20_audio_amp=pm:18, which the four boot
#        configurations carry (docs/hardware/audio.md); without the sound card the HAL waits about
#        40 s for it and the policy has no primary output.
#        Run on a phone with the test kernel and the dev flavour (2026-12-08 and since); the standard
#        flavour and the release kernel have not been booted on a phone.
# stub : AOSP's audio.primary.default (no sound). Enough for audioserver and the system UI to come
#        up. For a kernel or a command line without the sound card: export Q20_AUDIO_HAL=stub.
# audio.primary.default is in /vendor/lib/hw with either choice (handheld_vendor.mk adds it).
# libhardware takes audio.primary.msm8960 before it when that file exists: ro.board.platform
# (msm8960) names it.
Q20_AUDIO_HAL ?= caf
ifeq ($(filter caf stub,$(Q20_AUDIO_HAL)),)
$(error Q20: Q20_AUDIO_HAL must be caf or stub, not '$(Q20_AUDIO_HAL)')
endif

PRODUCT_PACKAGES += \
    android.hardware.audio@6.0-impl \
    android.hardware.audio.effect@6.0-impl \
    android.hardware.audio.service \
    audio.r_submix.default \
    audio.usb.default \
    libaudio-resampler

ifeq ($(Q20_AUDIO_HAL),caf)
PRODUCT_PACKAGES += \
    audio.primary.msm8960
# The earpiece is in the policy only behind the voice gate: calls and apps in communication mode then
# play to it. The condition is the one under which BoardConfig.mk ("Audio") adds audio/voice.prop
# (ro.vendor.q20.audio.voice=true); keep the two the same (audio/hosttest checks it). Without the
# gate the policy is the speaker and the built-in microphone only, as before voice existed.
ifeq ($(Q20_WITH_TELEPHONY),true)
Q20_AUDIO_POLICY := primary_audio_policy_configuration_voice.xml
else
Q20_AUDIO_POLICY := primary_audio_policy_configuration.xml
endif
PRODUCT_COPY_FILES += \
    $(LOCAL_PATH)/audio/mixer_paths.xml:$(TARGET_COPY_OUT_VENDOR)/etc/mixer_paths.xml \
    $(LOCAL_PATH)/audio/audio_platform_info.xml:$(TARGET_COPY_OUT_VENDOR)/etc/audio_platform_info.xml \
    $(LOCAL_PATH)/audio/$(Q20_AUDIO_POLICY):$(TARGET_COPY_OUT_VENDOR)/etc/primary_audio_policy_configuration.xml
else
PRODUCT_PACKAGES += \
    audio.primary.default
PRODUCT_COPY_FILES += \
    frameworks/av/services/audiopolicy/config/primary_audio_policy_configuration.xml:$(TARGET_COPY_OUT_VENDOR)/etc/primary_audio_policy_configuration.xml
endif

# Top-level policy, the same for both HALs: it includes primary_audio_policy_configuration.xml
# (above) and the remote submix module.
ifeq ($(Q20_WITH_BLUETOOTH),true)
# With the Bluetooth audio module "bluetooth" (audio.bluetooth.default: A2DP) added. It differs
# from the generic file by one xi:include line.
PRODUCT_COPY_FILES += \
    $(LOCAL_PATH)/bluetooth/audio_policy_configuration_bt.xml:$(TARGET_COPY_OUT_VENDOR)/etc/audio_policy_configuration.xml \
    frameworks/av/services/audiopolicy/config/bluetooth_audio_policy_configuration.xml:$(TARGET_COPY_OUT_VENDOR)/etc/bluetooth_audio_policy_configuration.xml
else
PRODUCT_COPY_FILES += \
    frameworks/av/services/audiopolicy/config/audio_policy_configuration_generic.xml:$(TARGET_COPY_OUT_VENDOR)/etc/audio_policy_configuration.xml
endif

# surround_sound_configuration_5_0.xml is xi:included by audio_policy_configuration_generic.xml.
# Without the file libxml's XInclude processing fails, the policy engine reads no volume curve at
# all (EngineConfig.cpp parseLegacyVolumeFile) and every stream gets the volume range 0…0
# (seen on the device as "Min 0 Max 0" in dumpsys audio).
PRODUCT_COPY_FILES += \
    frameworks/av/services/audiopolicy/config/surround_sound_configuration_5_0.xml:$(TARGET_COPY_OUT_VENDOR)/etc/surround_sound_configuration_5_0.xml \
    frameworks/av/services/audiopolicy/config/audio_policy_volumes.xml:$(TARGET_COPY_OUT_VENDOR)/etc/audio_policy_volumes.xml \
    frameworks/av/services/audiopolicy/config/default_volume_tables.xml:$(TARGET_COPY_OUT_VENDOR)/etc/default_volume_tables.xml \
    frameworks/av/services/audiopolicy/config/r_submix_audio_policy_configuration.xml:$(TARGET_COPY_OUT_VENDOR)/etc/r_submix_audio_policy_configuration.xml \
    frameworks/av/services/audiopolicy/config/usb_audio_policy_configuration.xml:$(TARGET_COPY_OUT_VENDOR)/etc/usb_audio_policy_configuration.xml \
    frameworks/av/media/libeffects/data/audio_effects.xml:$(TARGET_COPY_OUT_VENDOR)/etc/audio_effects.xml

# ---------------------------------------------------------------------------
# Camera: the cameras with the torch, the torch alone, or the donor HAL1 stack
# ---------------------------------------------------------------------------
# Q20_CAMERA_HAL (BoardConfig.mk computes the same default: product and board configuration must agree):
# camera: upstream's camera HAL3 (meowingwhitey/bb2droid, the 12L tree's camera/, taken on 2026-12-11),
#         as camera.q20v4l2 in camera/v4l2/: rear (S5K3H7 or OV8835, lens) and front (A2030) cameras
#         through the kernel's V4L2 capture nodes (kernel patches 0156-0158, 0166, 0205, q20_cam=v4l2),
#         raw Bayer turned into preview, YUV and JPEG on the CPU, a small 3A; the torch as the rear
#         camera's flash unit and the flashlight tile's torch. Without capture nodes (no q20_cam=v4l2 on
#         the command line, or an older kernel) it offers the torch-only camera of "torch" below.
#         Default of both flavours since the release kernel has the capture driver (kernel patch 0205)
#         and the boot configurations carry q20_cam=v4l2,pll2; the standard flavour fixes it
#         (flavours.json). What it brings in:
#           HAL      camera.q20v4l2 (ro.hardware.camera=q20v4l2, camera/v4l2/camera.prop, added by
#                    BoardConfig.mk; gralloc.q20ion gives such an image upstream's YUV buffers)
#           Service  android.hardware.camera.provider@2.4-service (32-bit) and -impl
#           Nodes    camera/v4l2/init.q20.camera.rc (the torch node's owner); the capture nodes' owner
#                    in rootdir/etc/ueventd.classic.rc; camera/v4l2/sepolicy/ (added by BoardConfig.mk)
#           VINTF    manifest_camera.xml, added by BoardConfig.mk
#           Features camera/v4l2/q20-camera.xml: camera, camera.any, camera.autofocus, camera.flash,
#                    camera.front
#           Media    camera/v4l2/media_profiles_V1_0.xml: camcorder profiles up to 720x480
#         Host test: camera/v4l2/hosttest/.
# torch : for a dev build for a kernel without the capture driver: export Q20_CAMERA_HAL=torch.
#         camera.q20 (camera/), a camera HAL module that offers one back camera with a flash unit
#         and no image capture, so that the flashlight tile of Quick Settings switches the kernel's
#         torch (/sys/class/leds/torch, q20_torch=on). Loaded by the AOSP camera
#         provider 2.4 (legacy wrapper, instance legacy/0). What it brings in:
#           HAL      camera.q20 (ro.hardware.camera=q20, camera/camera.prop, added by BoardConfig.mk)
#           Service  android.hardware.camera.provider@2.4-service (32-bit) and -impl, user cameraserver
#           Node     camera/init.q20.camera.rc (owner of the brightness node), camera/sepolicy/ (its own
#                    type, write access for the camera HAL alone; added by BoardConfig.mk)
#           VINTF    manifest_camera.xml (ICameraProvider 2.4 legacy/0), added by BoardConfig.mk
#           Feature  camera/q20-camera-flash.xml: android.hardware.camera.flash alone, which the tile
#                    needs; no android.hardware.camera, since nothing takes pictures
#         Without the node (another kernel, q20_torch=off) the HAL offers no camera and the tile stays
#         unavailable. Camera apps see a camera that does not open. Default of both flavours until the
#         release kernel got the capture driver. Host test: camera/hosttest/.
# none  : no camera HAL, no provider, no camera feature (the camera service runs with no camera).
#         For a dev build for a kernel without the torch: export Q20_CAMERA_HAL=none.
# donor : dev flavour only, never a default. Qualcomm's HAL1 with the mm-camera daemon, 3A, JPEG and tuning
#         libraries of the Motorola Moto X 2013 (Android 5.1), fetched at build time and never in this repository
#         or in a published image: camera/donor/ (README.md there; donor.mk has the chain, fetch-donor.sh the files
#         and why each is needed, BoardConfigDonor.mk the board side). Needs a test kernel with the camera stack
#         (q20_cam=stack, kernel patches 0132-0139) and the ION gralloc (androidboot.q20.gfx=adreno or sw-ion). The
#         torch keeps working: the wrapper camera.msm8960 drives the same node as camera.q20.
Q20_CAMERA_HAL ?= camera
ifeq ($(filter torch camera none donor,$(Q20_CAMERA_HAL)),)
$(error Q20: Q20_CAMERA_HAL must be torch, camera, none or donor, not '$(Q20_CAMERA_HAL)')
endif
ifeq ($(Q20_CAMERA_HAL),torch)
PRODUCT_PACKAGES += \
    android.hardware.camera.provider@2.4-impl \
    android.hardware.camera.provider@2.4-service \
    camera.q20
PRODUCT_COPY_FILES += \
    $(LOCAL_PATH)/camera/init.q20.camera.rc:$(TARGET_COPY_OUT_VENDOR)/etc/init/init.q20.camera.rc \
    $(LOCAL_PATH)/camera/q20-camera-flash.xml:$(TARGET_COPY_OUT_VENDOR)/etc/permissions/q20-camera-flash.xml
endif
ifeq ($(Q20_CAMERA_HAL),camera)
PRODUCT_PACKAGES += \
    android.hardware.camera.provider@2.4-impl \
    android.hardware.camera.provider@2.4-service \
    camera.q20v4l2
PRODUCT_COPY_FILES += \
    $(LOCAL_PATH)/camera/v4l2/init.q20.camera.rc:$(TARGET_COPY_OUT_VENDOR)/etc/init/init.q20.camera.rc \
    $(LOCAL_PATH)/camera/v4l2/q20-camera.xml:$(TARGET_COPY_OUT_VENDOR)/etc/permissions/q20-camera.xml \
    $(LOCAL_PATH)/camera/v4l2/media_profiles_V1_0.xml:$(TARGET_COPY_OUT_VENDOR)/etc/media_profiles_V1_0.xml
endif
ifeq ($(Q20_CAMERA_HAL),donor)
include $(LOCAL_PATH)/camera/donor/donor.mk
endif
# Q20 Camera Test (org.bb2droid.camtest, upstream's): preview of each camera with a rotation
#   override, stills, the reported orientation, as /vendor/app/Q20CamTest. Its source is
#   tools/camera-test-app; install-device-tree.sh copies it to camera-test-app/ of this tree and the
#   build compiles it there, as for Q20HwTest. A tool for work on the camera: only in dev images, and
#   only with the HAL3 (Q20_CAMERA_HAL=camera), because the torch-only HAL has no camera for it to
#   show. It asks for its one runtime permission (camera) itself.
ifeq ($(Q20_CAMERA_HAL)-$(or $(BB2DROID_FLAVOUR),dev),camera-dev)
PRODUCT_PACKAGES += \
    Q20CamTest
endif
# Camera app: LineageOS's Snap from the 18.1 tree (packages/apps/Snap, package org.lineageos.snap),
#   the app that the LineageOS 18.1 HAL1 precedents ship (docs/hardware/camera-sources.md). It
#   replaces AOSP's Camera2 (LOCAL_OVERRIDES_PACKAGES) and brings its own privileged permission list,
#   which ro.control_privapp_permissions=enforce needs. In the image since 2026-12-09 at the user's
#   request, with pictures since the capture HAL (2026-12-24). Two changes for this phone: zero shutter
#   lag is off (overlay/packages/apps/Snap), and Space, Enter and the trackpad take the picture and zoom
#   (packages_apps_Snap-q20-shutter-and-zoom-keys.patch in android/lineage-18.1/series.txt).
PRODUCT_PACKAGES += \
    Snap

# ---------------------------------------------------------------------------
# Media: software codecs only (Codec2 swcodec APEX + the Google OMX lists). VIDC hardware codecs
# are left for later.
# ---------------------------------------------------------------------------
PRODUCT_COPY_FILES += \
    frameworks/av/media/libstagefright/data/media_codecs_google_audio.xml:$(TARGET_COPY_OUT_VENDOR)/etc/media_codecs_google_audio.xml \
    frameworks/av/media/libstagefright/data/media_codecs_google_video_le.xml:$(TARGET_COPY_OUT_VENDOR)/etc/media_codecs_google_video_le.xml \
    $(LOCAL_PATH)/configs/media_codecs.xml:$(TARGET_COPY_OUT_VENDOR)/etc/media_codecs.xml
# The OMX service itself is declared in manifest.xml even with no vendor OMX codec: on Android 11
#   MediaCodecList fails as a whole when IOmxStore is missing.
# To enable hardware codecs ([flo][htc]): libOmxVdec libOmxVenc libOmxCore libstagefrighthw
#   libc2dcolorconvert, debug.stagefright.ccodec=0 and the VIDC firmware in /vendor/firmware.
# Reference trees needed extra seccomp policy on 3.4: [flo] seccomp_policy/mediaextractor.policy,
#   [klte] seccomp/mediacodec.policy. Take them if a media process dies with SIGSYS.

# ---------------------------------------------------------------------------
# Scheduling: task profiles on the cpu controller (see "CPU groups" in init.classic.rc)
# ---------------------------------------------------------------------------
PRODUCT_COPY_FILES += \
    $(LOCAL_PATH)/configs/task_profiles.json:$(TARGET_COPY_OUT_VENDOR)/etc/task_profiles.json

# ---------------------------------------------------------------------------
# DRM: clearkey only (software). No Widevine.
# ---------------------------------------------------------------------------
PRODUCT_PACKAGES += \
    android.hardware.drm@1.3-service.clearkey

# ---------------------------------------------------------------------------
# Google Play services: MindTheGapps 12.1.0 arm
# ---------------------------------------------------------------------------
# Off by default: Google apps are not in the repository and not in a default image. To add them,
# run install-device-tree.sh with BB2DROID_GAPPS_ZIP naming a package you supply (it checks the zip
# against its sha256, unpacks it to vendor/q20-gapps/ in the source tree and puts gapps/q20-gapps.mk
# and Android.mk next to it), then build with Q20_WITH_GMS=true. With the switch on and the
# fragment missing the build goes on without GMS (a warning only).
# The set is chosen with Q20_GMS_SET=core (default) | full.
Q20_WITH_GMS ?= false
ifeq ($(Q20_WITH_GMS),true)
ifneq ($(wildcard vendor/q20-gapps/q20-gapps.mk),)
$(call inherit-product, vendor/q20-gapps/q20-gapps.mk)
else
$(warning Q20: vendor/q20-gapps/q20-gapps.mk is missing. Run install-device-tree.sh first (building without GMS))
endif
endif

# ---------------------------------------------------------------------------
# Dialer, for an image without telephony (no RIL, config_voice_capable=false).
# One app, the LineageOS Dialer, is added so that the default action of the call key, dial
# (q20-keys.sh), has a screen to open. TeleService and Telecom are already in aosp_base. The product
# as a whole is not switched to a telephony product (Q20_WITH_TELEPHONY=true, lineage_classic.mk).
# ---------------------------------------------------------------------------
Q20_WITH_DIALER ?= true
ifeq ($(Q20_WITH_DIALER),true)
ifneq ($(Q20_WITH_TELEPHONY),true)
PRODUCT_PACKAGES += \
    Dialer
endif
endif

# ---------------------------------------------------------------------------
# Telephony: Q20_WITH_TELEPHONY, which makes a telephony product with the Dialer, TeleService and rild
# of telephony_vendor.mk (lineage_classic.mk). On in the standard flavour (flavours.json), off by
# default in dev. Upstream's QMI RIL (docs/hardware/telephony.md). A build with it on needs the RIL
# module libril-q20 in Q20_RIL_DIR (default ril/ next to this file) and stops without it: a module
# missing from PRODUCT_PACKAGES is otherwise left out without a word (build/make/core/main.mk checks
# only with PRODUCT_ENFORCE_PACKAGES_EXIST), and rild would then restart over and over on a failed
# dlopen.
#   RIL       rild and libril of hardware/ril with the vendor library /vendor/lib/libril-q20.so
#             (rild.libpath and rild.libargs in telephony/telephony.prop), ril/: upstream's
#             libq20-ril under this fork's name. The kernel has to be started with q20_modem=cntl
#             (calls, SMS) or data, and q20_modem_allow=wms,voice,head; without /dev/smdcntl0 the radio
#             stays unavailable
#   Access    telephony/init.q20.telephony.rc: the QMUX nodes /dev/smdcntl0-9, which exist only
#             with q20_modem=, to the radio user; telephony/sepolicy/ (added by BoardConfig.mk)
#   VINTF     manifest_telephony.xml (IRadio 1.1 slot1), added by BoardConfig.mk
#   Feature   android.hardware.telephony.gsm.xml
#   Defaults  mobile data and data roaming off after a fresh installation, LTE/GSM/WCDMA as the
#             network preference the modem already has, one CALL_RING per incoming call, no
#             lock-screen prompt without a SIM (system properties: vendor_init may not write
#             default_prop; upstream's ril.prop)
#   SMS,      config_voice_capable and config_sms_capable true in overlay-telephony/, put first
#   calls     below, and the RIL's subsets on in telephony/ril.prop (BoardConfig.mk)
# ---------------------------------------------------------------------------
ifeq ($(Q20_WITH_TELEPHONY),true)
Q20_RIL_DIR ?= $(LOCAL_PATH)/ril
ifeq ($(wildcard $(Q20_RIL_DIR)/Android.bp $(Q20_RIL_DIR)/Android.mk),)
$(error Q20: Q20_WITH_TELEPHONY=true needs the RIL module libril-q20 in $(Q20_RIL_DIR) (not ported yet, docs/hardware/telephony.md step T4))
endif
PRODUCT_PACKAGES += \
    libril-q20
PRODUCT_COPY_FILES += \
    frameworks/native/data/etc/android.hardware.telephony.gsm.xml:$(TARGET_COPY_OUT_VENDOR)/etc/permissions/android.hardware.telephony.gsm.xml \
    $(LOCAL_PATH)/telephony/init.q20.telephony.rc:$(TARGET_COPY_OUT_VENDOR)/etc/init/init.q20.telephony.rc
PRODUCT_SYSTEM_DEFAULT_PROPERTIES += \
    ro.com.android.mobiledata=false \
    ro.com.android.dataroaming=false \
    ro.telephony.default_network=9 \
    ro.telephony.call_ring.multiple=false \
    keyguard.no_require_sim=true
DEVICE_PACKAGE_OVERLAYS := $(LOCAL_PATH)/overlay-telephony $(DEVICE_PACKAGE_OVERLAYS)
endif

# ---------------------------------------------------------------------------
# HALs that depend on kernel drivers
# ---------------------------------------------------------------------------
# Lights (LM3585 backlight + PM8922 RGB). Shipped by default: with q20_bl=on on its command line
#   the kernel provides /sys/class/leds/lcd-backlight/brightness (0–255). Without that node the HAL
#   does not die; only its writes fail.
#   [flo]: android.hardware.light@2.0-impl android.hardware.light@2.0-service lights.msm8960
#   lights.msm8960 (hardware/qcom-caf/msm8960/display/liblight) writes
#   /sys/class/leds/lcd-backlight, red, green and blue. With the kernel LEDs named that way no new
#   HAL is needed. red, green and blue (the notification LED, with the blink attributes the HAL
#   writes through /sys/class/leds/red/device/) exist only with q20_led=on on the kernel command
#   line (board-q20-led.c), which the boot configurations set since 0.3.1; the registers were checked
#   on a phone on 2026-12-18 (docs/hardware/notification-led.md). The HAL has no battery
#   light (overlay-lineage: config_deviceLightCapabilities).
#   Composer 2.1 has no brightness control, so 12L sets the backlight through the lights HAL.
#   Without the HAL the brightness is fixed.
Q20_WITH_LIGHTS ?= true
ifeq ($(Q20_WITH_LIGHTS),true)
PRODUCT_PACKAGES += \
    android.hardware.light@2.0-impl \
    android.hardware.light@2.0-service \
    lights.msm8960
# BoardConfig.mk adds the VINTF fragment manifest_lights.xml under the same switch.
endif

# Vibrator (PM8922 VIB_DRV; timed_output "vibrator" from the kernel's board-q20-vib.c).
#   The node exists only with q20_vib=on on the kernel command line. Without it the HAL service
#   starts but on() fails (no vibration, nothing else).
#   Q20_VIBRATOR_HAL := lineage (default) hardware/lineage/interfaces/vibrator/1.0-lineage:
#       /sys/devices/virtual/timed_output/vibrator/{enable,vtg_level,vtg_min,vtg_max}. Has strength
#       control (setAmplitude) and the CLICK effect. The kernel reports vtg_min 25 and vtg_max 30
#       (units of 100 mV: 2.5–3.0 V). The executable label (hal_vibrator_default_exec) and the
#       sysfs label (sysfs_vibrator) are in device/lineage/sepolicy/common.
#   Q20_VIBRATOR_HAL := aosp  [htc]: android.hardware.vibrator@1.0-impl + -service +
#       vibrator.default (libhardware): uses only /sys/class/timed_output/vibrator/enable (or
#       /sys/class/leds/vibrator when that is missing). No strength control. Without the node the
#       HAL cannot open and the service is not registered (Android sees no vibrator).
#   The AIDL default implementation of 12L AOSP (android.hardware.vibrator-service.example) is an
#   example that drives no hardware, so it is not used.
Q20_WITH_VIBRATOR ?= true
Q20_VIBRATOR_HAL ?= lineage
ifeq ($(Q20_WITH_VIBRATOR),true)
ifeq ($(Q20_VIBRATOR_HAL),aosp)
PRODUCT_PACKAGES += \
    android.hardware.vibrator@1.0-impl \
    android.hardware.vibrator@1.0-service \
    vibrator.default
else
PRODUCT_PACKAGES += \
    android.hardware.vibrator@1.0-service.lineage
endif
# BoardConfig.mk adds the VINTF fragment manifest_vibrator.xml (HIDL 1.0 IVibrator/default, the
# same for both implementations) under the same switch.
endif

# Sensors (GSBI12 I2C: LIS3DSH accelerometer, MPU-3050 gyroscope, AMI306 magnetometer, RPR-0400
# light and proximity).
#   The input devices (q20-accel, q20-gyro, q20-mag, q20-light, q20-prox) exist only with
#   q20_sensors=on on the kernel command line. Without it the HAL opens with an empty list and the
#   service runs (there are just no sensors). The holster switch q20-hall is not a sensor: it is the
#   SW_LID of InputReader.
#   sensors.q20 (sensors/): our own libhardware HAL (device API 1_3) reading evdev. Why DASH was not
#     imported is explained at the top of sensors.c.
#   android.hardware.sensors@1.0-impl/-service: AOSP's HIDL 1.0 passthrough wrapper. The 12L
#     SensorService accepts 1.0.
#   init.q20-sensors.rc: overrides the service to add the input group (/dev/input/event* is
#     root:input 0660) and creates /data/vendor/sensors (magnetometer calibration). It pairs with
#     the sensor lines of ueventd.classic.rc (enable, poll_delay → system).
#     Security weakening: the sensor service (uid system) can also read the keyboard and touch
#     evdev nodes (see the head of that file).
#   overlay-sensors/: rotation, automatic brightness, sleep in the holster. It must come before
#     overlay/ to win (earlier entries of the list take priority; see the head of its config.xml).
#   Feature declarations: one per sensor the kernel provides, the gyroscope included (the chip at
#     0x69 is an MPU-3050 that BB10 leaves asleep; the kernel wakes it before identifying it). Apps
#     that require a feature are hidden from or refused on a phone that does not declare it.
#   sensors/hosttest/: host test of sensors.q20 against a fake sysfs and event pipes.
#   BoardConfig.mk adds the VINTF fragment manifest_sensors.xml and the property file sensors.prop
#   (ro.hardware.sensors=q20) under the same switch.
Q20_WITH_SENSORS ?= true
ifeq ($(Q20_WITH_SENSORS),true)
PRODUCT_PACKAGES += \
    android.hardware.sensors@1.0-impl \
    android.hardware.sensors@1.0-service \
    sensors.q20
PRODUCT_COPY_FILES += \
    $(LOCAL_PATH)/rootdir/etc/init.q20-sensors.rc:$(TARGET_COPY_OUT_VENDOR)/etc/init/init.q20-sensors.rc \
    frameworks/native/data/etc/android.hardware.sensor.accelerometer.xml:$(TARGET_COPY_OUT_VENDOR)/etc/permissions/android.hardware.sensor.accelerometer.xml \
    frameworks/native/data/etc/android.hardware.sensor.compass.xml:$(TARGET_COPY_OUT_VENDOR)/etc/permissions/android.hardware.sensor.compass.xml \
    frameworks/native/data/etc/android.hardware.sensor.gyroscope.xml:$(TARGET_COPY_OUT_VENDOR)/etc/permissions/android.hardware.sensor.gyroscope.xml \
    frameworks/native/data/etc/android.hardware.sensor.light.xml:$(TARGET_COPY_OUT_VENDOR)/etc/permissions/android.hardware.sensor.light.xml \
    frameworks/native/data/etc/android.hardware.sensor.proximity.xml:$(TARGET_COPY_OUT_VENDOR)/etc/permissions/android.hardware.sensor.proximity.xml
DEVICE_PACKAGE_OVERLAYS := $(LOCAL_PATH)/overlay-sensors $(DEVICE_PACKAGE_OVERLAYS)
endif

# ---------------------------------------------------------------------------
# NFC
# ---------------------------------------------------------------------------
# The Broadcom BCM20795 on GSBI8 (kernel patch 0224, /dev/bcm2079x-i2c): AOSP's NfcNci and libnfc-nci, the
#   HAL AOSP keeps for this family (hardware/broadcom/nfc) behind android.hardware.nfc@1.0-service with
#   LineageOS's impl-bcm (AOSP's own impl asks for "nfc_nci" and refuses a module of another name), and
#   nfc/libnfc-nci.conf, which says what it may do: read and write tags. No firmware goes into the
#   controller. Only android.hardware.nfc is declared, not hce, hcef, uicc or ese: the phone does not
#   act as a card. A kernel without the node leaves the service waiting and NFC off.
#   BoardConfig.mk adds manifest_nfc.xml under the same switch; the node's
#   permissions are in rootdir/etc/ueventd.classic.rc.
Q20_WITH_NFC ?= true
ifeq ($(Q20_WITH_NFC),true)
PRODUCT_PACKAGES += \
    NfcNci \
    Tag \
    com.android.nfc_extras \
    android.hardware.nfc@1.0-impl-bcm \
    android.hardware.nfc@1.0-service \
    nfc_nci.bcm2079x.default
PRODUCT_COPY_FILES += \
    $(LOCAL_PATH)/nfc/libnfc-nci.conf:$(TARGET_COPY_OUT_VENDOR)/etc/libnfc-nci.conf \
    frameworks/native/data/etc/android.hardware.nfc.xml:$(TARGET_COPY_OUT_VENDOR)/etc/permissions/android.hardware.nfc.xml
endif

# Thermal HAL: android.hardware.thermal@2.0-service.classic (thermal/), our own HIDL 2.0 service on
#   the kernel's zones tsens_tz_sensor0..4 ("soc", type CPU) and q20_battery ("battery", only with
#   q20_batt=on,...,adc), thresholds below the kernel's own (q20_thermal.c), 10 C lower while the
#   kernel says its SoC temperatures are an estimate (tsens_calibration). The service code is that
#   of hardware/interfaces/thermal/2.0/default. Off by default: it has passed its host test
#   (thermal/hosttest/) but has not been built by an Android build or run on a phone yet. The
#   module installs its own rc and VINTF fragment; the labels are in sepolicy/vendor.
Q20_WITH_THERMAL_HAL ?= false
ifeq ($(Q20_WITH_THERMAL_HAL),true)
PRODUCT_PACKAGES += \
    android.hardware.thermal@2.0-service.classic
endif

# Lineage Health (charging control): there is no vendor.lineage.health HAL, so the feature
#   declaration org.lineageos.health is removed. With the declaration but no service, LineageParts
#   crashes with "Unable to get HealthInterfaceService". Details at the head of that file.
PRODUCT_COPY_FILES += \
    $(LOCAL_PATH)/configs/q20-no-lineage-health.xml:$(TARGET_COPY_OUT_VENDOR)/etc/permissions/q20-no-lineage-health.xml

# Power HAL: [flo][htc][klte] use android.hardware.power-service-qti +
#   android.hardware.power.stats@1.0-service.mock. Not included. The cpufreq governor and the input
#   boost are left at fixed values in init.classic.rc.
# Thermal: the kernel's battery and thermal board code (q20_thermal=, board-q20-batt.c) does the
#   protecting: it reads TSENS itself (msm_thermal and msm8960_tsens are not built) and shuts down
#   at its critical levels. The Thermal HAL below only shows the temperatures to Android and lets
#   it shut down in order a little earlier (docs/hardware/thermal.md).
# Memtrack: memtrack.msm8960, with the Adreno graphics fragment (graphics/).

# ---------------------------------------------------------------------------
# ZRAM (together with zramsize in the fstab)
# ---------------------------------------------------------------------------
# The size is provisional until measured. [flo] has no zram in its fstab, [blue] uses 768 MiB (with
# 1 GiB of RAM), [klte] uses swapon_all.
