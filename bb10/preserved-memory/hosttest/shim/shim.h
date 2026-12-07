/* SPDX-License-Identifier: Apache-2.0 */
/* Copyright The bb2droid Authors */
/*
 * Logic-test shim (Linux, native in a container). Force-included before pmem-object.c; never used for
 * the device build.
 *
 * "Physical memory" is a sparse 4 GiB file. /dev/preservedmem is a model of the stock daemon
 * (devctl handler, allocate, find, text read, export of the old table at start). The model says
 * how the tool behaves if the daemon works as modelled; it proves nothing about the device.
 *
 *   BB2DROID_FAKEPHYS      backing file (default /tmp/fakephys)
 *   BB2DROID_FAKESTATE     the daemon's in-process state between tool runs (default /tmp/pmem.state)
 *   BB2DROID_FAKESHM       directory standing in for /dev/shmem (default /tmp/fakeshm)
 *   BB2DROID_FAKE_BOOT=1   before main: export the objects of the old table, then start a new boot
 *   BB2DROID_FAKE_STOCK=1  with BOOT: the five stock objects are reserved again, in the device's order
 *   BB2DROID_FAKE_BASE     region base the daemon reports (default 0xBF1F7000)
 *   BB2DROID_FAKE_BADREPLY the devctl reply names another region base
 *   BB2DROID_FAKE_NODEV, BB2DROID_FAKE_DEVCTLFAIL, BB2DROID_FAKE_MAPFAIL   failure injection
 */
#define _GNU_SOURCE
#define _LARGEFILE64_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <sys/stat.h>
#include <unistd.h>

#define NOFD (-1)
#define EOK 0
#define MAP_PHYS 0x40000000
#define PROT_NOCACHE 0x40000000
#define MS_CACHE_ONLY 0
#define _DCMD_MISC 5
#define __DIOTF(class, cmd, data) ((sizeof(data) << 16) + ((class) << 8) + (cmd) + 0xC0000000u)

#define FAKE_SIZE 0xE00000u
#define FAKE_TOC 0xC00u
#define FAKE_TOC_SPAN 0x1000u

struct fake_state {
    uint32_t first; /* the daemon's "no allocation yet in this boot" flag */
    uint32_t count; /* entries used */
    uint64_t next;  /* offset of the next object, relative to the end of the TOC page */
    uint64_t free;  /* bytes left */
};

struct fake_msg {
    char name[0x40];
    uint64_t paddr, size, region;
    char typed[0x40];
};

static int fake_dev_fd = -1, fake_dev_write;
static size_t fake_dev_pos;

static uint32_t fake_base(void)
{
    return getenv("BB2DROID_FAKE_BASE") ? (uint32_t)strtoul(getenv("BB2DROID_FAKE_BASE"), NULL, 16) : 0xBF1F7000u;
}

static int fake_phys(void)
{
    static int fd = -2;

    if (fd == -2) {
        const char *path = getenv("BB2DROID_FAKEPHYS") ? getenv("BB2DROID_FAKEPHYS") : "/tmp/fakephys";

        fd = open(path, O_RDWR | O_CREAT, 0600);
        if (fd < 0 || ftruncate64(fd, 0x100000000LL) != 0)
            abort();
    }
    return fd;
}

static const char *fake_state_path(void)
{
    return getenv("BB2DROID_FAKESTATE") ? getenv("BB2DROID_FAKESTATE") : "/tmp/pmem.state";
}

static void fake_state_load(struct fake_state *state)
{
    int fd = open(fake_state_path(), O_RDONLY);

    memset(state, 0, sizeof(*state));
    state->first = 1;
    if (fd >= 0) {
        if (read(fd, state, sizeof(*state)) != (ssize_t)sizeof(*state))
            abort();
        close(fd);
    }
}

static void fake_state_save(const struct fake_state *state)
{
    int fd = open(fake_state_path(), O_WRONLY | O_CREAT | O_TRUNC, 0600);

    if (fd < 0 || write(fd, state, sizeof(*state)) != (ssize_t)sizeof(*state))
        abort();
    close(fd);
}

static void fake_toc_read(uint8_t *toc)
{
    if (pread64(fake_phys(), toc, FAKE_TOC, fake_base()) != FAKE_TOC)
        abort();
}

static void fake_toc_write(const uint8_t *toc)
{
    if (pwrite64(fake_phys(), toc, FAKE_TOC, fake_base()) != FAKE_TOC)
        abort();
}

static uint32_t fake_sum(const uint8_t *entry)
{
    uint32_t sum = 0, i;

    for (i = 0; i < 0x58; i++)
        sum += entry[i];
    return sum;
}

static const char *fake_basename(const char *name)
{
    const char *slash = strrchr(name, '/');

    return slash ? slash + 1 : name;
}

