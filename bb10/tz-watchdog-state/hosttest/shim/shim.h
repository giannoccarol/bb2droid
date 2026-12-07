/* SPDX-License-Identifier: Apache-2.0 */
/* Copyright The bb2droid Authors */

/*
 * Logic-test shim (Linux, native in a container). Force-included before tzwdt-state.c; never used for
 * the BB10 build.
 *
 * A fake root ($BB2DROID_FAKEROOT, made by mkfake.py from the real stock binaries) stands in for /proc:
 *   proc/<pid>/as          text manifest of the address space: "<vaddr hex> <size hex> <flags hex> <file|->"
 *   proc/<pid>/debug.txt   "<load base hex> <path>"             (DCMD_PROC_MAPDEBUG_BASE)
 *   proc/<pid>/timers.txt  "<id> <period ns> <left ns> <clockid> <code>" per line (DCMD_PROC_TIMERS)
 *   proc/boot/<binary>     the executables
 * read()/lseek() on an "as" descriptor go to the segment files, so another process can change
 * the fake memory while the tool watches. The wire structures are declared here a second time,
 * from the QNX headers, independently of the tool's own declarations.
 *
 *   BB2DROID_FAKE_SEEK32FAIL=1   lseek() with a 32-bit off_t fails at addresses >= 0x80000000
 *                           (lseek64 keeps working): the case bide's own code would skip
 *   BB2DROID_FAKE_PAGEDATAFAIL=1 DCMD_PROC_PAGEDATA returns EPERM
 */
#define _GNU_SOURCE
#define _LARGEFILE64_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>

#define OUT_PREFIX "/tmp/bb2droid/"

struct shim_mapinfo { /* procfs_mapinfo, sys/procfs.h */
    uint64_t vaddr, size;
    uint32_t flags, dev;
    uint64_t offset, ino, paddr;
};
struct shim_timer { /* debug_timer_t, sys/debug.h; struct _timer_info, sys/platform.h */
    int32_t id;
    uint32_t spare;
    uint64_t itime_nsec, itime_interval, otime_nsec, otime_interval;
    uint32_t flags;
    int32_t tid, notify, clockid;
    uint32_t overruns;
    int32_t ev_notify, ev_coid, ev_value;
    int16_t ev_code, ev_priority;
    uint32_t pad;
};

struct shim_seg {
    uint64_t vaddr, size;
    uint32_t flags;
    char file[64];
};
struct shim_as {
    int fd, nseg;
    uint64_t pos;
    char dir[400];
    struct shim_seg seg[64];
};
static struct shim_as shim_table[16];

static const char *shim_path(const char *path)
{
    static char text[4][512];
    static int turn;
    const char *root = getenv("BB2DROID_FAKEROOT") ? getenv("BB2DROID_FAKEROOT") : "/tmp/fakeroot";

    turn = (turn + 1) & 3;
    snprintf(text[turn], sizeof text[turn], "%s%s", root, path);
    return text[turn];
}

static struct shim_as *shim_find(int fd)
{
    unsigned i;

    for (i = 0; i < sizeof shim_table / sizeof shim_table[0]; i++)
        if (shim_table[i].fd == fd + 1)
            return &shim_table[i];
    return NULL;
}

static void shim_note(int fd, const char *path)
{
    size_t length = strlen(path);
    struct shim_as *as = shim_find(-1); /* a free slot has fd field 0 */
    char line[256];
    FILE *file;

    if (length < 3 || strcmp(path + length - 3, "/as") != 0)
        return;
    if (!as)
        abort();
    memset(as, 0, sizeof *as);
    as->fd = fd + 1;
    snprintf(as->dir, sizeof as->dir, "%.*s", (int)(strlen(shim_path(path)) - 3), shim_path(path));
    file = fopen(shim_path(path), "r");
    if (!file)
        abort();
    while (fgets(line, sizeof line, file) && as->nseg < 64) {
        struct shim_seg *seg = &as->seg[as->nseg];
        unsigned long long vaddr, size;
        unsigned flags;

        if (sscanf(line, "%llx %llx %x %63s", &vaddr, &size, &flags, seg->file) == 4) {
            seg->vaddr = vaddr, seg->size = size, seg->flags = flags;
            as->nseg++;
        }
    }
    fclose(file);
}

static off_t shim_lseek32(int fd, off_t offset, int whence)
{
    struct shim_as *as = shim_find(fd);

    if (!as)
        return lseek(fd, offset, whence);
    if (getenv("BB2DROID_FAKE_SEEK32FAIL") && (uint64_t)offset >= 0x80000000ull) {
        errno = EINVAL;
        return (off_t)-1;
    }
    as->pos = (uint64_t)offset;
    return offset;
}

