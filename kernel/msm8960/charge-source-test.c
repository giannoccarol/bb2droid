// SPDX-License-Identifier: Apache-2.0
// Copyright The bb2droid Authors
/*
 * charge-source-test.c - host harness for mach/q20_charge_source.h, driven by charge-source-test.py.
 *
 * Compiles the kernel's header as it is and runs what the charge supervisor writes when a source
 * appears on a phone that was started without one against a made-up PMIC: every write by itself,
 * every way a write can fail, and made-up registers and polls.  Arguments: seed=<n> polls=<n>.
 * Prints one "ok" or "FAIL" line per item and "SUMMARY <n> <failed>".  The PMIC in here is an
 * array; it says nothing about the device.
 */
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

typedef uint8_t u8;
typedef uint16_t u16;
#include "mach/q20_charge_source.h"

static int count, failed, verbose;

static void ok(int cond, const char *what)
{
    count++;
    if (!cond) {
        failed++;
        printf("FAIL %s\n", what);
    } else if (verbose) {
        printf("ok   %s\n", what);
    }
}

static uint32_t rng_state = 1;

static uint32_t rnd(void)
{
    rng_state ^= rng_state << 13;
    rng_state ^= rng_state >> 17;
    rng_state ^= rng_state << 5;
    return rng_state;
}

/* the charger's registers as the phone had them, 2026-12-30: started without a cable, one put in later */
static u8 pmic[0x400];

static void phone(void)
{
    static const struct { u16 reg; u8 val; } found[] = {
        { 0x004, 0x84 }, { 0x005, 0x0a }, { 0x006, 0x01 }, { 0x007, 0xd8 }, { 0x204, 0x81 }, { 0x205, 0x11 },
        { 0x210, 0x14 }, { 0x211, 0x80 }, { 0x212, 0x72 }, { 0x213, 0x34 }, { 0x214, 0xf8 }, { 0x215, 0x0f },
        { 0x216, 0x1c }, { 0x217, 0x05 }, { 0x218, 0xa0 }, { 0x219, 0x28 }, { 0x21a, 0x94 }, { 0x21b, 0x77 },
        { 0x21c, 0x47 }, { 0x21d, 0x04 }, { 0x220, 0x12 }, { 0x221, 0x12 }, { 0x222, 0x08 },
    };
    size_t i;

    memset(pmic, 0, sizeof(pmic));
    for (i = 0; i < sizeof(found) / sizeof(found[0]); i++)
        pmic[found[i].reg] = found[i].val;
}

static struct q20k_src_regs regs(void)
{
    struct q20k_src_regs s = { pmic[0x204], pmic[0x205], pmic[0x210], pmic[0x216], pmic[0x220], pmic[0x221] };

    return s;
}

static int safe_mv(void) { return (pmic[0x221] & 0x7f) * 20 + 3240; }
static int max_mv(void) { return (pmic[0x220] & 0x7f) * 20 + 3240 + (pmic[0x220] & 0x80 ? 10 : 0); }
static int iusb_ix(void) { return (pmic[0x005] >> 2) & 7; }
static bool input_open(void) { return !(pmic[0x216] & 0x04); }

/* board-q20-batt.c's q20k_wr(): read, change the field, write, read back.  stuck: the register that does not take it. */
static int wr(const struct q20k_src_write *w, int stuck)
{
    u8 v = (u8)((pmic[w->reg] & ~w->mask) | w->val);

    if (!q20k_src_write_ok(w->reg, w->mask, w->val))
        return -1;
    if (w->reg != stuck)
        pmic[w->reg] = v;
    return (pmic[w->reg] & w->mask) == w->val ? 0 : -5;
}

