# SPDX-License-Identifier: Apache-2.0
# Copyright The bb2droid Authors
#
# Graphics board flags for the BlackBerry Classic. Included by the device tree's
# BoardConfig.mk:
#   -include $(DEVICE_PATH)/graphics/BoardConfigGraphics.mk
# (install-device-tree.sh copies this file to device/blackberry/classic/graphics/).
#
# The device tree must set TARGET_BOARD_PLATFORM := msm8960 and
# BOARD_USES_QCOM_HARDWARE := true. For msm8960, config/BoardConfigQcom.mk of vendor/lineage
# then does on its own:
#   TARGET_USES_QCOM_BSP_LEGACY := true, QCOM_HARDWARE_VARIANT := msm8960,
#   the hardware/qcom-caf/msm8960 namespace, gralloc usage bits (1<<10)|(1<<13)|(1<<21).
#
# These flags are read for every build, whichever renderer is chosen at boot
# (androidboot.q20.gfx=sw|sw-ion|adreno), so that the system image is the same in all cases.

# Display
TARGET_USES_ION := true
# Needed for copybit.msm8960 to exist (without it the msm7k copybit is selected and no
# module is built). Uses libC2D2 and libc2d2_z180.
TARGET_USES_C2D_COMPOSITION := true
USE_OPENGL_RENDERER := true
NUM_FRAMEBUFFER_SURFACE_BUFFERS := 3
# Deliberately not set: TARGET_DISPLAY_USE_RETIRE_FENCE (mdp_buf_sync of the Sony 3.4 kernel
# has no retire_fen_fd), TARGET_USES_HWC2, SF_START_GRAPHICS_ALLOCATOR_SERVICE.

# Lets Gralloc2 in libui pass the private gralloc usage bit GRALLOC_USAGE_PRIVATE_UNCACHED
# (0x02000000).
TARGET_ADDITIONAL_GRALLOC_10_USAGE_BITS := 0x02000000U

# Skips cleanupPostRender() in SurfaceFlinger's postComposition (GLES backend only). The
# code that reads this flag is in the LineageOS-UL fork of frameworks/native, not in
# official lineage-19.1. Turn it off when switching to the Skia backend.
TARGET_DISABLE_POSTRENDER_CLEANUP := true

# Non-Treble: the GPU driver links system libraries (libui, libhardware, libcutils)
# directly. BOARD_VNDK_VERSION is not set.
TARGET_VNDK_USE_CORE_VARIANT := true

# The driver's ELF files are installed with PRODUCT_COPY_FILES.
BUILD_BROKEN_ELF_PREBUILT_PRODUCT_COPY_FILES := true

# The renderer is chosen at boot, not at build time. The earlier build-time switch
# Q20_GFX=adreno selected a display path (msm8960 display HAL on the MDP4 framebuffer
# driver) that this port does not use; its makefile and VINTF fragment are gone.
ifeq ($(Q20_GFX),adreno)
$(error Q20_GFX=adreno is not supported. Build with the default (Q20_GFX=sw) and select the GPU at boot with androidboot.q20.gfx=adreno)
endif