/* Find: walk until the first entry without the magic. */
static int fake_find(const uint8_t *toc, const char *name, uint64_t *offset, uint64_t *size)
{
    uint32_t i;

    for (i = 0; i < 32; i++) {
        const uint8_t *entry = toc + i * 0x60;
        uint64_t magic, off, len;

        memcpy(&magic, entry, 8);
        memcpy(&off, entry + 8, 8);
        memcpy(&len, entry + 16, 8);
        if (magic != 0xBEEFBEEFull || off + len > FAKE_SIZE)
            return 0;
        if (strncmp(name, (const char *)entry + 0x18, 0x3f) == 0 && len != 0 &&
            FAKE_SIZE - FAKE_TOC_SPAN >= len && FAKE_SIZE - len >= off && off >= FAKE_TOC_SPAN) {
            *offset = off;
            *size = len;
            return 1;
        }
    }
    return 0;
}

/* Allocate. Returns the daemon's status: 0 or 12. */
static int fake_allocate(const char *raw_name, uint64_t size, uint64_t *paddr)
{
    static uint8_t toc[FAKE_TOC];
    struct fake_state state;
    const char *name = fake_basename(raw_name);
    uint64_t offset, have, magic = 0xBEEFBEEFull, rounded = (size + 0xfff) & ~0xfffull;
    uint8_t *entry;
    uint32_t sum;

    fake_state_load(&state);
    fake_toc_read(toc);
    if (state.first) {
        memset(toc, 0, FAKE_TOC);
        state.count = 0;
        state.next = 0;
        state.free = FAKE_SIZE - FAKE_TOC_SPAN;
        state.first = 0;
        fake_toc_write(toc);
        fake_state_save(&state);
    }
    if (fake_find(toc, name, &offset, &have)) {
        if (have < size)
            return 12;
        *paddr = fake_base() + offset;
        return 0;
    }
    if (state.free < size || state.count == 32)
        return 12;
    entry = toc + state.count * 0x60;
    offset = FAKE_TOC_SPAN + state.next;
    memcpy(entry, &magic, 8);
    memcpy(entry + 8, &offset, 8);
    memcpy(entry + 16, &size, 8);
    memcpy(entry + 0x18, name, strlen(name));
    sum = fake_sum(entry);
    memcpy(entry + 0x58, &sum, 4);
    state.count++;
    *paddr = (uint64_t)fake_base() + FAKE_TOC_SPAN + state.next;
    state.free -= rounded;
    state.next += rounded;
    fake_toc_write(toc);
    fake_state_save(&state);
    return 0;
}

/* Export at daemon start: every valid entry of the OLD table becomes a file. */
static void fake_export(void)
{
    static uint8_t toc[FAKE_TOC], block[0x10000];
    const char *dir = getenv("BB2DROID_FAKESHM") ? getenv("BB2DROID_FAKESHM") : "/tmp/fakeshm";
    uint32_t i;

    mkdir(dir, 0700);
    fake_toc_read(toc);
    for (i = 0; i < 32; i++) {
        const uint8_t *entry = toc + i * 0x60;
        uint64_t magic, off, len, done;
        uint32_t stored;
        char path[256];
        int fd;

        memcpy(&magic, entry, 8);
        memcpy(&off, entry + 8, 8);
        memcpy(&len, entry + 16, 8);
        memcpy(&stored, entry + 0x58, 4);
        if (magic != 0xBEEFBEEFull || stored != fake_sum(entry) || off + len > FAKE_SIZE)
            break;
        snprintf(path, sizeof(path), "%s/%s", dir, fake_basename((const char *)entry + 0x18));
        fd = open(path, O_WRONLY | O_CREAT | O_TRUNC, 0600);
        if (fd < 0)
            abort();
        for (done = 0; done < len;) {
            size_t part = len - done < sizeof(block) ? (size_t)(len - done) : sizeof(block);

            if (pread64(fake_phys(), block, part, (off64_t)fake_base() + (off64_t)off + (off64_t)done) !=
                    (ssize_t)part ||
                write(fd, block, part) != (ssize_t)part)
                abort();
            done += part;
        }
        close(fd);
        fprintf(stderr, "[shim boot: exported %s, %llu bytes]\n", path, (unsigned long long)len);
    }
}

__attribute__((constructor)) static void fake_boot(void)
{
    struct fake_state state;
    uint64_t paddr;

    if (!getenv("BB2DROID_FAKE_BOOT"))
        return;
    fake_export();
    memset(&state, 0, sizeof(state));
    state.first = 1;
    fake_state_save(&state);
    if (getenv("BB2DROID_FAKE_STOCK")) {
        /* Names and sizes of the objects stock BB10 reserves at boot, in the order it reserves them. */
        if (fake_allocate("slogger2_preserved", 9441280, &paddr) || fake_allocate("slogger", 2097152, &paddr) ||
            fake_allocate("CPU_DLL", 20, &paddr) || fake_allocate("sanity_reset", 256, &paddr) ||
            fake_allocate("core_dump", 2097152, &paddr))
            abort();
    }
    if (getenv("BB2DROID_FAKE_EXTRA")) /* an event-time stock object, e.g. proc_thread */
        if (fake_allocate(getenv("BB2DROID_FAKE_EXTRA"), 0x10000, &paddr))
            abort();
}

