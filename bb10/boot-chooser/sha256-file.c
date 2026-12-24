/* SPDX-License-Identifier: Apache-2.0 */
/* Copyright The bb2droid Authors */
/*
 * sha256-file - SHA-256 of a file, for the boot chooser. BB10 (QNX) has cksum (CRC32) but no sha256sum, so the root add-on
 * checks its tools, the boot bundle and the card markers with this.
 *
 *   sha256-file FILE            SHA256FILE sha256=<64 hex> size=<bytes>        (exit 0)
 *   sha256-file -               the same for standard input
 *   sha256-file -n N FILE       only the first N bytes (1..1048576), e.g. a nonce: sha256-file -n 32 /dev/urandom
 *   sha256-file -m OFF LEN FILE LEN MiB starting OFF MiB into the file (LEN 1..1048576, OFF 0..16777215). The installer
 *                               reads back ranges of the microSD card with it: one seek, then a sequential read. The
 *                               units are MiB because the phone's shell computes with 32-bit numbers.
 *   sha256-file -z FILE         no hash, only the size:  SHA256FILE size=<bytes> mib=<bytes / 1048576>   (one seek to
 *                               the end; used for the size of the card)
 *   on error:              SHA256FILE error <what> errno=<n>              (exit 1; usage errors exit 2)
 *
 * Reads only. Uses open/read/lseek/fstat/write/close from libc (no other library, no privileged instruction).
 * The same source builds on the host for the host test (hosttest/sum-test.sh compares it with shasum -a 256).
 * SHA-256 per FIPS 180-4.
 */
#define _FILE_OFFSET_BITS 64 /* the card is larger than 2 GiB; must come before the first header */
#include <errno.h>
#include <fcntl.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>

#include "../common/sha256.h"

static int usage(void)
{
    static const char msg[] = "usage: sha256-file [-n BYTES | -m OFFSET_MIB LENGTH_MIB] FILE|-   or   sha256-file -z FILE\n";
    (void)!write(2, msg, sizeof msg - 1);
    return 2;
}

/* A decimal number in lo..hi, nothing else in the string. Returns 0 when it is not. */
static int number(const char *text, unsigned long lo, unsigned long hi, unsigned long *out)
{
    char *end = NULL;
    errno = 0;
    *out = strtoul(text, &end, 10);
    return errno == 0 && end != text && *end == '\0' && text[0] >= '0' && text[0] <= '9' && *out >= lo && *out <= hi;
}

static int fail(const char *what)
{
    char line[80];
    int n = snprintf(line, sizeof line, "SHA256FILE error %s errno=%d\n", what, errno);
    (void)!write(1, line, (size_t)n);
    return 1;
}

int main(int argc, char **argv)
{
    static uint8_t buf[65536];
    unsigned long long limit = 0;   /* 0 = whole file */
    unsigned long long total = 0;
    unsigned long first_mib = 0, count = 0;
    int ranged = 0, size_only = 0;
    const char *path;
    sha256_t s;
    uint8_t d[32];
    char line[160];
    int fd, i, n, argi = 1;

    if (argc == 4 && strcmp(argv[1], "-n") == 0) {
        if (!number(argv[2], 1, 1048576, &count))
            return usage();
        limit = count;
        argi = 3;
    } else if (argc == 5 && strcmp(argv[1], "-m") == 0) {
        if (!number(argv[2], 0, 16777215, &first_mib) || !number(argv[3], 1, 1048576, &count))
            return usage();
        limit = (unsigned long long)count << 20;
        ranged = 1;
        argi = 4;
    } else if (argc == 3 && strcmp(argv[1], "-z") == 0) {
        size_only = 1;
        argi = 2;
    } else if (argc != 2) {
        return usage();
    }
    path = argv[argi];
    if (strcmp(path, "-") == 0) {
        if (ranged || size_only)
            return usage();
        fd = 0;
    } else {
        fd = open(path, O_RDONLY);
        if (fd < 0)
            return fail("open");
    }
    if (size_only) {
        off_t end = lseek(fd, 0, SEEK_END);
        if (end <= 0) {
            /* a device that does not answer the seek may still state its size */
            struct stat st;
            if (fstat(fd, &st) != 0)
                return fail("size");
            end = st.st_size;
        }
        close(fd);
        n = snprintf(line, sizeof line, "SHA256FILE size=%llu mib=%llu\n", (unsigned long long)end,
                     (unsigned long long)end >> 20);
        return write(1, line, (size_t)n) == n ? 0 : 1;
    }
    if (ranged && lseek(fd, (off_t)first_mib << 20, SEEK_SET) != (off_t)first_mib << 20)
        return fail("seek");
    sha256_init(&s);
    for (;;) {
        size_t want = sizeof buf;
        ssize_t got;
        if (limit != 0) {
            if (total >= limit)
                break;
            if (want > limit - total)
                want = (size_t)(limit - total);
        }
        got = read(fd, buf, want);
        if (got < 0) {
            if (errno == EINTR)
                continue;
            return fail("read");
        }
        if (got == 0)
            break;
        sha256_update(&s, buf, (size_t)got);
        total += (unsigned long long)got;
    }
    if (fd != 0)
        close(fd);
    if (limit != 0 && total != limit) {
        n = snprintf(line, sizeof line, "SHA256FILE error short-read size=%llu\n", total);
        (void)!write(1, line, (size_t)n);
        return 1;
    }
    sha256_final(&s, d);
    n = snprintf(line, sizeof line, "SHA256FILE sha256=");
    for (i = 0; i < 32; i++)
        n += snprintf(line + n, sizeof line - (size_t)n, "%02x", d[i]);
    n += snprintf(line + n, sizeof line - (size_t)n, " size=%llu\n", total);
    if (write(1, line, (size_t)n) != n)
        return 1;
    return 0;
}
