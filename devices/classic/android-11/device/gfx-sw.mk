# SPDX-License-Identifier: Apache-2.0
# Copyright The bb2droid Authors
#
# BlackBerry Classic (Q20): graphics product fragment for software rendering (the safe baseline)
#
# device.mk includes it with Q20_GFX=sw (the default and the only supported value). The GPU is
# selected at boot (androidboot.q20.gfx, end of this file), not by a separate build.
#
# The path (all in user space; the kernel only has to provide /dev/graphics/fb0 and ashmem):
#   apps, SurfaceFlinger, bootanimation → libEGL/GLES_swiftshader (CPU, LLVM JIT) → ashmem buffers (gralloc.classic)
#   SurfaceFlinger (GLES RenderEngine, all client composition) → composer@2.1-service
#     → no hwcomposer module, hence HWC2OnFbAdapter (HwcLoader.h) → fb_post() of gralloc.classic
#     → copy into the q20fb buffer (red and blue swapped) → the kernel pushes it to the panel periodically
# ION, KGSL, MDP overlays, the sync framework, page flips and FBIO_WAITFORVSYNC are not used.

# --- gralloc / composer ------------------------------------------------------------------------
# No hwcomposer.* module is included. If there were one, the composer service would open it
# (hw_get_module also looks for the name ro.board.platform=msm8960; hwcomposer.msm8960 needs the MDP4 msm_fb).
PRODUCT_PACKAGES += \
    gralloc.classic \
    android.hardware.graphics.allocator@2.0-impl \
    android.hardware.graphics.allocator@2.0-service \
    android.hardware.graphics.composer@2.1-service \
    android.hardware.graphics.mapper@2.0-impl-2.1

# --- SwiftShader (GLES 1.1/2.0/3.0, external/swiftshader/src/OpenGL) ---------------------------
PRODUCT_PACKAGES += \
    libEGL_swiftshader \
    libGLESv1_CM_swiftshader \
    libGLESv2_swiftshader

# --- Properties ----------------------------------------------------------------------------------
# The graphics properties are in gfx-sw.prop (BoardConfig.mk adds it to TARGET_VENDOR_PROP → /vendor/build.prop).
# Why not PRODUCT_VENDOR_PROPERTIES: this tree is non-Treble and has no
# BOARD_PROPERTY_OVERRIDES_SPLIT_ENABLED, in which case PRODUCT_VENDOR_PROPERTIES goes to
# /system/build.prop (build/make/core/sysprop.mk).
# A system.img built with the Adreno fragment has Adreno values there (ro.hardware.egl=adreno and so
# on). init reads /vendor/build.prop after /system/build.prop and overrides equal keys
# (system/core/init/property_service.cpp), so the path can be chosen by changing the vendor image alone.

# --- The Adreno 225 path, shipped in the same vendor image ---------------------------------------
# Chosen at boot with androidboot.q20.gfx=sw|sw-ion|adreno (init.classic.rc, "Graphics path switch").
# The default sw is exactly the configuration above.
#   gralloc.q20ion : ION system heap + the buffer handle of the msm8960 display HAL + copy to q20fb
#                    (gralloc-ion/). Used only with ro.hardware.gralloc=q20ion
#   q20-gltest     : GL driver test tool (gltest/). /vendor/bin/q20-gltest
PRODUCT_PACKAGES += \
    gralloc.q20ion \
    q20-gltest

# Blobs (Adreno 225 user-space driver V@45.0; list and sha256 in graphics/proprietary-files-graphics.txt).
# install-device-tree.sh checks the sha256 and puts them in $(Q20_GFX_BLOBS); they are copied from
# there. When they are absent no rule is made.
#
# Q20_GPU_DRIVER_IN_IMAGE (fork). true (the default of the dev flavour): the files go into the vendor
# image, as above; such an image is for the builder's own phone, since the files' source states no
# licence that allows passing them on. false, the default of the standard flavour and fixed for it
# (flavours.json; true stops the build): the image carries none of them. It has a link per file into /mnt/vendor/q20-gpu instead (gpu-driver/Android.mk), and the
# installer fetches the files and puts them into the firmware area, from where
# "q20-boot.sh firmware-import" unpacks them at boot and checks each against
# /vendor/etc/q20-gpu-driver.txt. Without them androidboot.q20.gfx=adreno falls back to sw
# (init.classic.rc, "Graphics path switch"). An image without the files in the source tree gets the
# links too.
# Not included: libC2D2 and libc2d2_z180 (the z180 2D core is not in the kernel; there is no copybit either),
#               the microcode (a225_pm4.fw and a225_pfp.fw are built into the kernel; a225p5_pm4.fw see below).
# The location cannot change: the blobs open /vendor/lib/egl/eglsubAndroid.so,
# /vendor/lib/egl/libGLESv2_adreno.so and /vendor/lib/libsc-a2xx.so by absolute path.
Q20_GFX_BLOBS ?= vendor/blackberry/q20/proprietary
ifeq ($(BB2DROID_FLAVOUR),standard)
Q20_GPU_DRIVER_IN_IMAGE ?= false
else
Q20_GPU_DRIVER_IN_IMAGE ?= true
endif
PRODUCT_COPY_FILES += \
    device/blackberry/classic/gpu-driver/q20-gpu-driver.txt:$(TARGET_COPY_OUT_VENDOR)/etc/q20-gpu-driver.txt
