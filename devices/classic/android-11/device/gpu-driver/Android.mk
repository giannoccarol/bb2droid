# SPDX-License-Identifier: Apache-2.0
# Copyright The bb2droid Authors
#
# Links for the Adreno user-space driver of an image that does not carry it (fork).
#
# The driver's files open each other by absolute path (/vendor/lib/egl/eglsubAndroid.so,
# /vendor/lib/egl/libGLESv2_adreno.so, /vendor/lib/libsc-a2xx.so) and by name through /vendor/lib,
# so they have to be at those paths. The vendor partition is read-only and no published image
# holds the files; what the image holds instead is one link per file into /mnt/vendor/q20-gpu, the
# tmpfs that "q20-boot.sh firmware-import" fills at boot from the firmware area. Without a driver
# on the phone the links point at nothing, nothing loads through them, and init falls back to the
# software path (init.classic.rc, "Graphics path switch").
#
# The links are made exactly when gfx-sw.mk does not copy the files themselves: with
# Q20_GPU_DRIVER_IN_IMAGE=false (fixed for the standard flavour), or when the files are not in the
# source tree. The names are those of q20-gpu-driver.txt (android/hosttest compares them).
LOCAL_PATH := $(call my-dir)

ifeq ($(TARGET_DEVICE),classic)
ifeq ($(filter %:$(TARGET_COPY_OUT_VENDOR)/lib/egl/libEGL_adreno.so,$(PRODUCT_COPY_FILES)),)

Q20_GPU_DRIVER_LINKS := $(addprefix $(TARGET_OUT_VENDOR)/, \
    lib/egl/libEGL_adreno.so \
    lib/egl/libGLESv2_adreno.so \
    lib/egl/libGLESv1_CM_adreno.so \
    lib/egl/eglsubAndroid.so \
    lib/egl/libq3dtools_adreno.so \
    lib/egl/libGLESv2S3D_adreno.so \
    lib/libgsl.so \
    lib/libadreno_utils.so \
    lib/libsc-a2xx.so \
    lib/libstlport.so)

$(Q20_GPU_DRIVER_LINKS): $(LOCAL_PATH)/q20-gpu-driver.txt
	@echo "Q20 GPU driver link: $@ -> /mnt/vendor/q20-gpu/$(notdir $@)"
	@mkdir -p $(dir $@)
	$(hide) ln -sf /mnt/vendor/q20-gpu/$(notdir $@) $@

ALL_DEFAULT_INSTALLED_MODULES += $(Q20_GPU_DRIVER_LINKS)

endif
endif
