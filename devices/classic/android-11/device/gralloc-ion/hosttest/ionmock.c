// SPDX-License-Identifier: Apache-2.0
// Copyright The bb2droid Authors
/*
 * ION backend mock for the host test of gralloc.q20ion, wired in with
 * -Wl,--wrap=open -Wl,--wrap=ioctl at link time (no runtime preload needed):
 *
 *   open("/dev/ion")  -> a memfd; the fd identifies "the ion device".
 *   ION_IOC_ALLOC     -> a fresh memfd of d->len bytes, handle registered in a
 *                        table (ALLOC answers len/align/heap/flags and returns
 *                        the handle; any len works, so the camera heap and the
 *                        scan-out heap allocations succeed as well, which keeps
 *                        the fallback paths of gralloc_alloc() deterministic).
 *   ION_IOC_MAP/IMPORT-> dup() of that buffer's fd.
 *   ION_IOC_FREE      -> close + unregister.
 *   msm_ion cache ops -> no-op.
 *
 * Every mmap() of a handed-out fd is a real mapping of real (zero-filled) pages,
 * so memset()s and the plane reads of gralloc_lock_ycbcr() behave as on device.
 *
 */
#define _GNU_SOURCE
#include "../q20_ion.h"
#include <errno.h>
#include <fcntl.h>
#include <stdarg.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <sys/mman.h>
#include <unistd.h>

#define IONM_MAX 1024
struct ionm_ent {
    void* key;
    int fd;
    size_t len;
};
static struct ionm_ent g_ents[IONM_MAX];
static int g_ionfd = -1;

int __real_open(const char* path, int flags, ...);
int __real_ioctl(int fd, unsigned long request, ...);
void* __real_mmap(void* addr, size_t length, int prot, int flags, int fd, off_t offset);

void* __wrap_mmap(void* addr, size_t len, int prot, int flags, int fd, off_t off)
{
    /* private_handle_t::base is an int (32-bit buffers), so on this 64-bit host
     * every buffer mapping must live in the low 4 GiB. File-backed mappings of
     * ionmock buffers are the ones that matter; pick a rising hint below 4 GiB
     * and let the kernel lay them out (anonymous mmaps pass through). */
    if (!(flags & MAP_ANONYMOUS)) {
        static uintptr_t next = 0x10000000;
        uintptr_t hint = (next + 0xfff) & ~(uintptr_t)0xfff;
        next = hint + len;
        return __real_mmap((void*)hint, len, prot, flags, fd, off);
    }
    return __real_mmap(addr, len, prot, flags, fd, off);
}

int __wrap_open(const char* path, int flags, ...)
{
    if (path && strcmp(path, Q20_ION_DEVICE) == 0) {
        g_ionfd = memfd_create("ionmock-device", MFD_CLOEXEC);
        fprintf(stderr, "[ionmock] open(%s) -> fd %d\n", Q20_ION_DEVICE, g_ionfd);
        return g_ionfd;
    }
    va_list ap;
    va_start(ap, flags);
    int mode = va_arg(ap, int);
    va_end(ap);
    if (flags & O_CREAT)
        return __real_open(path, flags, mode);
    return __real_open(path, flags);
}

static struct ionm_ent* ionm_by_key(void* key)
{
    for (int i = 0; i < IONM_MAX; i++)
        if (g_ents[i].key == key)
            return &g_ents[i];
    return NULL;
}

/* Register an entry; returns its key, or 0 when full. */
static void* ionm_add_fd(int fd, size_t len)
{
    for (int i = 0; i < IONM_MAX; i++) {
        if (g_ents[i].key == NULL) {
            g_ents[i].key = (void*)(uintptr_t)(i + 1);
            g_ents[i].fd = fd;
            g_ents[i].len = len;
            return g_ents[i].key;
        }
    }
    return NULL;
}

static int ionm_register(size_t len)
{
    int fd = memfd_create("ionmock-buf", MFD_CLOEXEC);
    if (fd < 0)
        return -1;
    if (ftruncate(fd, (off_t)len) < 0) {
        close(fd);
        return -1;
    }
    void* key = ionm_add_fd(fd, len);
    if (!key) {
        close(fd);
        errno = ENOMEM;
        return -1;
    }
    return (int)(uintptr_t)key;
}

int __wrap_ioctl(int fd, unsigned long request, ...)
{
    if (fd != g_ionfd || g_ionfd < 0) {
        va_list ap;
        va_start(ap, request);
        int arg = va_arg(ap, int);
        va_end(ap);
        return __real_ioctl(fd, request, arg);
    }
    va_list ap;
    va_start(ap, request);
    void* argp = va_arg(ap, void*);
    va_end(ap);

    switch (request) {
    case Q20_ION_IOC_ALLOC: {
        struct q20_ion_allocation_data* d = (struct q20_ion_allocation_data*)argp;
        int r = ionm_register(d->len);
        if (r < 0)
            return -1;
        d->handle = (void*)(uintptr_t)r;
        return 0;
    }
    case Q20_ION_IOC_MAP: {
        struct q20_ion_fd_data* d = (struct q20_ion_fd_data*)argp;
        struct ionm_ent* e = ionm_by_key(d->handle);
        if (!e) {
            errno = EINVAL;
            return -1;
        }
        d->fd = dup(e->fd);
        return d->fd < 0 ? -1 : 0;
    }
    case Q20_ION_IOC_IMPORT: {
        /* kernel semantics: the caller sets d->fd, the kernel returns d->handle. */
        struct q20_ion_fd_data* d = (struct q20_ion_fd_data*)argp;
        void* key = ionm_add_fd(d->fd, 0);
        if (!key) {
            errno = EBADF;
            return -1;
        }
        d->handle = key;
        return 0;
    }
    case Q20_ION_IOC_FREE: {
        struct q20_ion_handle_data* d = (struct q20_ion_handle_data*)argp;
        struct ionm_ent* e = ionm_by_key(d->handle);
        if (e) {
            /* close only the allocation-backed fds; imported fds belong to the
             * caller (it closes hnd->fd itself). */
            if (e->len > 0)
                close(e->fd);
            e->key = NULL;
            e->fd = -1;
            e->len = 0;
        }
        return 0;
    }
    default:
        /* msm_ion cache ops (CLEAN/INV/CLEAN_INV) and anything else gralloc
         * may send: the memfd pages are coherent on host, answer success. */
        return 0;
    }
}