// SPDX-License-Identifier: Apache-2.0
// Copyright The bb2droid Authors

/*
 * BlackBerry Classic (Q20): libshim_q20_graphicbuffer, for Q20_CAMERA_HAL=donor. /vendor/lib/libshim_q20_graphicbuffer.so
 *
 * libmmcamera_frameproc.so (Motorola, Android 5.1; dlopen()ed by mm-qcamera-daemon) creates android::GraphicBuffer
 * objects for its GPU tone mapping (AltmAdapter::setupFBO, AltmAdapter::init) and maps them. It imports two members
 * that Android 11's libui no longer has:
 *   GraphicBuffer(uint32_t w, uint32_t h, int format, uint32_t usage)  Android 11 adds a std::string requestor name
 *   status_t GraphicBuffer::lock(uint32_t usage, void** vaddr)          Android 11 adds two int32_t* outputs
 * Both are defined here on top of Android 11's members. BoardConfigDonor.mk loads this library through
 * TARGET_LD_SHIM_LIBS as an extra DT_NEEDED of /vendor/lib/libmmcamera_frameproc.so.
 *
 * The constructor builds the Android 11 object in the block the library allocated. The library allocates
 * 0x80 = 128 bytes for it, Android 11's GraphicBuffer is 152 bytes on 32-bit ARM, so fetch-donor.sh patches the two
 * allocation sizes of the library to 0x98 (file offsets 0x8a42 and 0x8e82) after checking its sha256. The
 * static_assert below fails the build if the size changes.
 *
 * Adapted from: the analysis of the donor files (symbols and allocation sizes); the GraphicBuffer shims of Sony
 * huashan lineage-18.1 (libshims/ui/GraphicBuffer.cpp) for the approach.
 */

#include <stdint.h>

#include <new>
#include <string>

#include <ui/GraphicBuffer.h>

static_assert(sizeof(android::GraphicBuffer) == 0x98,
              "libmmcamera_frameproc.so is patched to allocate 0x98 bytes per GraphicBuffer (fetch-donor.sh)");

// android::GraphicBuffer::GraphicBuffer(uint32_t, uint32_t, int, uint32_t), complete-object constructor. ARM EABI:
// "this" in r0, then the four arguments.
extern "C" __attribute__((visibility("default"))) void _ZN7android13GraphicBufferC1Ejjij(void* self, uint32_t width,
                                                                                         uint32_t height, int format,
                                                                                         uint32_t usage)
{
    new (self) android::GraphicBuffer(width, height, format, usage, std::string("libmmcamera_frameproc"));
}

// android::GraphicBuffer::lock(uint32_t, void**)
extern "C" __attribute__((visibility("default"))) android::status_t _ZN7android13GraphicBuffer4lockEjPPv(
        android::GraphicBuffer* self, uint32_t usage, void** vaddr)
{
    return self->lock(usage, vaddr, nullptr, nullptr);
}
