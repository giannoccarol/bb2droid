/* SPDX-License-Identifier: Apache-2.0 */
/* Copyright The bb2droid Authors */
/* Logic-test shim (Linux, native in a container). Force-included before the tool source. Not used
 * for the device build. "Physical memory" is a sparse 4 GiB file; MAP_PHYS mappings map that file. */
#define _GNU_SOURCE
#define _LARGEFILE64_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <sys/uio.h>
#include <unistd.h>

#define NOFD (-1)
#define MAP_PHYS 0x40000000
#define PROT_NOCACHE 0x40000000
#define MS_CACHE_ONLY 0
#define _DCMD_MISC 5
#define __DIOTF(class, cmd, data) ((sizeof(data) << 16) + ((class) << 8) + (cmd) + 0xC0000000u)
#define SHIM_ALLOC_PA 0x90000000u

static uintptr_t shim_alloc_va;
static size_t shim_alloc_len;

static int shim_fd(void)
{
    static int fd = -2;

    if (fd == -2) {
        const char *path = getenv("BB2DROID_FAKEPHYS") ? getenv("BB2DROID_FAKEPHYS") : "/dev/shm/fakephys";

        fd = open(path, O_RDWR | O_CREAT, 0600);
        if (fd < 0 || ftruncate64(fd, getenv("BB2DROID_FAKE_SHORT") ? 0x88000000LL : 0x100000000LL) != 0)
            abort();
    }
    return fd;
}

static void *shim_mmap64(void *addr, size_t len, int prot, int flags, int fd, off64_t off)
{
    int linux_prot = prot & ~PROT_NOCACHE;

    (void)addr;
    if (!(flags & MAP_PHYS) || fd != NOFD)
        abort();
    fprintf(stderr, "[shim mmap64 %s%s%s pa=0x%llx len=0x%zx]\n", flags & MAP_ANON ? "ANON " : "",
            prot & PROT_WRITE ? "RW" : "RO", prot & PROT_NOCACHE ? " NOCACHE" : "",
            (unsigned long long)off, len);
    if (getenv("BB2DROID_FAKE_MAPFAIL")) {
        errno = EPERM;
        return MAP_FAILED;
    }
    if (flags & MAP_ANON) {
        void *va;

        if (off != 0 || !(prot & PROT_WRITE))
            abort();
        if (getenv("BB2DROID_FAKE_NOPRIVATE") && (flags & MAP_PRIVATE)) {
            errno = EINVAL;
            return MAP_FAILED;
        }
        va = mmap64(NULL, len, linux_prot, MAP_SHARED, shim_fd(), SHIM_ALLOC_PA);
        shim_alloc_va = (uintptr_t)va;
        shim_alloc_len = len;
        return va;
    }
    return mmap64(NULL, len, linux_prot, MAP_SHARED, shim_fd(), off);
}

static int shim_mem_offset64(const void *addr, int fd, size_t len, off64_t *off, size_t *contig)
{
    uintptr_t at = (uintptr_t)addr;

    (void)fd;
    (void)len;
    if (at < shim_alloc_va || at >= shim_alloc_va + shim_alloc_len) {
        errno = EINVAL;
        return -1;
    }
    *off = SHIM_ALLOC_PA + (at - shim_alloc_va);
    *contig = shim_alloc_va + shim_alloc_len - at;
    if (getenv("BB2DROID_FAKE_DISCONTIG") && at - shim_alloc_va >= 0x3000)
        *off += 0x1000;
    return 0;
}

static int shim_msync(void *addr, size_t len, int flags)
{
    (void)flags;
    return msync(addr, len, MS_SYNC);
}

static int shim_devctlv(int fd, int dcmd, int sparts, int rparts, const struct iovec *sv,
                        const struct iovec *rv, int *info)
{
    uint16_t address;

    (void)fd;
    if ((unsigned)dcmd != 0xC0040564u || sparts != 1 || rparts != 2 || sv[0].iov_len != 8 ||
        rv[0].iov_len != 0 || rv[1].iov_len != 1)
        abort();
    if (getenv("BB2DROID_FAKE_DEVCTLFAIL"))
        return EPERM;
    memcpy(&address, (const char *)sv[0].iov_base + 4, 2);
    *(uint8_t *)rv[1].iov_base = address == 0x2B1 ? 0xC6 : address == 0xE8 ? 0x0A : (uint8_t)address;
    *info = 0;
    return 0;
}

static int shim_open(const char *path, int flags, ...)
{
    return open(strcmp(path, "/dev/pmic") == 0 ? "/dev/null" : path, flags, 0644);
}

#define mmap64 shim_mmap64
#define mem_offset64 shim_mem_offset64
#define msync shim_msync
#define devctlv shim_devctlv
#define open shim_open
