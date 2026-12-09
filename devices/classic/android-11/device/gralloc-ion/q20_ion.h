/* SPDX-License-Identifier: GPL-2.0-only WITH Linux-syscall-note */
/*
 * Structure layouts, ioctl numbers and heap ids are those of
 * include/linux/ion.h and include/linux/msm_ion.h of the Linux 3.4 MSM kernel:
 *   Copyright (C) 2011 Google, Inc.
 *   Copyright (c) 2011-2012, The Linux Foundation. All rights reserved.
 *   Copyright (c) 2012-2013, The Linux Foundation. All rights reserved.
 */
/*
 * BlackBerry Classic (Q20) — the part of the 3.4 MSM ION user ABI that
 * gralloc.q20ion uses, written out here so that the module does not depend
 * on which kernel headers the build exports.
 *
 * Source: include/linux/ion.h and include/linux/msm_ion.h of the 3.4 tree the
 * Q20 kernel is built from (android_kernel_sony_msm8x60). 32-bit only: the
 * handle is a kernel pointer and size_t is 4 bytes.
 */

#ifndef Q20_ION_H_
#define Q20_ION_H_

#include <stddef.h>
#include <sys/ioctl.h>

#if !defined(__arm__) && !defined(__i386__)
#error "q20_ion.h describes the 32-bit ION ABI"
#endif

#define Q20_ION_DEVICE "/dev/ion"

/* enum msm_ion_heap_ids: what board-q20-gpu.c registers. */
#define Q20_ION_SYSTEM_HEAP_ID 30
#define Q20_ION_HEAP(bit) (1u << (bit))
/*
 * With board_q20_display.flip=<n> on the kernel command line: n carveout heaps of 4 MiB, one per
 * scan-out buffer of q20fb (physically contiguous; MDP reads them without a copy). The ids are
 * those of ION_SF_HEAP_ID, ION_CAMERA_HEAP_ID, ION_CP_WB_HEAP_ID and ION_CP_MM_HEAP_ID.
 * A kernel without them answers ENODEV to an allocation that names only these.
 */
#define Q20_ION_SCANOUT_HEAPS \
    (Q20_ION_HEAP(24) | Q20_ION_HEAP(20) | Q20_ION_HEAP(16) | Q20_ION_HEAP(8))
#define Q20_ION_SCANOUT_HEAP_BYTES (4u << 20)
/*
 * The camera's carve-out heap (kernel patch 0138, test kernels with q20_cam=stack): physically contiguous, 64 MiB,
 * registered under the id of ION_IOMMU_HEAP_ID because the donor camera stack (Q20_CAMERA_HAL=donor) asks for
 * 0x02000100 = heaps 25 | 8 in every allocation of its own, and the kernel's camera code maps buffers with
 * ion_phys(), which only carve-outs answer. A kernel without it answers ENODEV to an allocation that names only it.
 */
#define Q20_ION_CAMERA_HEAP_ID 25
/* ion.h: mappings of the buffer are cached; user space synchronises caches. */
#define Q20_ION_FLAG_CACHED 1u

struct q20_ion_allocation_data {
    size_t len;
    size_t align;
    unsigned int heap_mask;
    unsigned int flags;
    void* handle;
};

struct q20_ion_fd_data {
    void* handle;
    int fd;
};

struct q20_ion_handle_data {
    void* handle;
};

struct q20_ion_flush_data {
    void* handle;
    int fd;
    void* vaddr;
    unsigned int offset;
    unsigned int length;
};

#define Q20_ION_IOC_ALLOC   _IOWR('I', 0, struct q20_ion_allocation_data)
#define Q20_ION_IOC_FREE    _IOWR('I', 1, struct q20_ion_handle_data)
#define Q20_ION_IOC_MAP     _IOWR('I', 2, struct q20_ion_fd_data)
#define Q20_ION_IOC_IMPORT  _IOWR('I', 5, struct q20_ion_fd_data)

#define Q20_ION_IOC_CLEAN_CACHES      _IOWR('M', 0, struct q20_ion_flush_data)
#define Q20_ION_IOC_INV_CACHES        _IOWR('M', 1, struct q20_ion_flush_data)
#define Q20_ION_IOC_CLEAN_INV_CACHES  _IOWR('M', 2, struct q20_ion_flush_data)

#endif /* Q20_ION_H_ */
