/*
 * Copyright (C) 2008 The Android Open Source Project
 * Copyright The bb2droid Authors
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
 * BlackBerry Classic (Q20) fork of hardware/libhardware/modules/gralloc
 * framebuffer.cpp (LineageOS 19.1), for the q20fb kernel driver
 * (board-q20-display.c, added by the patches in kernel/msm8960/patches).
 *
 * q20fb is one 720x720 32 bpp buffer with blue in byte 0 (B G R x). It has
 * no pan, no second page, no vsync and no fb_check_var; the kernel pushes the
 * buffer to the panel on a timer. So, unlike the stock module:
 *
 *  - There is no page flipping and FBIOPUT_VSCREENINFO is never issued.
 *  - The buffer is not cleared when it is mapped: whatever the kernel drew
 *    stays on the panel until the first frame is posted.
 *  - fb_post() always copies. SurfaceFlinger's client target is RGBA_8888
 *    (red in byte 0), so red and blue are exchanged while copying when the
 *    frame buffer says red.offset != 0.
 *  - The refresh rate reported to the composer (software vsync in
 *    HWC2OnFbAdapter) is a property, not something derived from pixclock.
 *
 * Properties (read once, when the composer service opens the device):
 *   debug.q20.fb.swap   -1 (default): exchange red and blue iff red.offset != 0
 *                        0: never, 1: always
 *   debug.q20.fb.fps    vsync rate handed to SurfaceFlinger, 10..60, default 30
 */

#include <errno.h>
#include <fcntl.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <sys/mman.h>
#include <unistd.h>

#include <cutils/properties.h>
#include <log/log.h>

#include <hardware/gralloc.h>
#include <hardware/hardware.h>

#include <linux/fb.h>

#include "gralloc_priv.h"
#include "gr.h"

/*****************************************************************************/

struct fb_context_t {
    framebuffer_device_t device;
    bool swapRedBlue;
    uint32_t posts;
};

/*****************************************************************************/

static int fb_setSwapInterval(struct framebuffer_device_t* dev, int interval)
{
    if (interval < dev->minSwapInterval || interval > dev->maxSwapInterval)
        return -EINVAL;
    return 0;
}

static int fb_post(struct framebuffer_device_t* dev, buffer_handle_t buffer)
{
    if (private_handle_t::validate(buffer) < 0)
        return -EINVAL;

    fb_context_t* ctx = reinterpret_cast<fb_context_t*>(dev);
    private_handle_t const* hnd = reinterpret_cast<private_handle_t const*>(buffer);
    private_module_t* m = reinterpret_cast<private_module_t*>(dev->common.module);

    const size_t width = m->info.xres;
    const size_t height = m->info.yres;
    const size_t rowBytes = width * 4;

    // gralloc_alloc(): stride = width rounded up to 2, 4 bytes a pixel.
    const size_t srcStride = ((width + 1) & ~size_t(1)) * 4;
    if (!hnd->base || size_t(hnd->size) < srcStride * height) {
        ALOGE("fb_post: buffer %p is not a mapped %zux%zu 32 bpp buffer (size %d)",
              buffer, width, height, hnd->size);
        return -EINVAL;
    }

    const uint8_t* src = reinterpret_cast<const uint8_t*>(uintptr_t(hnd->base));
    uint8_t* dst = reinterpret_cast<uint8_t*>(uintptr_t(m->framebuffer->base));
    const size_t dstStride = m->finfo.line_length;

    for (size_t y = 0; y < height; y++) {
        if (ctx->swapRedBlue) {
            const uint32_t* s = reinterpret_cast<const uint32_t*>(src);
            uint32_t* d = reinterpret_cast<uint32_t*>(dst);
            for (size_t x = 0; x < width; x++) {
                const uint32_t v = s[x];
                d[x] = (v & 0xff00ff00u) | ((v >> 16) & 0xffu) | ((v & 0xffu) << 16);
            }
        } else {
            memcpy(dst, src, rowBytes);
        }
        src += srcStride;
        dst += dstStride;
    }

    // The first frames are what a boot log is searched for.
    if (ctx->posts < 3 || ctx->posts == 100) {
        ALOGI("fb_post: frame %u copied to q20fb (%s)", ctx->posts + 1,
              ctx->swapRedBlue ? "red and blue exchanged" : "straight copy");
    }
    ctx->posts++;
    return 0;
}

/*****************************************************************************/

