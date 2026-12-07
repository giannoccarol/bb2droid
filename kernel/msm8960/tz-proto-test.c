// SPDX-License-Identifier: Apache-2.0
// Copyright The bb2droid Authors
/*
 * tz-proto-test.c - host harness for mach/q20_tz_proto.h, driven by tz-proto-test.py.
 *
 * Compiles the kernel's header (arch/arm/mach-msm/include/mach/q20_tz_proto.h, which
 * tz-proto-test.py takes out of the patch series) next to the loader's own code
 * (bb10/loader/loader-handoff.h, read only) and answers one request per line of
 * standard input.  The include paths are given by tz-proto-test.py.
 *
 *   block <counter> <tzbuf_pa> <period_ms> <left_ms> <pid> <H hex> <clear_h>
 *       the Q20Z block as the loader's ow_q20z() writes it
 *       -> "block <0x80 bytes hex>"
 *   parse <0x80 bytes hex>
 *       -> "parse rc=<kernel q20z_parse> loader_valid=<ow_q20z_valid> counter=.. tzbuf=.. period=..
 *           left=.. pid=.. h=<hex>"   (the fields only when rc is 0)
 *   token <counter> <H hex>
 *       -> "token <36 bytes hex>"     what the kernel hashes for that counter
 *   cmd <buf_pa> <token hex> <0x100 bytes hex: the buffer as found>
 *       -> "cmd <0x100 bytes hex> steps=<n> <off>=<val> ..."   after the kernel's writes
 *
 * Numbers are hex without prefix. Says nothing about the device.
 */
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "loader-crit.h"
#include "loader-handoff.h"

typedef uint8_t u8;
typedef uint32_t u32;
#include "mach/q20_tz_proto.h"

static int unhex(const char *s, unsigned char *out, size_t n)
{
    size_t i;
    unsigned v;

    if (strlen(s) != 2 * n)
        return -1;
    for (i = 0; i < n; i++) {
        if (sscanf(s + 2 * i, "%2x", &v) != 1)
            return -1;
        out[i] = (unsigned char)v;
    }
    return 0;
}

static void hex(const unsigned char *p, size_t n)
{
    size_t i;

    for (i = 0; i < n; i++)
        printf("%02x", p[i]);
}

int main(void)
{
    static char line[4096], a[8][1024];
    int lineno = 0;

    while (fgets(line, sizeof line, stdin)) {
        int n = sscanf(line, "%1023s %1023s %1023s %1023s %1023s %1023s %1023s %1023s", a[0], a[1], a[2], a[3], a[4],
                       a[5], a[6], a[7]);

        lineno++;
        if (n >= 8 && !strcmp(a[0], "block")) {
            struct ow_export x;
            unsigned char t[OWQ_BYTES];

            memset(&x, 0, sizeof x);
            x.counter = (uint32_t)strtoul(a[1], 0, 16);
            x.tzbuf_pa = (uint32_t)strtoul(a[2], 0, 16);
            x.period_ns = (uint64_t)strtoul(a[3], 0, 16) * 1000000u;
            x.pid = (uint32_t)strtoul(a[5], 0, 16);
            x.has_h = 1;
            if (unhex(a[6], x.h, sizeof x.h))
                goto bad;
            ow_q20z(t, &x, (uint32_t)strtoul(a[4], 0, 16), atoi(a[7]));
            printf("block ");
            hex(t, sizeof t);
            printf("\n");
        } else if (n >= 2 && !strcmp(a[0], "parse")) {
            unsigned char raw[Q20Z_BYTES];
            struct q20z_block b;
            int rc;

            if (unhex(a[1], raw, sizeof raw))
                goto bad;
            memset(&b, 0xEE, sizeof b);
            rc = q20z_parse(raw, &b);
            printf("parse rc=%d loader_valid=%d", rc, ow_q20z_valid(raw));
            if (rc == Q20Z_OK) {
                printf(" counter=%08x tzbuf=%08x period=%x left=%x pid=%x h=", b.counter, b.tzbuf_pa, b.period_ms,
                       b.left_ms, b.pid);
                hex(b.h, sizeof b.h);
            }
            printf("\n");
        } else if (n >= 3 && !strcmp(a[0], "token")) {
            unsigned char h[Q20Z_H_BYTES], in[Q20_TZ_TOKEN_IN_BYTES];

            if (unhex(a[2], h, sizeof h))
                goto bad;
            q20_tz_token_input(in, (u32)strtoul(a[1], 0, 16), h);
            printf("token ");
            hex(in, sizeof in);
            printf("\n");
        } else if (n >= 4 && !strcmp(a[0], "cmd")) {
            unsigned char token[Q20_TZ_TOKEN_BYTES], buf[0x100];
            u32 pa = (u32)strtoul(a[1], 0, 16), off, val;
            unsigned step;

            if (unhex(a[2], token, sizeof token) || unhex(a[3], buf, sizeof buf))
                goto bad;
            for (step = 0; q20_tz_cmd_step(step, pa, token, &off, &val); step++) {
                if (off + 4 > sizeof buf)
                    goto bad;
                q20z_put32(buf + off, val);
            }
            printf("cmd ");
            hex(buf, sizeof buf);
            printf(" steps=%u", step);
            for (step = 0; q20_tz_cmd_step(step, pa, token, &off, &val); step++)
                printf(" %x=%x", off, val);
            printf("\n");
        } else {
bad:
            printf("error line %d\n", lineno);
            return 1;
        }
    }
    return 0;
}