static off64_t shim_lseek64(int fd, off64_t offset, int whence)
{
    struct shim_as *as = shim_find(fd);

    if (!as)
        return lseek64(fd, offset, whence);
    as->pos = (uint64_t)offset;
    return offset;
}

static ssize_t shim_read(int fd, void *data, size_t bytes)
{
    struct shim_as *as = shim_find(fd);
    int i;

    if (!as)
        return read(fd, data, bytes);
    for (i = 0; i < as->nseg; i++) {
        const struct shim_seg *seg = &as->seg[i];
        char path[512];
        ssize_t n;
        int file;

        if (as->pos < seg->vaddr || as->pos >= seg->vaddr + seg->size)
            continue;
        if (bytes > seg->vaddr + seg->size - as->pos)
            bytes = (size_t)(seg->vaddr + seg->size - as->pos);
        memset(data, 0, bytes);
        if (strcmp(seg->file, "-") != 0) {
            snprintf(path, sizeof path, "%s/%s", as->dir, seg->file);
            file = open(path, O_RDONLY);
            if (file < 0)
                abort();
            n = pread(file, data, bytes, (off_t)(as->pos - seg->vaddr));
            close(file);
            if (n < 0)
                abort();
        }
        as->pos += bytes;
        return (ssize_t)bytes;
    }
    return 0; /* nothing mapped: procfs reads return no data */
}

static int shim_close(int fd)
{
    struct shim_as *as = shim_find(fd);

    if (as)
        as->fd = 0;
    return close(fd);
}

static int devctl(int fd, int cmd, void *data, size_t bytes, int *info)
{
    struct shim_as *as = shim_find(fd);
    char path[512], line[1100];
    FILE *file;
    int count = 0;

    if (!as)
        return ENOTTY;
    if ((uint32_t)cmd == 0x40100803u) { /* DCMD_PROC_MAPDEBUG_BASE */
        unsigned long long base;
        char name[1024];

        snprintf(path, sizeof path, "%s/debug.txt", as->dir);
        file = fopen(path, "r");
        if (!file)
            return ESRCH;
        if (!fgets(line, sizeof line, file) || sscanf(line, "%llx %1023s", &base, name) != 2) {
            fclose(file);
            return EINVAL;
        }
        fclose(file);
        if (bytes < 8 + strlen(name) + 1)
            return EMSGSIZE;
        memcpy(data, &(uint64_t){base}, 8);
        strcpy((char *)data + 8, name);
        return 0;
    }
    if ((uint32_t)cmd == 0x40300814u) { /* DCMD_PROC_PAGEDATA */
        struct shim_mapinfo *map = data;
        int room = (int)(bytes / sizeof *map), i;

        if (getenv("BB2DROID_FAKE_PAGEDATAFAIL"))
            return EPERM;
        for (i = 0; i < as->nseg && i < room; i++) {
            memset(&map[i], 0, sizeof map[i]);
            map[i].vaddr = as->seg[i].vaddr, map[i].size = as->seg[i].size, map[i].flags = as->seg[i].flags;
        }
        if (info)
            *info = as->nseg;
        return 0;
    }
    if ((uint32_t)cmd == 0x40500817u) { /* DCMD_PROC_TIMERS */
        struct shim_timer *timer = data;
        int room = (int)(bytes / sizeof *timer);
        struct timespec now;

        clock_gettime(CLOCK_MONOTONIC, &now);
        snprintf(path, sizeof path, "%s/timers.txt", as->dir);
        file = fopen(path, "r");
        while (file && fgets(line, sizeof line, file)) {
            long long id, period, left, clockid, code;

            if (sscanf(line, "%lld %lld %lld %lld %lld", &id, &period, &left, &clockid, &code) != 5)
                continue;
            if (count < room) {
                memset(&timer[count], 0, sizeof timer[count]);
                timer[count].id = (int32_t)id;
                timer[count].itime_interval = timer[count].otime_interval = (uint64_t)period;
                timer[count].otime_nsec = (uint64_t)left;
                timer[count].itime_nsec = (uint64_t)now.tv_sec * 1000000000ull + (uint64_t)now.tv_nsec + (uint64_t)left;
                timer[count].flags = 1, timer[count].tid = 1, timer[count].notify = 4;
                timer[count].clockid = (int32_t)clockid;
                timer[count].ev_notify = 4, timer[count].ev_code = (int16_t)code, timer[count].ev_priority = -1;
            }
            count++;
        }
        if (file)
            fclose(file);
        if (info)
            *info = count;
        return 0;
    }
    return ENOSYS; /* the tool must not send anything else */
}

#define HOSTPATH(path) shim_path(path)
#define HOST_NOTE_FD(fd, path) shim_note(fd, path)
#define lseek shim_lseek32
#define lseek64 shim_lseek64
#define read shim_read
#define close shim_close
