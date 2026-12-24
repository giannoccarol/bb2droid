/* SPDX-License-Identifier: Apache-2.0 */
/* Copyright The bb2droid Authors */
/* Logic-test shim (Linux, native in a container). Force-included before the tool source. Not used
 * for the device build.
 *
 * The three image files and the stage folder are ordinary files under /t/phone, or where -DEMMC_DIR and
 * -DSTAGE_DIR say (the installer's host tests, one build for each fake phone). A file is in
 * in-place mode unless a file of its name with ".moves" after it lies next to it. An open for
 * writing of anything but system.img, vendor.img, a new file in the stage folder or the log ends
 * the program, and so does a write past BB2DROID_FAKE_DIE_AFTER bytes (a battery that gives up). */
#define _GNU_SOURCE
#define _LARGEFILE64_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <stdarg.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <sys/stat.h>
#include <unistd.h>

#ifndef EMMC_DIR
#define EMMC_DIR "/t/phone/emmc"
#define STAGE_DIR "/t/phone/stage"
#endif

#define EOK 0
/* toolio.h's physical mapping helpers need these; emmc-update never maps anything */
#define NOFD (-1)
#define MAP_PHYS 0x40000000
#define PROT_NOCACHE 0x40000000
#define MS_CACHE_ONLY 0
#define DCMD_FSYS_EMODE_GET 0x103
#define QNX6FS_EMODE_INPLACE 0x00000002

static int shim_open(const char *path, int flags, ...)
{
    mode_t mode = 0;

    if (flags & O_CREAT) {
        va_list args;

        va_start(args, flags);
        mode = (mode_t)va_arg(args, int);
        va_end(args);
    }
    if (strncmp(path, "/dev/", 5) == 0)
        abort(); /* the tool opens no device */
    if (flags & (O_WRONLY | O_RDWR)) {
        int image = strcmp(path, EMMC_DIR "/system.img") == 0 || strcmp(path, EMMC_DIR "/vendor.img") == 0;
        int fresh = strncmp(path, STAGE_DIR "/", sizeof(STAGE_DIR)) == 0 && (flags & O_EXCL);

        if ((image && (flags & (O_CREAT | O_TRUNC))) || (!image && !fresh && !(flags & O_APPEND)))
            abort();
    }
    return open(path, flags, mode);
}

static ssize_t shim_pwrite64(int fd, const void *buf, size_t size, off64_t at)
{
    static unsigned long long written;
    const char *limit = getenv("BB2DROID_FAKE_DIE_AFTER");

    if (getenv("BB2DROID_FAKE_NOWRITE")) {
        errno = EIO;
        return -1;
    }
    if (limit && written + size > strtoull(limit, NULL, 0)) {
        /* half a run reaches the file, then nothing more */
        (void)!pwrite64(fd, buf, size / 2, at);
        _exit(99);
    }
    written += size;
    /* a short write now and then: the tool must go on from there */
    if (size > 4096 && (at / 512) % 3 == 1)
        size = 4096;
    return pwrite64(fd, buf, size, at);
}

static int shim_devctl(int fd, int dcmd, void *data, size_t n, int *info)
{
    char link[64], path[300];
    ssize_t got;

    (void)info;
    if (dcmd != DCMD_FSYS_EMODE_GET || n != sizeof(uint32_t))
        abort();
    snprintf(link, sizeof(link), "/proc/self/fd/%d", fd);
    got = readlink(link, path, sizeof(path) - 10);
    if (got <= 0)
        abort();
    strcpy(path + got, ".moves");
    *(uint32_t *)data = access(path, F_OK) == 0 ? 0 : QNX6FS_EMODE_INPLACE;
    return EOK;
}

static void *shim_mmap64(void *addr, size_t len, int prot, int flags, int fd, off64_t off)
{
    (void)addr, (void)len, (void)prot, (void)flags, (void)fd, (void)off;
    abort(); /* emmc-update maps no memory */
}

/* some C libraries have these names as macros */
#undef mmap64
#undef pwrite64
#define mmap64 shim_mmap64
#define open shim_open
#define pwrite64 shim_pwrite64
#define devctl shim_devctl
