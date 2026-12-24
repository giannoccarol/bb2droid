# SPDX-License-Identifier: Apache-2.0
# Copyright The bb2droid Authors
#
# BlackBerry Classic (Q20): product fragment of Q20_CAMERA_HAL=donor. device.mk includes it with that value only
# ("Camera"); the board side is camera/donor/BoardConfigDonor.mk. Included (not inherit-product) so that it is read
# at once, while LOCAL_PATH is still device/blackberry/classic.
#
# The stack: Qualcomm's HAL1 with the mm-camera daemon, 3A, JPEG and tuning libraries of the Motorola Moto X 2013
# (MSM8960DT, Android 5.1), against a test kernel whose camera stack speaks that daemon's ABI (kernel patches
# 0132-0139: Motorola's sensor commands 57-69 and actuator structure, media model "qcamera-90-0", the ION carve-out
# heap 25, sensor name "ov8835", the DRV201 behind cam_name 9). How the pieces sit at run time:
#   cameraserver (/system/bin/cameraserver, target SDK forced to 22, see BoardConfigDonor.mk)
#     -> android.hardware.camera.provider@2.4-impl, passthrough (camera/donor/manifest_camera_donor.xml)
#     -> camera.device@1.0-impl -> camera.msm8960 (camera/donor/CameraWrapper.cpp: parameter fix-ups, the torch)
#     -> camera.vendor.msm8960.so (Motorola's HAL1) -> libmmcamera_interface -> /dev/video*, /dev/media*
#                                                    -> /data/cam_socket<n> -> mm-qcamera-daemon
#     preview buffers: gralloc.q20ion, usage 0xc0020000 -> the camera's ION heap 25 (gralloc-ion/gralloc.cpp)
#   mm-qcamera-daemon (/vendor/bin, user camera, camera/donor/init.q20.camera-donor.rc) -> liboemcamera -> the
#     kernel's msm_camera ioctls; 3A, frame processing and the chromatix are dlopen()ed by name from /vendor/lib.
# Both precedents on LineageOS 18.1 run the HAL in the camera service process through the passthrough provider:
# Xiaomi msm8960-common (in cameraserver, as here) and Sony huashan (in mediaserver, TARGET_HAS_LEGACY_CAMERA_HAL1).
# The preview buffers need the ION gralloc: boot with androidboot.q20.gfx=sw-ion or adreno (gralloc.classic, the
# ashmem gralloc of the default sw path, has no buffer the HAL can import).
#
# The donor files are never in this repository or in a published image (camera/donor/fetch-donor.sh says why).
# They are read from $(Q20_CAMERA_BLOBS) in the source tree, filled by
#   sh device/blackberry/classic/camera/donor/fetch-donor.sh vendor/blackberry/q20/proprietary-camera
# (run from the source root, or with the absolute path of that folder; the repository copy of the script works the
# same). install-device-tree.sh leaves that folder alone: it lives beside vendor/blackberry/q20/proprietary (the
# GPU driver), not inside the device tree, which the script deletes and copies again on every run. A copy left there
# from an earlier donor build cannot reach an image without this stack: only this file names it.

# The standard flavour carries no file it may not pass on (flavours.json fixes Q20_CAMERA_HAL=camera for it and lists
# the donor files as forbidden; this is the same refusal inside the build, as for Q20_FIRMWARE_IN_IMAGE).
ifeq ($(BB2DROID_FLAVOUR),standard)
$(error Q20: the standard flavour carries no donor camera files (Q20_CAMERA_HAL=donor))
endif

Q20_CAMERA_BLOBS ?= vendor/blackberry/q20/proprietary-camera