static int bring_up(int stuck, bool *order_ok)
{
    int i, rc = 0;

    *order_ok = true;
    for (i = 0; i < Q20K_SRC_NWRITES && !rc; i++) {
        rc = wr(&q20k_src_writes[i], stuck);
        if (max_mv() > safe_mv() || safe_mv() > 4360 || max_mv() > 4350)
            *order_ok = false;              /* never above the limit, at no point in between */
        if (input_open() && (iusb_ix() != 1 || max_mv() != 4350 || safe_mv() != 4360))
            *order_ok = false;              /* the input opens last, at 500 mA */
        if (pmic[0x216] & 0x80)
            *order_ok = false;              /* no charge starts here */
    }
    if (rc)
        wr(&q20k_src_undo, stuck);
    return rc;
}

static void the_phone(void)
{
    struct q20k_src_regs s;
    u8 before[sizeof(pmic)];
    bool order;
    int i, changed = 0;

    phone();
    s = regs();
    ok(q20k_src_not_waiting(&s) == NULL, "the phone of 2026-12-30: a start without a cable, waits for a source");
    memcpy(before, pmic, sizeof(pmic));
    ok(bring_up(-1, &order) == 0 && order, "the writes hold; no limit is passed on the way; the input opens last, at 500 mA");
    ok(safe_mv() == 4360 && max_mv() == 4350 && pmic[0x213] == 0x34 && pmic[0x205] == 0x11,
       "after them: VDD_SAFE 4360, VDD_MAX 4350, VBATDET 4280 mV, IBAT_MAX still 1075 mA");
    ok(pmic[0x221] == 0x38 && pmic[0x220] == 0xb7 && pmic[0x216] == 0x18 && pmic[0x005] == 0x06,
       "after them: the registers of a start with a computer's cable (0x38, 0xb7, 0x18, 0x06)");
    for (i = 0; i < (int)sizeof(pmic); i++)
        changed += before[i] != pmic[i];
    ok(changed == 4, "four registers changed, no other");
    s = regs();
    ok(q20k_src_not_waiting(&s) != NULL, "and it is not that case a second time");
}

static void failures(void)
{
    int i;

    for (i = 0; i < Q20K_SRC_NWRITES; i++) {
        char what[100];
        bool order;
        int rc;

        phone();
        if (q20k_src_writes[i].reg == 0x213)
            pmic[0x213] = 0x37;             /* so that there is something to refuse */
        rc = bring_up(q20k_src_writes[i].reg, &order);
        snprintf(what, sizeof(what), "0x%03x does not take its value: error, the input stays closed", q20k_src_writes[i].reg);
        ok(rc != 0 && order && !input_open(), what);
    }
}

static void other_registers(void)
{
    static const struct { u16 reg; u8 val; const char *what; bool waits; } c[] = {
        { 0x221, 0x38, "VDD_SAFE 4360 already, VDD_MAX still 3600: waits", true },
        { 0x221, 0x39, "VDD_SAFE 4380 mV: not BB10's, left alone", false },
        { 0x221, 0x00, "VDD_SAFE 3240 mV: not BB10's, left alone", false },
        { 0x220, 0xb7, "VDD_MAX 4350 above VDD_SAFE 3600: left alone", false },
        { 0x220, 0x26, "VDD_MAX 4000 mV: left alone", false },
        { 0x205, 0x04, "IBAT_MAX 425 mA: left alone", false },
        { 0x210, 0x15, "IBAT_SAFE 1275 mA: left alone", false },
        { 0x204, 0x83, "CHARGE_DIS: left alone", false },
        { 0x216, 0x9c, "CHG_EN: left alone", false },
        { 0x216, 0x18, "the input open with limits at reset: left alone", false },
    };
    struct q20k_src_regs s;
    size_t i;
    bool order;

    for (i = 0; i < sizeof(c) / sizeof(c[0]); i++) {
        phone();
        pmic[c[i].reg] = c[i].val;
        s = regs();
        ok((q20k_src_not_waiting(&s) == NULL) == c[i].waits, c[i].what);
    }
    phone();
    pmic[0x221] = 0x38;
    pmic[0x220] = 0xb7;
    pmic[0x005] = 0x1e;
    s = regs();
    ok(q20k_src_not_waiting(&s) == NULL && bring_up(-1, &order) == 0 && order && iusb_ix() == 1 && input_open(),
       "a cable seen and lost before the handoff: waits, and the wall charger's 1500 mA goes down to 500 before the input opens");
}

