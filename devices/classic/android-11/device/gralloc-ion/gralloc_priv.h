/*
 * Copyright (C) 2008 The Android Open Source Project
 * Copyright (c) 2011-2013, 2019 The Linux Foundation. All rights reserved.
 *
 * Licensed under the Apache License, Version 2.0 (the "License");
 * you may not use this file except in compliance with the License.
 * You may obtain a copy of the License at
 *
 *      http://www.apache.org/licenses/LICENSE-2.0
 *
 * Unless required by applicable law or agreed to in writing, software
 * distributed under the License is distributed on an "AS IS" BASIS,
 * WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
 * See the License for the specific language governing permissions and
 * limitations under the License.
 */

/*
 * BlackBerry Classic (Q20) — gralloc.q20ion.
 *
 * The buffer handle below has the layout of the msm8960 display HAL
 * (hardware/qcom-caf/msm8960/display/libgralloc/gralloc_priv.h at d585e60,
 * without QCOM_BSP_CAMERA_ABI_HACK). The Adreno 2xx user-space driver
 * (eglsubAndroid.so, V@45) reads these fields directly, so the order, the
 * count (2 fds, 12 ints) and the magic must not change.
 * Why this module exists: see the top of gralloc.cpp.
 */

#ifndef Q20_GRALLOC_ION_PRIV_H_
#define Q20_GRALLOC_ION_PRIV_H_

#include <errno.h>
#include <pthread.h>
#include <stdint.h>
#include <unistd.h>

#include <cutils/native_handle.h>
#include <hardware/gralloc.h>
#include <linux/fb.h>
#include <log/log.h>

/* Usage bit the qcom HAL defines (BoardConfigGraphics.mk passes it through the mapper). */
#define Q20_GRALLOC_USAGE_PRIVATE_UNCACHED 0x02000000
/*
 * Heap usage bits of the qcom HAL (GRALLOC_USAGE_PRIVATE_2 and _3, inside the mapper's VENDOR_MASK). The donor camera
 * HAL sets both, with GRALLOC_USAGE_HW_CAMERA_WRITE, on its preview buffers (usage 0xc0020000). For reference only:
 * gralloc.cpp picks the camera heap by GRALLOC_USAGE_HW_CAMERA_WRITE alone.
 */
#define Q20_GRALLOC_USAGE_PRIVATE_IOMMU_HEAP 0x40000000u
#define Q20_GRALLOC_USAGE_PRIVATE_MM_HEAP 0x80000000u

/* YUV formats of the qcom HAL that the camera uses (hardware/qcom-caf/msm8960/display/libgralloc/gralloc_priv.h). */
#define Q20_HAL_PIXEL_FORMAT_YCbCr_420_SP 0x109 /* NV12 */
#define Q20_HAL_PIXEL_FORMAT_NV21_ZSL 0x112

/* gralloc_module_t::perform() operations of the qcom HAL. */
enum {
    GRALLOC_MODULE_PERFORM_CREATE_HANDLE_FROM_BUFFER = 1,
    GRALLOC_MODULE_PERFORM_GET_STRIDE,
    GRALLOC_MODULE_PERFORM_GET_CUSTOM_STRIDE_AND_HEIGHT_FROM_HANDLE,
    GRALLOC_MODULE_PERFORM_GET_CUSTOM_STRIDE_FROM_HANDLE,
    GRALLOC_MODULE_PERFORM_GET_YUV_PLANE_INFO,
};

enum {
    BUFFER_TYPE_UI = 0,
    BUFFER_TYPE_VIDEO
};

struct private_handle_t;

struct private_module_t {
    gralloc_module_t base;

    /* q20fb, mapped by the composer service (framebuffer.cpp) */
    int fbFd;
    void* fbBase;
    size_t fbSize;
    pthread_mutex_t lock;
    struct fb_var_screeninfo info;
    struct fb_fix_screeninfo finfo;
    float xdpi;
    float ydpi;
    float fps;
};

#ifdef __cplusplus
struct private_handle_t : public native_handle {
#else
struct private_handle_t {
    native_handle_t nativeHandle;
#endif
    enum {
        PRIV_FLAGS_FRAMEBUFFER        = 0x00000001,
        PRIV_FLAGS_USES_PMEM          = 0x00000002,
        PRIV_FLAGS_USES_PMEM_ADSP     = 0x00000004,
        PRIV_FLAGS_USES_ION           = 0x00000008,
        PRIV_FLAGS_USES_ASHMEM        = 0x00000010,
        PRIV_FLAGS_NEEDS_FLUSH        = 0x00000020,
        PRIV_FLAGS_NON_CPU_WRITER     = 0x00000080,
        PRIV_FLAGS_NONCONTIGUOUS_MEM  = 0x00000100,
        PRIV_FLAGS_CACHED             = 0x00000200,
        PRIV_FLAGS_SECURE_BUFFER      = 0x00000400,
        PRIV_FLAGS_HW_COMPOSER        = 0x00080000,
        PRIV_FLAGS_HW_TEXTURE         = 0x00100000,
    };

    // file-descriptors
    int     fd;
    int     fd_metadata;          // fd for Meta Data
    // ints
    int     magic;
    int     flags;
    int     size;
    int     offset;
    int     bufferType;
    int     base;
    int     offset_metadata;
    // The gpu address mapped into the mmu.
    int     gpuaddr;
    int     format;
    int     width;                // aligned width (the stride in pixels)
    int     height;               // aligned height
    int     base_metadata;

#ifdef __cplusplus
    static const int sNumInts = 12;
    static const int sNumFds = 2;
    static const int sMagic = 'gmsm';

    private_handle_t(int fd, int size, int flags, int bufferType,
                     int format, int width, int height, int eFd = -1,
                     int eOffset = 0, int eBase = 0) :
        fd(fd), fd_metadata(eFd), magic(sMagic),
        flags(flags), size(size), offset(0), bufferType(bufferType),
        base(0), offset_metadata(eOffset), gpuaddr(0),
        format(format), width(width), height(height),
        base_metadata(eBase)
    {
        version = sizeof(native_handle);
        numInts = sNumInts;
        numFds = sNumFds;
    }
    ~private_handle_t() {
        magic = 0;
    }

    static int validate(const native_handle* h) {
        const private_handle_t* hnd = (const private_handle_t*)h;
        if (!h || h->version != sizeof(native_handle) ||
            h->numInts != sNumInts || h->numFds != sNumFds ||
            hnd->magic != sMagic) {
            ALOGE("invalid gralloc handle (at %p): ver %d ints %d fds %d magic 0x%x",
                  h, h ? h->version : -1, h ? h->numInts : -1, h ? h->numFds : -1,
                  h ? hnd->magic : 0);
            return -EINVAL;
        }
        return 0;
    }
#endif
};

#ifdef __cplusplus
static_assert(sizeof(private_handle_t) == sizeof(native_handle) + 14 * sizeof(int),
              "private_handle_t must match the msm8960 display HAL layout");
#endif

#endif /* Q20_GRALLOC_ION_PRIV_H_ */