# The sensor name the kernel driver reports (msm_camsensor_info.name; "ov8835" in board-q20-camstack.c).
# mm-qcamera-daemon matches it against its built-in table of twelve sensors, which holds both ov8835 and ov8820 (the
# same user-space code, different lens constants for EXIF), and takes the chromatix file names from that table:
#   ov8835: libchromatix_ov8835_{preview,default_video,video_hd,zsl}.so (and _ar, which no public set has). No public
#           OV8835 tuning of this generation exists, so the OV8820 files are installed under those names. Each one
#           exports only load_chromatix, which the daemon looks up after dlopen(); the file name is all that
#           differs. The HFR slot of the OV8820 table has no OV8835 counterpart.
#   ov8820: for a kernel that reports "ov8820": the five OV8820 files under their own names.
Q20_CAMERA_SENSOR ?= ov8835
ifeq ($(filter ov8835 ov8820,$(Q20_CAMERA_SENSOR)),)
$(error Q20: Q20_CAMERA_SENSOR must be ov8835 or ov8820, not '$(Q20_CAMERA_SENSOR)')
endif

# Refuse a build without the checked set, with the command that fixes it. The list and the sha256 values (published
# and, for the patched libmmcamera_frameproc.so, patched) are those embedded in fetch-donor.sh, so there is a single
# list to maintain.
ifneq ($(shell sh $(LOCAL_PATH)/camera/donor/fetch-donor.sh --verify $(Q20_CAMERA_BLOBS) >/dev/null 2>&1 && echo ok),ok)
$(error Q20: Q20_CAMERA_HAL=donor needs the Motorola camera files in $(Q20_CAMERA_BLOBS), checked against camera/donor/fetch-donor.sh, and they are missing or different. Fetch them from the source root with: sh $(LOCAL_PATH)/camera/donor/fetch-donor.sh $(Q20_CAMERA_BLOBS)   (sh $(LOCAL_PATH)/camera/donor/fetch-donor.sh --verify $(Q20_CAMERA_BLOBS) says which file). Or build with Q20_CAMERA_HAL=torch)
endif

# ---------------------------------------------------------------------------------------------------------------
# Open-source pieces (camera/donor/Android.bp)
# ---------------------------------------------------------------------------------------------------------------
# No android.hardware.camera.provider@2.4-service: the provider is passthrough, loaded into cameraserver. The
# service would register legacy/0 over hwbinder against a manifest that says passthrough.
#   camera.msm8960              the wrapper module (ro.hardware.camera=msm8960, camera-donor.prop)
#   libqc-opt                   stub in place of Qualcomm's perf lock client (qc-opt.c says why)
#   libshim_q20_sensorlistener  for libmot_sensorlistener.so  } named in TARGET_LD_SHIM_LIBS
#   libshim_q20_graphicbuffer   for libmmcamera_frameproc.so  } (BoardConfigDonor.mk)
PRODUCT_PACKAGES += \
    android.hardware.camera.provider@2.4-impl \
    camera.device@1.0-impl \
    camera.msm8960 \
    libqc-opt \
    libshim_q20_graphicbuffer \
    libshim_q20_sensorlistener

# Snap (packages/apps/Snap, lineage-18.1 df790318398b) is already in every image (device.mk, "Camera").

# ---------------------------------------------------------------------------------------------------------------
# Donor files (Motorola, through TheMuppets; see fetch-donor.sh for why each one is there)
# ---------------------------------------------------------------------------------------------------------------
# Plain copies, as gfx-sw.mk does for the GPU driver (BUILD_BROKEN_ELF_PREBUILT_PRODUCT_COPY_FILES is set in
# BoardConfig.mk). Modes come from fs_config at image time (/vendor/bin/* 0755), not from the source files.
# Everything goes to /vendor: the libraries are found by name through the default search path (as the GPU driver
# is), and the HAL module through hw_get_module_by_class("camera", "vendor") -> camera.vendor.<ro.board.platform>.
# libmmcamera_frameproc.so is the copy fetch-donor.sh patched (two allocation sizes, see there).
Q20_CAMERA_DONOR_LIBS := \
    liboemcamera.so \
    libmmcamera_interface.so \
    libmotcameracalibration.so \
    libl6lencgain.so \
    libmmcamera_statsproc31.so \
    libmmcamera_image_stab.so \
    libmmcamera_3a_legacy.so \
    libmmcamera_3a_bayer.so \
    libAisAdapter.so \
    libAlAisLib.so \
    libAlAisTune.so \
    libAlAisWrap.so \
    libmot_sensorlistener.so \
    libmmcamera_frameproc.so \
    libmmcamera_hdr_lib.so \
    libmmcamera_wavelet_lib.so \
    libadsprpc.so \
    libmot_drscene_detect.so \
    libmot_hdr.so \
    libmot_sis.so \
    libmmcamera_plugin.so \
    libmmcamera_tintless_algo.so \
    libmmcamera_tintless_wrapper.so \
    libmmjpeg_interface.so \
    libmmstillomx.so \
    libimage-jpeg-enc-omx-comp.so \
    libimage-jpeg-dec-omx-comp.so \
    libimage-omx-common.so \
    libmmjpeg.so \
    libmmmpod.so \
    libgemini.so \
    libmercury.so

