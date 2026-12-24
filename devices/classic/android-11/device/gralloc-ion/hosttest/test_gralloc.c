// SPDX-License-Identifier: Apache-2.0
// Copyright The bb2droid Authors
/*
 * Host regression test of the real gralloc.q20ion decision logic: this
 * translation unit includes the module source itself, so every static helper
 * (gralloc_alloc, gralloc_lock_ycbcr, q20_size, ...) is reachable directly.
 * The ION backend is the --wrap mock in ionmock.c; properties come from the
 * environment via stubs.c.
 *
 * What is pinned down here is the behaviour that broke video decoding on the
 * device (the black screen):
 *   - on the non-hal3 image (what this platform runs, ro.hardware.camera=q20),
 *     a YCbCr_420_888 request carrying a CPU usage becomes a YV12 buffer;
 *   - so does one that SurfaceFlinger will show (HW_COMPOSER, which it adds to
 *     every layer: a video in a SurfaceView);
 *   - the render, framebuffer and encoder uses of a YUV buffer stay refused;
 *   - gralloc_lock_ycbcr serves the CPU YV12 layout on the non-hal3 image and
 *     reports flex planes that match q20_yuv.h;
 *   - hal3 and camera paths keep their own formats.
 *
 * Run by run.sh. Exit status is the failure count.
 *
 */
#include "../gralloc.cpp"

#include <stdio.h>

static int g_failed;
static int g_ran;

/* fb_device_open lives in framebuffer.cpp; the decisions under test never take
 * the GRALLOC_HARDWARE_FB0 branch (the stub shares this C++ TU so the symbol
 * carries the mangled name gralloc.cpp looks up). */
int fb_device_open(const hw_module_t* module, const char* name, hw_device_t** device)
{
    (void)module;
    (void)name;
    (void)device;
    return -EINVAL;
}

#define CHECK(cond, ...)                                                      \
    do {                                                                      \
        g_ran++;                                                              \
        if (!(cond)) {                                                        \
            fprintf(stderr, "FAIL line %d: ", __LINE__);                      \
            fprintf(stderr, __VA_ARGS__);                                     \
            fputc('\n', stderr);                                              \
            g_failed++;                                                       \
        }                                                                     \
    } while (0)

/* Property environment + once-cache reset, to switch between image variants. */
static void set_camera_prop(const char* v)
{
    setenv("BB2_PROP_ro.hardware.camera", v, 1);
    sHal3 = false;
    sHal3Once = PTHREAD_ONCE_INIT; /* load_hal3() again on the next call */
}

static int alloc_case(int w, int h, int format, int usage, buffer_handle_t* out,
                      int* outStride)
{
    buffer_handle_t hnd = NULL;
    int stride = 0;
    int err = gralloc_alloc(NULL, w, h, format, usage, &hnd, &stride);
    if (err == 0) {
        if (out)
            *out = hnd;
        if (outStride)
            *outStride = stride;
        CHECK(private_handle_t::validate(hnd) == 0, "handle from alloc must validate");
    } else {
        if (out)
            *out = NULL;
        if (outStride)
            *outStride = 0;
    }
    return err;
}

#define GRALLOC_USAGE_CPU_YUV (GRALLOC_USAGE_SW_READ_RARELY | GRALLOC_USAGE_HW_TEXTURE)