static void allowed_writes(void)
{
    int reg, mask, val, allowed = 0, bad = 0;
    static const int masks[] = { 0x04, 0x1c, 0x3f, 0x7f, 0x80, 0xff };

    for (reg = 0; reg < 0x400; reg++)
        for (mask = 0; mask < 6; mask++)
            for (val = 0; val < 256; val++)
                if (q20k_src_write_ok((u16)reg, (u8)masks[mask], (u8)val)) {
                    allowed++;
                    if (reg != 0x005 && reg != 0x213 && reg != 0x216 && reg != 0x220 && reg != 0x221)
                        bad++;
                }
    ok(allowed == Q20K_SRC_NWRITES + 1 && !bad, "of all registers, masks and values six writes are allowed: the five and the undo");
}

static void polls(void)
{
    int n = 0;

    ok(!q20k_src_poll(&n, true, 0x84, false) && q20k_src_poll(&n, true, 0x84, false) && n == 0, "a source on two polls in a row: now");
    ok(!q20k_src_poll(&n, true, 0x84, false) && !q20k_src_poll(&n, false, 0x04, false) && n == 0, "gone at the second poll: from the start");
    ok(!q20k_src_poll(&n, true, 0x04, false) && !q20k_src_poll(&n, true, 0x04, false), "bit 7 of 0x004 clear (battery below the weak threshold): never");
    ok(!q20k_src_poll(&n, true, 0x84, true) && !q20k_src_poll(&n, true, 0x84, true) && n == 0, "held off: never");
}

static void random_runs(long n)
{
    long i, writes = 0;
    int bad = 0, cnt = 0, run = 0;

    for (i = 0; i < n; i++) {
        struct q20k_src_regs s;
        static const u8 vs[] = { 0x12, 0x38, 0xb7, 0x37, 0x26, 0x39, 0x00, 0xff };
        bool src = rnd() % 3, off = !(rnd() % 4), order, now;
        u8 pbl1 = rnd() % 4 ? 0x84 : 0x04;

        phone();
        pmic[0x221] = vs[rnd() % 8];
        pmic[0x220] = vs[rnd() % 8];
        pmic[0x216] = (u8)(0x18 | (rnd() % 4 ? 4 : 0) | (rnd() % 8 ? 0 : 0x80));
        pmic[0x005] = (u8)rnd();
        s = regs();
        if (q20k_src_not_waiting(&s))
            continue;
        run = (src && (pbl1 & 0x80) && !off) ? run + 1 : 0;
        now = q20k_src_poll(&cnt, src, pbl1, off);
        if (now != (run == 2))
            bad++;
        if (!now)
            continue;
        run = 0;
        writes++;
        if (bring_up(rnd() % 6 ? -1 : q20k_src_writes[rnd() % 5].reg, &order) && input_open())
            bad++;
        if (!order)
            bad++;
    }
    ok(!bad && writes > 100, "made-up registers and polls: only on two polls in a row, never a limit passed, never open after an error");
}

int main(int argc, char **argv)
{
    long n = 100000;
    int i;

    for (i = 1; i < argc; i++) {
        if (!strncmp(argv[i], "seed=", 5))
            rng_state = (uint32_t)strtoul(argv[i] + 5, NULL, 10) | 1;
        if (!strncmp(argv[i], "polls=", 6))
            n = strtol(argv[i] + 6, NULL, 10);
    }
    verbose = getenv("CHARGE_SOURCE_VERBOSE") != NULL;
    the_phone();
    failures();
    other_registers();
    allowed_writes();
    polls();
    random_runs(n);
    printf("SUMMARY %d %d\n", count, failed);
    return failed != 0;
}