PRODUCT_COPY_FILES += \
    $(Q20_CAMERA_BLOBS)/bin/mm-qcamera-daemon:$(TARGET_COPY_OUT_VENDOR)/bin/mm-qcamera-daemon \
    $(Q20_CAMERA_BLOBS)/lib/hw/camera.vendor.msm8960.so:$(TARGET_COPY_OUT_VENDOR)/lib/hw/camera.vendor.msm8960.so \
    $(foreach f,$(Q20_CAMERA_DONOR_LIBS),$(Q20_CAMERA_BLOBS)/lib/$(f):$(TARGET_COPY_OUT_VENDOR)/lib/$(f))

ifeq ($(Q20_CAMERA_SENSOR),ov8835)
PRODUCT_COPY_FILES += \
    $(foreach m,preview default_video video_hd zsl,\
        $(Q20_CAMERA_BLOBS)/lib/libchromatix_ov8820_$(m).so:$(TARGET_COPY_OUT_VENDOR)/lib/libchromatix_ov8835_$(m).so)
else
PRODUCT_COPY_FILES += \
    $(foreach m,preview default_video video_hd zsl hfr_60fps,\
        $(Q20_CAMERA_BLOBS)/lib/libchromatix_ov8820_$(m).so:$(TARGET_COPY_OUT_VENDOR)/lib/libchromatix_ov8820_$(m).so)
endif

# ---------------------------------------------------------------------------------------------------------------
# Init, features, media profiles
# ---------------------------------------------------------------------------------------------------------------
#   init.q20.camera.rc        the torch node's owner (cameraserver), the same file as Q20_CAMERA_HAL=torch: the
#                             wrapper drives the torch from cameraserver, also user cameraserver
#   init.q20.camera-donor.rc  owner and mode of the camera nodes, the daemon, the restart of cameraserver
#   flash-autofocus.xml       android.hardware.camera, .any, .autofocus, .flash (back camera only; no .front until
#                             the MT9D015 has a driver). Replaces q20-camera-flash.xml of the torch build
#   media_profiles_V1_0.xml   camcorder profiles for camera 0 (without it MediaProfiles falls back to CIF/QCIF)
PRODUCT_COPY_FILES += \
    $(LOCAL_PATH)/camera/init.q20.camera.rc:$(TARGET_COPY_OUT_VENDOR)/etc/init/init.q20.camera.rc \
    $(LOCAL_PATH)/camera/donor/init.q20.camera-donor.rc:$(TARGET_COPY_OUT_VENDOR)/etc/init/init.q20.camera-donor.rc \
    frameworks/native/data/etc/android.hardware.camera.flash-autofocus.xml:$(TARGET_COPY_OUT_VENDOR)/etc/permissions/android.hardware.camera.flash-autofocus.xml \
    $(LOCAL_PATH)/camera/donor/media_profiles_V1_0.xml:$(TARGET_COPY_OUT_VENDOR)/etc/media_profiles_V1_0.xml