int main(void)
{
    buffer_handle_t h = NULL;
    int stride = 0;
    struct android_ycbcr ycbcr;

    /* The image this platform ships: camera = q20, so q20_hal3() is false. */
    set_camera_prop("q20");
    CHECK(q20_hal3() == false, "camera=q20 must not be hal3");
    unsetenv("BB2_PROP_ro.boot.q20.gfx");

    /* 1. The decode path: YCbCr_420_888 + CPU read + HW texture (what the
     *    Codec2 graphic path asks for) must yield a YV12 buffer of the full
     *    video size - this is the black-screen fix. */
    CHECK(alloc_case(640, 480, HAL_PIXEL_FORMAT_YCbCr_420_888, GRALLOC_USAGE_CPU_YUV, &h,
                     &stride) == 0,
          "0x23 + CPU usage must allocate");
    CHECK(h && ((private_handle_t*)h)->format == HAL_PIXEL_FORMAT_YV12,
          "0x23 + CPU usage must become YV12, got 0x%x",
          h ? ((private_handle_t*)h)->format : -1);
    CHECK(stride == 640, "YV12 stride of 640 must be 640, got %d", stride);
    gralloc_free(NULL, h);
    h = NULL;

    /* 2. Other CPU-read flavours reach the same path. */
    CHECK(alloc_case(1280, 720, HAL_PIXEL_FORMAT_YCbCr_420_888,
                     GRALLOC_USAGE_SW_READ_RARELY | GRALLOC_USAGE_HW_TEXTURE, &h,
                     &stride) == 0,
          "SW_READ_RARELY variant must allocate");
    CHECK(h && ((private_handle_t*)h)->format == HAL_PIXEL_FORMAT_YV12,
          "SW_READ_RARELY variant must be YV12, got 0x%x",
          h ? ((private_handle_t*)h)->format : -1);
    CHECK(stride == 1280, "stride of 1280 must be 1280, got %d", stride);
    gralloc_free(NULL, h);
    h = NULL;

    /* 3. HW_TEXTURE alone is a served CPU use (the decoders carry it). */
    CHECK(alloc_case(640, 480, HAL_PIXEL_FORMAT_YCbCr_420_888, GRALLOC_USAGE_HW_TEXTURE,
                     &h, &stride) == 0,
          "HW_TEXTURE alone must allocate");
    CHECK(h && ((private_handle_t*)h)->format == HAL_PIXEL_FORMAT_YV12,
          "HW_TEXTURE alone must become YV12");
    gralloc_free(NULL, h);
    h = NULL;

    /* 4. The refused matrix: the Adreno 225 cannot import these, so every
     *    refused use still fails ("format not supported by gralloc.q20ion"). */
    CHECK(alloc_case(640, 480, HAL_PIXEL_FORMAT_YCbCr_420_888, GRALLOC_USAGE_HW_RENDER,
                     NULL, NULL) == -EINVAL, "GPU render use must stay refused");
    CHECK(alloc_case(640, 480, HAL_PIXEL_FORMAT_YCbCr_420_888, GRALLOC_USAGE_HW_COMPOSER,
                     NULL, NULL) == -EINVAL, "composer use without a CPU or texture use must stay refused");
    CHECK(alloc_case(640, 480, HAL_PIXEL_FORMAT_YCbCr_420_888,
                     GRALLOC_USAGE_SW_WRITE_OFTEN | GRALLOC_USAGE_HW_TEXTURE | GRALLOC_USAGE_HW_COMPOSER,
                     &h, &stride) == 0, "a decoder's buffer on a SurfaceView must allocate");
    CHECK(h && ((private_handle_t*)h)->format == HAL_PIXEL_FORMAT_YV12, "and must be YV12");
    gralloc_free(NULL, h);
    h = NULL;
    /* What the software decoders of Android 11 ask for by themselves (C2SoftAvcDec), and lock. */
    CHECK(alloc_case(854, 480, HAL_PIXEL_FORMAT_YV12,
                     GRALLOC_USAGE_SW_WRITE_OFTEN | GRALLOC_USAGE_HW_TEXTURE | GRALLOC_USAGE_HW_COMPOSER,
                     &h, &stride) == 0, "YV12 must allocate");
    CHECK(gralloc_lock_ycbcr(NULL, h, GRALLOC_USAGE_SW_WRITE_OFTEN, 0, 0, 854, 480, &ycbcr) == 0,
          "lock_ycbcr must serve it");
    CHECK(ycbcr.ystride == 864 && ycbcr.cstride == 432, "strides 864 and 432, got %zu and %zu",
          ycbcr.ystride, ycbcr.cstride);
    {
        const private_handle_t* ph = (const private_handle_t*)h;
        const uint8_t* end = (const uint8_t*)(uintptr_t)ph->base + ph->size;
        CHECK((const uint8_t*)ycbcr.cb + 432 * 240 <= end, "the last plane ends inside the buffer");
    }
    gralloc_free(NULL, h);
    h = NULL;
    CHECK(alloc_case(640, 480, HAL_PIXEL_FORMAT_YCbCr_420_888,
                     GRALLOC_USAGE_HW_VIDEO_ENCODER, NULL, NULL) == -EINVAL,
          "encoder use must stay refused");
    CHECK(alloc_case(640, 480, HAL_PIXEL_FORMAT_YCbCr_420_888, GRALLOC_USAGE_HW_TEXTURE,
                     NULL, NULL) == 0, "HW_TEXTURE must not be refused");
    CHECK(alloc_case(640, 480, HAL_PIXEL_FORMAT_YCbCr_420_888,
                     GRALLOC_USAGE_HW_RENDER | GRALLOC_USAGE_SW_READ_RARELY, NULL,
                     NULL) == -EINVAL, "refused wins over CPU use");
    CHECK(alloc_case(720, 1280, HAL_PIXEL_FORMAT_YCbCr_420_888,
                     GRALLOC_USAGE_HW_VIDEO_ENCODER | GRALLOC_USAGE_HW_TEXTURE, NULL,
                     NULL) == -EINVAL, "encoder use with texture must stay refused");

    /* 5. lock_ycbcr on the produced YV12 buffer: flex planes of q20_yuv.h,
     *    chroma step 1 (planar), data passthrough through the mapping. */
    CHECK(alloc_case(640, 480, HAL_PIXEL_FORMAT_YCbCr_420_888, GRALLOC_USAGE_CPU_YUV, &h,
                     &stride) == 0, "alloc for lock test");
    CHECK(h != NULL, "lock test buffer");
    memset((void*)(uintptr_t)((private_handle_t*)h)->base, 0,
           ((private_handle_t*)h)->size);
    {
        uint8_t* p = (uint8_t*)(uintptr_t)((private_handle_t*)h)->base;
        p[100] = 0x5a;                    /* inside the Y plane */
        p[640 * 480] = 0x5b;              /* first byte of V (YV12) */
        p[640 * 480 + 320 * 240] = 0x5c;  /* first byte of U */
    }
    CHECK(gralloc_lock_ycbcr(NULL, h, GRALLOC_USAGE_SW_READ_RARELY, 0, 0, 640, 480,
                             &ycbcr) == 0,
          "lock_ycbcr must serve the non-hal3 YV12 buffer");
    {
        const private_handle_t* ph = (const private_handle_t*)h;
        uint8_t* base = (uint8_t*)(uintptr_t)ph->base;
        CHECK(ycbcr.y == base, "Y plane starts at the buffer base, got %p want %p",
              ycbcr.y, base);
        CHECK(ycbcr.ystride == 640, "ystride 640, got %zu", ycbcr.ystride);
        CHECK(ycbcr.cb == base + 640 * 480 + 320 * 240, "cb is after V (YV12)");
        CHECK(ycbcr.cr == base + 640 * 480, "cr is the V plane (YV12)");
        CHECK(ycbcr.chroma_step == 1, "chroma_step must be 1 (planar), got %zu",
              ycbcr.chroma_step);
        CHECK(((uint8_t*)ycbcr.y)[100] == 0x5a, "byte 100 of the image reads back");
        CHECK(((uint8_t*)ycbcr.cr)[0] == 0x5b, "V byte reads back through planes.cr");
        CHECK(((uint8_t*)ycbcr.cb)[0] == 0x5c, "U byte reads back through planes.cb");
    }
    gralloc_free(NULL, h);
    h = NULL;

    /* 6. A bad request is still refused before any allocation. */
    CHECK(alloc_case(0, 480, HAL_PIXEL_FORMAT_YCbCr_420_888, GRALLOC_USAGE_CPU_YUV, NULL,
                     NULL) == -EINVAL, "zero width must be refused");
    CHECK(alloc_case(-1, 480, HAL_PIXEL_FORMAT_YCbCr_420_888, GRALLOC_USAGE_CPU_YUV, NULL,
                     NULL) == -EINVAL, "negative width must be refused");

    /* 7. IMPLEMENTATION_DEFINED on the non-hal3 image is RGBA_8888 (UI path). */
    CHECK(alloc_case(720, 720, HAL_PIXEL_FORMAT_IMPLEMENTATION_DEFINED, 0, &h, &stride) ==
              0,
          "IMPLEMENTATION_DEFINED must allocate");
    CHECK(h && ((private_handle_t*)h)->format == HAL_PIXEL_FORMAT_RGBA_8888,
          "IMPLEMENTATION_DEFINED must be RGBA_8888 on non-hal3, got 0x%x",
          h ? ((private_handle_t*)h)->format : -1);
    gralloc_free(NULL, h);
    h = NULL;

    /* 8. Camera paths keep their formats on the non-hal3 image. */
    CHECK(alloc_case(640, 480, HAL_PIXEL_FORMAT_YCbCr_420_888,
                     GRALLOC_USAGE_HW_CAMERA_WRITE | 0, &h, &stride) == 0,
          "camera write must allocate");
    CHECK(h && ((private_handle_t*)h)->format == HAL_PIXEL_FORMAT_YCrCb_420_SP,
          "camera write keeps NV21 (YCrCb_420_SP), got 0x%x",
          h ? ((private_handle_t*)h)->format : -1);
    gralloc_free(NULL, h);
    h = NULL;

    CHECK(alloc_case(640, 480, HAL_PIXEL_FORMAT_YCbCr_420_888, GRALLOC_USAGE_HW_CAMERA_ZSL,
                     &h, &stride) == 0, "camera ZSL must allocate");
    CHECK(h && ((private_handle_t*)h)->format == Q20_HAL_PIXEL_FORMAT_NV21_ZSL,
          "camera ZSL keeps its format, got 0x%x",
          h ? ((private_handle_t*)h)->format : -1);
    gralloc_free(NULL, h);
    h = NULL;

    /* 9. registerBuffer + lock round trip after a binder-style reset. */
    CHECK(alloc_case(320, 240, HAL_PIXEL_FORMAT_YCbCr_420_888, GRALLOC_USAGE_CPU_YUV, &h,
                     &stride) == 0, "alloc for register test");
    CHECK(h != NULL, "register test buffer");
    ((private_handle_t*)h)->base = 0;
    {
        int err = gralloc_register_buffer(NULL, h);
        void* vaddr = NULL;
        CHECK(err == 0, "registerBuffer must succeed, got %d", err);
        CHECK(gralloc_lock(NULL, h, GRALLOC_USAGE_SW_READ_RARELY, 0, 0, 320, 240,
                           &vaddr) == 0,
              "lock after register must succeed");
        CHECK(vaddr != NULL, "lock must hand out the mapping");
    }
    gralloc_unregister_buffer(NULL, h);
    gralloc_free(NULL, h);
    h = NULL;

    /* 10. The hal3 image (camera HAL3 from upstream): IMPLEMENTATION_DEFINED is
     *     RGBA_8888 for every buffer and the YUV formats are upstream's. */
    set_camera_prop("q20v4l2");
    CHECK(q20_hal3() == true, "camera=q20v4l2 must be hal3");
    CHECK(alloc_case(720, 720, HAL_PIXEL_FORMAT_IMPLEMENTATION_DEFINED, 0, &h, &stride) ==
              0,
          "hal3 IMPLEMENTATION_DEFINED must allocate");
    CHECK(h && ((private_handle_t*)h)->format == HAL_PIXEL_FORMAT_RGBA_8888,
          "hal3 IMPLEMENTATION_DEFINED must be RGBA_8888");
    gralloc_free(NULL, h);
    h = NULL;

    /* On hal3 the rules for the camera's buffers are upstream's: for the CPU only, in their own format. */
    CHECK(alloc_case(640, 480, HAL_PIXEL_FORMAT_YCbCr_420_888,
                     GRALLOC_USAGE_HW_CAMERA_WRITE | GRALLOC_USAGE_HW_TEXTURE, NULL,
                     NULL) == -EINVAL, "hal3 refuses a texture use of a camera buffer");
    CHECK(alloc_case(640, 480, HAL_PIXEL_FORMAT_YCrCb_420_SP,
                     GRALLOC_USAGE_HW_CAMERA_WRITE | GRALLOC_USAGE_HW_COMPOSER, NULL,
                     NULL) == -EINVAL, "hal3 refuses a composer use of a camera buffer");
    CHECK(alloc_case(640, 480, HAL_PIXEL_FORMAT_YCbCr_420_888,
                     GRALLOC_USAGE_SW_READ_RARELY | GRALLOC_USAGE_HW_RENDER, NULL,
                     NULL) == -EINVAL, "hal3 refuses a render use");
    CHECK(alloc_case(640, 480, HAL_PIXEL_FORMAT_YCbCr_420_888,
                     GRALLOC_USAGE_HW_CAMERA_WRITE | GRALLOC_USAGE_SW_READ_OFTEN, &h, &stride) == 0,
          "hal3 camera output for the CPU must allocate");
    CHECK(h && ((private_handle_t*)h)->format == HAL_PIXEL_FORMAT_YCbCr_420_888 && stride == 640,
          "hal3 camera output keeps the upstream YUV format, got 0x%x",
          h ? ((private_handle_t*)h)->format : -1);
    gralloc_free(NULL, h);
    h = NULL;
    /* The software video decoders get the same buffers as in the other images, or every video is black. */
    CHECK(alloc_case(854, 480, HAL_PIXEL_FORMAT_YV12,
                     GRALLOC_USAGE_SW_WRITE_OFTEN | GRALLOC_USAGE_HW_TEXTURE | GRALLOC_USAGE_HW_COMPOSER,
                     &h, &stride) == 0, "hal3: a decoder's YV12 must allocate");
    CHECK(h && ((private_handle_t*)h)->format == HAL_PIXEL_FORMAT_YV12 && stride == 864,
          "hal3: a decoder's YV12 keeps format and stride, got stride %d", stride);
    CHECK(gralloc_lock_ycbcr(NULL, h, GRALLOC_USAGE_SW_WRITE_OFTEN, 0, 0, 854, 480, &ycbcr) == 0 &&
          ycbcr.ystride == 864 && ycbcr.cstride == 432 && ycbcr.chroma_step == 1,
          "hal3: lock_ycbcr must serve a decoder's YV12");
    gralloc_free(NULL, h);
    h = NULL;
    CHECK(alloc_case(640, 480, HAL_PIXEL_FORMAT_YCbCr_420_888, GRALLOC_USAGE_CPU_YUV, &h,
                     &stride) == 0, "hal3: a decoder's 0x23 must allocate");
    CHECK(h && ((private_handle_t*)h)->format == HAL_PIXEL_FORMAT_YV12,
          "hal3: a decoder's 0x23 becomes YV12, got 0x%x", h ? ((private_handle_t*)h)->format : -1);
    gralloc_free(NULL, h);
    h = NULL;
    CHECK(alloc_case(640, 480, HAL_PIXEL_FORMAT_YCbCr_420_888,
                     GRALLOC_USAGE_HW_VIDEO_ENCODER | GRALLOC_USAGE_HW_TEXTURE, NULL,
                     NULL) == -EINVAL, "hal3: encoder use with texture must stay refused");
    CHECK(alloc_case(640, 480, HAL_PIXEL_FORMAT_YCbCr_420_888, GRALLOC_USAGE_SW_READ_RARELY, &h,
                     &stride) == 0,
          "hal3 CPU YUV must allocate");
    CHECK(h && ((private_handle_t*)h)->format == HAL_PIXEL_FORMAT_YCbCr_420_888,
          "hal3 keeps the upstream YUV format, got 0x%x",
          h ? ((private_handle_t*)h)->format : -1);
    gralloc_free(NULL, h);
    h = NULL;

    set_camera_prop("q20");

    printf("%s gralloc_logic pass=%d fail=%d\n", g_failed ? "FAIL" : "ok  ",
           g_ran - g_failed, g_failed);
    return g_failed;
}