ifeq ($(Q20_GPU_DRIVER_IN_IMAGE),true)
ifeq ($(BB2DROID_FLAVOUR),standard)
$(error Q20: the standard flavour carries no file of the Adreno driver (Q20_GPU_DRIVER_IN_IMAGE=true); the installer fetches them)
endif
ifneq ($(wildcard $(Q20_GFX_BLOBS)/vendor/lib/egl/libEGL_adreno.so),)
PRODUCT_COPY_FILES += \
    $(Q20_GFX_BLOBS)/vendor/lib/egl/libEGL_adreno.so:$(TARGET_COPY_OUT_VENDOR)/lib/egl/libEGL_adreno.so \
    $(Q20_GFX_BLOBS)/vendor/lib/egl/libGLESv2_adreno.so:$(TARGET_COPY_OUT_VENDOR)/lib/egl/libGLESv2_adreno.so \
    $(Q20_GFX_BLOBS)/vendor/lib/egl/libGLESv1_CM_adreno.so:$(TARGET_COPY_OUT_VENDOR)/lib/egl/libGLESv1_CM_adreno.so \
    $(Q20_GFX_BLOBS)/vendor/lib/egl/eglsubAndroid.so:$(TARGET_COPY_OUT_VENDOR)/lib/egl/eglsubAndroid.so \
    $(Q20_GFX_BLOBS)/vendor/lib/egl/libq3dtools_adreno.so:$(TARGET_COPY_OUT_VENDOR)/lib/egl/libq3dtools_adreno.so \
    $(Q20_GFX_BLOBS)/vendor/lib/egl/libGLESv2S3D_adreno.so:$(TARGET_COPY_OUT_VENDOR)/lib/egl/libGLESv2S3D_adreno.so \
    $(Q20_GFX_BLOBS)/vendor/lib/libgsl.so:$(TARGET_COPY_OUT_VENDOR)/lib/libgsl.so \
    $(Q20_GFX_BLOBS)/vendor/lib/libadreno_utils.so:$(TARGET_COPY_OUT_VENDOR)/lib/libadreno_utils.so \
    $(Q20_GFX_BLOBS)/vendor/lib/libsc-a2xx.so:$(TARGET_COPY_OUT_VENDOR)/lib/libsc-a2xx.so \
    $(Q20_GFX_BLOBS)/vendor/lib/libstlport.so:$(TARGET_COPY_OUT_VENDOR)/lib/libstlport.so
else
$(warning Q20: no Adreno blobs in $(Q20_GFX_BLOBS). The image gets links instead; androidboot.q20.gfx=adreno works only with the driver in the phone's firmware area)
endif
else ifneq ($(Q20_GPU_DRIVER_IN_IMAGE),false)
$(error Q20: Q20_GPU_DRIVER_IN_IMAGE is true or false, not $(Q20_GPU_DRIVER_IN_IMAGE))
endif

# GPU microcode. a225_pm4.fw and a225_pfp.fw, which the Classic's chip id (2.2.0.6) selects, are built into
# the kernel (kernel/msm8960/gpu-fw.sha256 in the repository). a225p5_pm4.fw, for a chip id of patch level 5,
# has no licence that allows passing it on and is in no image by default: an installed phone has its own BB10
# copy in the card's firmware area, which "q20-boot.sh firmware-import" checks and puts into
# /mnt/vendor/q20-firmware, where ueventd finds it (ueventd.classic.rc). Q20_FIRMWARE_IN_IMAGE=true (dev only;
# device.mk refuses it for the standard flavour) also puts the copy that comes with the driver files, checked
# by install-device-tree.sh against graphics/proprietary-files-graphics.txt, into /vendor/firmware, which
# ueventd searches first.
ifeq ($(Q20_FIRMWARE_IN_IMAGE),true)
ifneq ($(wildcard $(Q20_GFX_BLOBS)/etc/firmware/a225p5_pm4.fw),)
PRODUCT_COPY_FILES += \
    $(Q20_GFX_BLOBS)/etc/firmware/a225p5_pm4.fw:$(TARGET_COPY_OUT_VENDOR)/firmware/a225p5_pm4.fw
else
$(warning Q20: Q20_FIRMWARE_IN_IMAGE=true but no GPU microcode at $(Q20_GFX_BLOBS)/etc/firmware/a225p5_pm4.fw)
endif
endif