/* The text `cat /dev/preservedmem` shows. */
static size_t fake_text(char *text, size_t capacity)
{
    static uint8_t toc[FAKE_TOC];
    size_t used;
    uint32_t i;

    fake_toc_read(toc);
    used = (size_t)snprintf(text, capacity,
                            "Preserved memory physical address: 0x%08x, size: %u (0x%x) bytes, typed memory "
                            "name: \"%s\"\n",
                            fake_base(), FAKE_SIZE, FAKE_SIZE, "/preservedmem");
    for (i = 0; i < 32; i++) {
        const uint8_t *entry = toc + i * 0x60;
        uint64_t magic, off, len;

        memcpy(&magic, entry, 8);
        memcpy(&off, entry + 8, 8);
        memcpy(&len, entry + 16, 8);
        if (magic != 0xBEEFBEEFull)
            break;
        used += (size_t)snprintf(text + used, capacity - used,
                                 "%u. name: \"%s\", physical address: 0x%08x, size: %u bytes\n", i + 1,
                                 (const char *)entry + 0x18, (uint32_t)(fake_base() + off), (uint32_t)len);
    }
    return used;
}

static int shim_devctl(int fd, int dcmd, void *data, size_t size, int *info)
{
    static uint8_t toc[FAKE_TOC];
    struct fake_msg *msg = data;
    uint64_t offset, have;

    if (fd != fake_dev_fd)
        return EBADF;
    if (getenv("BB2DROID_FAKE_DEVCTLFAIL") || !fake_dev_write)
        return EPERM; /* the descriptor must be open for writing */
    if (((unsigned)dcmd != 0xC0980501u && (unsigned)dcmd != 0xC0980502u) || size != 0x98)
        return EINVAL;
    fprintf(stderr, "[shim devctl 0x%08x name=%s size=0x%llx]\n", (unsigned)dcmd, msg->name,
            (unsigned long long)msg->size);
    msg->name[0x3f] = 0;
    msg->paddr = 0;
    msg->region = fake_base() + (getenv("BB2DROID_FAKE_BADREPLY") ? 0x1000u : 0u);
    strcpy(msg->typed, "/preservedmem");
    if ((unsigned)dcmd == 0xC0980501u) {
        *info = fake_allocate(msg->name, msg->size, &msg->paddr);
        return 0;
    }
    msg->size = 0;
    fake_toc_read(toc);
    if (fake_find(toc, fake_basename(msg->name), &offset, &have)) {
        msg->paddr = fake_base() + offset;
        msg->size = have;
        *info = 0;
    } else {
        *info = 12;
    }
    return 0;
}

static int shim_open(const char *path, int flags, ...)
{
    char mapped[256];

    if (strcmp(path, "/dev/preservedmem") == 0) {
        if (getenv("BB2DROID_FAKE_NODEV")) {
            errno = ENOENT;
            return -1;
        }
        fake_dev_fd = open("/dev/null", O_RDONLY);
        fake_dev_write = (flags & O_ACCMODE) != O_RDONLY;
        fake_dev_pos = 0;
        return fake_dev_fd;
    }
    if (strncmp(path, "/dev/shmem/", 11) == 0) {
        snprintf(mapped, sizeof(mapped), "%s/%s", getenv("BB2DROID_FAKESHM") ? getenv("BB2DROID_FAKESHM") : "/tmp/fakeshm",
                 path + 11);
        return open(mapped, flags, 0644);
    }
    return open(path, flags, 0644);
}

static ssize_t shim_read(int fd, void *buffer, size_t size)
{
    static char text[8192];
    size_t total;

    if (fd != fake_dev_fd)
        return read(fd, buffer, size);
    total = fake_text(text, sizeof(text));
    if (fake_dev_pos >= total)
        return 0;
    if (size > total - fake_dev_pos)
        size = total - fake_dev_pos;
    if (size > 100)
        size = 100; /* short reads on purpose */
    memcpy(buffer, text + fake_dev_pos, size);
    fake_dev_pos += size;
    return (ssize_t)size;
}

static int shim_close(int fd)
{
    if (fd == fake_dev_fd)
        fake_dev_fd = -1;
    return close(fd);
}

static void *shim_mmap64(void *addr, size_t len, int prot, int flags, int fd, off64_t off)
{
    (void)addr;
    if (!(flags & MAP_PHYS) || fd != NOFD)
        abort();
    fprintf(stderr, "[shim mmap64 %s%s pa=0x%llx len=0x%zx]\n", prot & PROT_WRITE ? "RW" : "RO",
            prot & PROT_NOCACHE ? " NOCACHE" : "", (unsigned long long)off, len);
    if (getenv("BB2DROID_FAKE_MAPFAIL")) {
        errno = EPERM;
        return MAP_FAILED;
    }
    return mmap64(NULL, len, prot & ~PROT_NOCACHE, MAP_SHARED, fake_phys(), off);
}

static int shim_msync(void *addr, size_t len, int flags)
{
    (void)flags;
    return msync(addr, len, MS_SYNC);
}

#define mmap64 shim_mmap64
#define msync shim_msync
#define devctl shim_devctl
#define open shim_open
#define read shim_read
#define close shim_close
