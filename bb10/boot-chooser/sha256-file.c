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

typedef struct {
    uint32_t h[8];
    uint64_t len;
    uint8_t buf[64];
    size_t n;
} sha256_t;

static const uint32_t K[64] = {
    0x428a2f98, 0x71374491, 0xb5c0fbcf, 0xe9b5dba5, 0x3956c25b, 0x59f111f1, 0x923f82a4, 0xab1c5ed5,
    0xd807aa98, 0x12835b01, 0x243185be, 0x550c7dc3, 0x72be5d74, 0x80deb1fe, 0x9bdc06a7, 0xc19bf174,
    0xe49b69c1, 0xefbe4786, 0x0fc19dc6, 0x240ca1cc, 0x2de92c6f, 0x4a7484aa, 0x5cb0a9dc, 0x76f988da,
    0x983e5152, 0xa831c66d, 0xb00327c8, 0xbf597fc7, 0xc6e00bf3, 0xd5a79147, 0x06ca6351, 0x14292967,
    0x27b70a85, 0x2e1b2138, 0x4d2c6dfc, 0x53380d13, 0x650a7354, 0x766a0abb, 0x81c2c92e, 0x92722c85,
    0xa2bfe8a1, 0xa81a664b, 0xc24b8b70, 0xc76c51a3, 0xd192e819, 0xd6990624, 0xf40e3585, 0x106aa070,
    0x19a4c116, 0x1e376c08, 0x2748774c, 0x34b0bcb5, 0x391c0cb3, 0x4ed8aa4a, 0x5b9cca4f, 0x682e6ff3,
    0x748f82ee, 0x78a5636f, 0x84c87814, 0x8cc70208, 0x90befffa, 0xa4506ceb, 0xbef9a3f7, 0xc67178f2,
};

#define ROR(x, n) (((x) >> (n)) | ((x) << (32 - (n))))

static void sha256_block(sha256_t *s, const uint8_t *p)
{
    uint32_t w[64], a, b, c, d, e, f, g, h, t1, t2;
    int i;

    for (i = 0; i < 16; i++)
        w[i] = (uint32_t)p[4 * i] << 24 | (uint32_t)p[4 * i + 1] << 16 | (uint32_t)p[4 * i + 2] << 8 | p[4 * i + 3];
    for (i = 16; i < 64; i++) {
        uint32_t s0 = ROR(w[i - 15], 7) ^ ROR(w[i - 15], 18) ^ (w[i - 15] >> 3);
        uint32_t s1 = ROR(w[i - 2], 17) ^ ROR(w[i - 2], 19) ^ (w[i - 2] >> 10);
        w[i] = w[i - 16] + s0 + w[i - 7] + s1;
    }
    a = s->h[0]; b = s->h[1]; c = s->h[2]; d = s->h[3];
    e = s->h[4]; f = s->h[5]; g = s->h[6]; h = s->h[7];
    for (i = 0; i < 64; i++) {
        t1 = h + (ROR(e, 6) ^ ROR(e, 11) ^ ROR(e, 25)) + ((e & f) ^ (~e & g)) + K[i] + w[i];
        t2 = (ROR(a, 2) ^ ROR(a, 13) ^ ROR(a, 22)) + ((a & b) ^ (a & c) ^ (b & c));
        h = g; g = f; f = e; e = d + t1;
        d = c; c = b; b = a; a = t1 + t2;
    }
    s->h[0] += a; s->h[1] += b; s->h[2] += c; s->h[3] += d;
    s->h[4] += e; s->h[5] += f; s->h[6] += g; s->h[7] += h;
}

static void sha256_init(sha256_t *s)
{
    static const uint32_t iv[8] = {
        0x6a09e667, 0xbb67ae85, 0x3c6ef372, 0xa54ff53a, 0x510e527f, 0x9b05688c, 0x1f83d9ab, 0x5be0cd19,
    };
    memcpy(s->h, iv, sizeof iv);
    s->len = 0;
    s->n = 0;
}

static void sha256_update(sha256_t *s, const uint8_t *p, size_t len)
{
    s->len += len;
    while (len > 0) {
        size_t take = 64 - s->n;
        if (take > len)
            take = len;
        memcpy(s->buf + s->n, p, take);
        s->n += take;
        p += take;
        len -= take;
        if (s->n == 64) {
            sha256_block(s, s->buf);
            s->n = 0;
        }
    }
}

static void sha256_final(sha256_t *s, uint8_t out[32])
{
    uint64_t bits = s->len * 8;
    uint8_t pad = 0x80;
    uint8_t zero = 0;
    uint8_t lenbe[8];
    int i;

    sha256_update(s, &pad, 1);
    while (s->n != 56)
        sha256_update(s, &zero, 1);
    for (i = 0; i < 8; i++)
        lenbe[i] = (uint8_t)(bits >> (56 - 8 * i));
    sha256_update(s, lenbe, 8);
    for (i = 0; i < 8; i++) {
        out[4 * i] = (uint8_t)(s->h[i] >> 24);
        out[4 * i + 1] = (uint8_t)(s->h[i] >> 16);
        out[4 * i + 2] = (uint8_t)(s->h[i] >> 8);
        out[4 * i + 3] = (uint8_t)s->h[i];
    }
}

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