static int mapFrameBufferLocked(struct private_module_t* module)
{
    // already initialized...
    if (module->framebuffer) {
        return 0;
    }

    char const * const device_template[] = {
            "/dev/graphics/fb%u",
            "/dev/fb%u",
            0 };

    int fd = -1;
    int i = 0;
    char name[64];

    while ((fd == -1) && device_template[i]) {
        snprintf(name, 64, device_template[i], 0);
        fd = open(name, O_RDWR, 0);
        i++;
    }
    if (fd < 0) {
        ALOGE("cannot open /dev/graphics/fb0 (%s). Is q20_fb=takeover on the kernel command line?",
              strerror(errno));
        return -errno;
    }

    struct fb_fix_screeninfo finfo;
    if (ioctl(fd, FBIOGET_FSCREENINFO, &finfo) == -1) {
        int err = -errno;
        close(fd);
        return err;
    }

    struct fb_var_screeninfo info;
    if (ioctl(fd, FBIOGET_VSCREENINFO, &info) == -1) {
        int err = -errno;
        close(fd);
        return err;
    }

    if (info.bits_per_pixel != 32 || finfo.line_length < info.xres * 4 ||
        finfo.smem_len < finfo.line_length * info.yres) {
        ALOGE("unsupported frame buffer '%s': %ux%u, %u bpp, line %u, mem %u",
              finfo.id, info.xres, info.yres, info.bits_per_pixel,
              finfo.line_length, finfo.smem_len);
        close(fd);
        return -EINVAL;
    }

    int fps = property_get_int32("debug.q20.fb.fps", 30);
    if (fps < 10) fps = 10;
    if (fps > 60) fps = 60;

    if (int(info.width) <= 0 || int(info.height) <= 0) {
        // the driver doesn't return that information
        // default to 160 dpi
        info.width  = ((info.xres * 25.4f)/160.0f + 0.5f);
        info.height = ((info.yres * 25.4f)/160.0f + 0.5f);
    }

    float xdpi = (info.xres * 25.4f) / info.width;
    float ydpi = (info.yres * 25.4f) / info.height;

    ALOGI("using %s: id=%s %ux%u (virtual %ux%u) %u bpp line=%u r=%u:%u g=%u:%u b=%u:%u",
          name, finfo.id, info.xres, info.yres, info.xres_virtual, info.yres_virtual,
          info.bits_per_pixel, finfo.line_length,
          info.red.offset, info.red.length,
          info.green.offset, info.green.length,
          info.blue.offset, info.blue.length);
    ALOGI("%u x %u mm (%.1f x %.1f dpi), vsync %d Hz (debug.q20.fb.fps), no page flipping",
          info.width, info.height, xdpi, ydpi, fps);

    module->flags = 0;
    module->info = info;
    module->finfo = finfo;
    module->xdpi = xdpi;
    module->ydpi = ydpi;
    module->fps = fps;

    /*
     * map the framebuffer (one screen). Not cleared.
     */
    size_t fbSize = roundUpToPageSize(finfo.line_length * info.yres);
    void* vaddr = mmap(0, fbSize, PROT_READ|PROT_WRITE, MAP_SHARED, fd, 0);
    if (vaddr == MAP_FAILED) {
        int err = -errno;
        ALOGE("Error mapping the framebuffer (%s)", strerror(errno));
        close(fd);
        return err;
    }
    module->framebuffer = new private_handle_t(fd, fbSize, 0);
    module->numBuffers = 1;
    module->bufferMask = 0;
    module->framebuffer->base = uintptr_t(vaddr);
    return 0;
}

static int mapFrameBuffer(struct private_module_t* module)
{
    pthread_mutex_lock(&module->lock);
    int err = mapFrameBufferLocked(module);
    pthread_mutex_unlock(&module->lock);
    return err;
}

/*****************************************************************************/

static int fb_close(struct hw_device_t *dev)
{
    fb_context_t* ctx = (fb_context_t*)dev;
    if (ctx) {
        free(ctx);
    }
    return 0;
}

int fb_device_open(hw_module_t const* module, const char* name,
        hw_device_t** device)
{
    int status = -EINVAL;
    if (!strcmp(name, GRALLOC_HARDWARE_FB0)) {
        /* initialize our state here */
        fb_context_t *dev = (fb_context_t*)malloc(sizeof(*dev));
        memset(dev, 0, sizeof(*dev));

        /* initialize the procs */
        dev->device.common.tag = HARDWARE_DEVICE_TAG;
        dev->device.common.version = 0;
        dev->device.common.module = const_cast<hw_module_t*>(module);
        dev->device.common.close = fb_close;
        dev->device.setSwapInterval = fb_setSwapInterval;
        dev->device.post            = fb_post;
        dev->device.setUpdateRect = 0;

        private_module_t* m = (private_module_t*)module;
        status = mapFrameBuffer(m);
        if (status >= 0) {
            int swap = property_get_int32("debug.q20.fb.swap", -1);
            dev->swapRedBlue = swap < 0 ? (m->info.red.offset != 0) : (swap != 0);
            ALOGI("fb_post will %s (debug.q20.fb.swap=%d, red.offset=%u)",
                  dev->swapRedBlue ? "exchange red and blue" : "copy bytes as they are",
                  swap, m->info.red.offset);

            int stride = m->finfo.line_length / (m->info.bits_per_pixel >> 3);
            const_cast<uint32_t&>(dev->device.flags) = 0;
            const_cast<uint32_t&>(dev->device.width) = m->info.xres;
            const_cast<uint32_t&>(dev->device.height) = m->info.yres;
            const_cast<int&>(dev->device.stride) = stride;
            // What fb_post() accepts, not what the kernel buffer holds.
            const_cast<int&>(dev->device.format) = HAL_PIXEL_FORMAT_RGBA_8888;
            const_cast<float&>(dev->device.xdpi) = m->xdpi;
            const_cast<float&>(dev->device.ydpi) = m->ydpi;
            const_cast<float&>(dev->device.fps) = m->fps;
            const_cast<int&>(dev->device.minSwapInterval) = 1;
            const_cast<int&>(dev->device.maxSwapInterval) = 1;
            *device = &dev->device.common;
        } else {
            free(dev);
        }
    }
    return status;
}
