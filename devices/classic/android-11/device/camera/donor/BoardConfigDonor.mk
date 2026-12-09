# SPDX-License-Identifier: Apache-2.0
# Copyright The bb2droid Authors
#
# BlackBerry Classic (Q20): board fragment of Q20_CAMERA_HAL=donor. BoardConfig.mk includes it with that value only
# (VINTF section, next to the torch lines); the product side is camera/donor/donor.mk.
#
# LineageOS 18.1 switches used, and where they act (vendor/lineage@9acedc7d0e38 config/BoardConfigSoong.mk and
# build/soong/Android.bp; bionic@b67b03356ceb linker/linker.cpp and linker_main.cpp):
#   TARGET_PROCESS_SDK_VERSION_OVERRIDE  compiled into the linker (-DSDK_VERSION_OVERRIDES): "<path>=<sdk>", the target
#                                        SDK the linker assumes for an executable whose /proc/self/exe is <path>
#   TARGET_LD_SHIM_LIBS                  compiled into the linker (-DLD_SHIM_LIBS): "<real path of a library or
#                                        executable>|<shim library>"; the shim is loaded as an extra DT_NEEDED of
#                                        that file, ahead of its own (load_library), so its symbols are found first.
#                                        An entry whose path does not exist is skipped (parse_LD_SHIM_LIBS)
# Both change the linker, so a donor build differs from a torch build in the system image as well
# (/system/bin/linker), not only in vendor.
#
# Not set, because LineageOS 18.1 no longer reads them (no consumer in build/, vendor/lineage/, bionic/ of the tree):
#   BOARD_USES_LEGACY_MMAP, USE_DEVICE_SPECIFIC_CAMERA. TARGET_NEEDS_PLATFORM_TEXT_RELOCATIONS (already in
#   BoardConfig.mk) has no consumer either; on 18.1 a 32-bit library with DT_TEXTREL loads only into a process whose
#   target SDK is below 23 (linker.cpp, soinfo::link_image), which is what the overrides below provide.

# VINTF: the legacy camera provider, passthrough, so that cameraserver loads it (and the HAL) in its own process.
DEVICE_MANIFEST_FILE += $(DEVICE_PATH)/camera/donor/manifest_camera_donor.xml

# ro.hardware.camera=msm8960 (the wrapper module camera.msm8960), camera2.portability.force_api=1 and the daemon's
# switches (camera/donor/camera-donor.prop -> /vendor/build.prop).
TARGET_VENDOR_PROP += $(DEVICE_PATH)/camera/donor/camera-donor.prop

# SELinux: the torch node's type (camera/sepolicy, shared with the torch build) and the donor rules.
BOARD_VENDOR_SEPOLICY_DIRS += \
    $(DEVICE_PATH)/camera/sepolicy \
    $(DEVICE_PATH)/camera/donor/sepolicy

# Target SDK 22 for the two processes that load donor libraries with text relocations, which the Android 11 linker
# refuses from SDK 23 on: libmmjpeg.so (10 R_ARM_RELATIVE in .text) and libl6lencgain.so (1) are DT_NEEDED by both,
# libAlAisLib.so (1) is dlopen()ed in the daemon.
#   cameraserver       hosts the passthrough provider, hence camera.vendor.msm8960.so -> libmmjpeg_interface -> ... ->
#                      libmmjpeg.so, and -> libmotcameracalibration.so -> libl6lencgain.so. /system/bin/cameraserver
#                      is a plain file in the system image (not an APEX binary), so that is its real path
#   mm-qcamera-daemon  liboemcamera.so -> libmmjpeg.so, libmotcameracalibration.so -> libl6lencgain.so
# Real paths: this tree has a vendor partition, so /vendor/bin, not the /system/vendor/bin of the Xiaomi precedent
# (whose vendor is a folder of system). The provider service binary (/vendor/bin/hw/...provider@2.4-service) is not
# in a donor image and loads nothing here. Security weakening: text relocations and the other pre-API-23 linker
# leniencies for these two processes.
# /system/bin/mediaserver=22 (Xiaomi sets it) only matters with TARGET_HAS_LEGACY_CAMERA_HAL1; on 18.1 without it,
# mediaserver records through the camera service and loads none of these libraries.
TARGET_PROCESS_SDK_VERSION_OVERRIDE += \
    /system/bin/cameraserver=22 \
    /vendor/bin/mm-qcamera-daemon=22

# Shims, both in mm-qcamera-daemon (camera/donor/shim_*.cpp say what each one provides):
#   libmot_sensorlistener.so  old SensorManager: Singleton statics, default constructor, createEventQueue()
#   libmmcamera_frameproc.so  old GraphicBuffer constructor and lock()
# The HAL (camera.vendor.msm8960.so) and the daemon executable leave no symbol unresolved on Android 11.
TARGET_LD_SHIM_LIBS += \
    /vendor/lib/libmot_sensorlistener.so|libshim_q20_sensorlistener.so \
    /vendor/lib/libmmcamera_frameproc.so|libshim_q20_graphicbuffer.so

# Not set: TARGET_SPECIFIC_CAMERA_PARAMETER_LIBRARY. Every CameraParameters symbol the HAL imports (128) exists in
# Android 11's libcamera_client.
# Not set: TARGET_HAS_LEGACY_CAMERA_HAL1 (Sony huashan). It moves the camera service into mediaserver, overrides
# cameraserver and changes system-side modules (frameworks/av, -DNO_CAMERA_SERVER). Motorola's 5.1 HAL ran in
# mediaserver on 5.1, but nothing found in it needs that process; Xiaomi's 18.1 HAL1 runs in cameraserver. Fallback
# if the HAL turns out to depend on mediaserver: set it, add /system/bin/mediaserver=22 above, and move the restart
# of init.q20.camera-donor.rc from cameraserver to media.
