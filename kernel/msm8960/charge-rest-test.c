// SPDX-License-Identifier: Apache-2.0
// Copyright The bb2droid Authors
/*
 * charge-rest-test.c - host harness for mach/q20_charge_rest.h, driven by charge-rest-test.py.
 *
 * Compiles the kernel's header (arch/arm/mach-msm/include/mach/q20_charge_rest.h, which
 * charge-rest-test.py takes out of the patch series) as it is and runs the supervisor's "may a
 * charge start now" through fixed cases, through a full battery that relaxes after every end of
 * charge (the phone of 2026-12-10), and through made-up polls.  Arguments: seed=<n> polls=<n>.
 * Prints one "ok" or "FAIL" line per item and "SUMMARY <n> <failed>".  The cell in here is
 * arithmetic made to follow the phone's few numbers; it says nothing about the device.
 */
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "mach/q20_charge_rest.h"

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

static uint32_t rng_state;

static uint32_t rnd(void)
{
    rng_state ^= rng_state << 13;
    rng_state ^= rng_state >> 17;
    rng_state ^= rng_state << 5;
    return rng_state;
}

/* The start condition before the rest existed (patches 0144 and 0146), for comparison. */
static bool old_low(int vcell, int vdd_max, bool vbatdet_low)
{
    return vcell < vdd_max - 60 || (vdd_max == 4350 && vbatdet_low);
}

static void fixed_cases(void)
{
    struct q20k_idle fresh = { 0, false }, resting = { 0, true };

    ok(Q20K_VBATDET_STOP_MV == 4280 && Q20K_START_MARGIN_MV == 60 && Q20K_REST_MARGIN_MV == 60 && Q20K_START_POLLS == 2 &&
       Q20K_ROW_FULL_MV == 4350 && Q20K_REST_MIN_S == 1800,
       "the constants: VBATDET 4280 mV at a stop, 60 mV margins, two polls, 4350 mV rows, 30 minutes of rest for VBATDET_LOW");

    /* a new source */
    ok(q20k_idle_reason(&fresh, 4289, 4350, false, 0) == Q20K_START_CELL, "new source: 4289 mV in a 4350 mV row starts (below 4290)");
    ok(q20k_idle_reason(&fresh, 4290, 4350, false, 0) == Q20K_START_NONE, "new source: 4290 mV does not start");
    ok(q20k_idle_reason(&fresh, 4300, 4350, true, 0) == Q20K_START_VBATDET, "new source: VBATDET_LOW starts in a 4350 mV row");
    ok(q20k_idle_reason(&fresh, 3939, 4000, false, 0) == Q20K_START_CELL, "new source: 3939 mV in the 4000 mV row starts (below 3940)");
    ok(q20k_idle_reason(&fresh, 3940, 4000, true, 0) == Q20K_START_NONE, "new source: VBATDET_LOW says nothing in the 4000 mV row");

    /* resting after an end of charge */
    ok(q20k_idle_reason(&resting, 4285, 4350, false, 86400) == Q20K_START_NONE, "resting: 4285 mV, where a full cell rests, does not start");
    ok(q20k_idle_reason(&resting, 4221, 4350, false, 86400) == Q20K_START_NONE, "resting: 4221 mV without VBATDET_LOW does not start");
    ok(q20k_idle_reason(&resting, 4220, 4350, false, 86400) == Q20K_START_NONE, "resting: 4220 mV is not below VBATDET - 60 mV");
    ok(q20k_idle_reason(&resting, 4219, 4350, false, 0) == Q20K_START_CELL_REST, "resting: 4219 mV starts even with the status bit silent");
    ok(q20k_idle_reason(&resting, 4285, 4350, true, 1800) == Q20K_START_VBATDET,
       "resting: VBATDET_LOW starts 30 minutes after the end of charge, as BB10 restarts");
    ok(q20k_idle_reason(&resting, 4285, 4350, true, 0) == Q20K_START_NONE && q20k_idle_reason(&resting, 4285, 4350, true, 1799) == Q20K_START_NONE,
       "resting: VBATDET_LOW within 30 minutes of the end of charge does not start");
    ok(q20k_idle_reason(&resting, 4219, 4350, true, 0) == Q20K_START_CELL_REST,
       "resting: a cell below 4220 mV starts at once, VBATDET_LOW or not");
    ok(q20k_idle_reason(&resting, 3900, 4000, true, 86400) == Q20K_START_NONE && q20k_idle_reason(&resting, 3000, 4000, false, 86400) == Q20K_START_NONE,
       "resting in the 4000 mV row: nothing starts");

    /* two polls in a row, and a stop condition */
    {
        struct q20k_idle s = { 0, false };

        ok(q20k_idle_poll(&s, false, 4200, 4350, false, 0) == Q20K_START_NONE && s.start_count == 1, "first poll with a reason: no start yet");
        ok(q20k_idle_poll(&s, false, 4200, 4350, false, 0) == Q20K_START_CELL && s.start_count == 0, "second poll in a row: start, count back to 0");
        ok(q20k_idle_poll(&s, false, 4200, 4350, false, 0) == Q20K_START_NONE, "the count starts again after a start");
        ok(q20k_idle_poll(&s, false, 4300, 4350, false, 0) == Q20K_START_NONE && s.start_count == 0, "a poll without a reason clears the count");
        ok(q20k_idle_poll(&s, false, 4200, 4350, false, 0) == Q20K_START_NONE && q20k_idle_poll(&s, true, 4200, 4350, true, 0) == Q20K_START_NONE &&
           s.start_count == 0, "a stop condition clears the count and starts nothing");
    }

    /* the rest begins and ends */
    {
        struct q20k_idle s = { 1, false };

        q20k_idle_ended(&s);
        ok(s.rest && s.start_count == 0, "an end of charge begins the rest and clears the count");
        ok(q20k_idle_poll(&s, false, 4285, 4350, false, 10) == Q20K_START_NONE && q20k_idle_poll(&s, false, 4285, 4350, false, 86400) == Q20K_START_NONE &&
           s.rest, "resting: 4285 mV on any number of polls starts nothing and the rest stays");
        ok(q20k_idle_poll(&s, false, 4279, 4350, true, 1790) == Q20K_START_NONE && s.start_count == 0,
           "resting: VBATDET_LOW before the 30 minutes does not even count as a poll with a reason");
        ok(q20k_idle_poll(&s, false, 4279, 4350, true, 1800) == Q20K_START_NONE && q20k_idle_poll(&s, false, 4279, 4350, true, 1810) == Q20K_START_VBATDET &&
           s.rest, "resting: VBATDET_LOW on two polls after the 30 minutes starts, and the rest stays for the charge after it");
        q20k_idle_usb_gone(&s);
        ok(!s.rest && s.start_count == 0, "USB removed ends the rest");
        ok(q20k_idle_poll(&s, false, 4285, 4350, false, 0) == Q20K_START_NONE && q20k_idle_poll(&s, false, 4285, 4350, false, 0) == Q20K_START_CELL,
           "after a replug 4285 mV starts a charge again (a new source)");
    }
}

/*
 * A full battery on USB, as the phone showed it on 2026-12-10: 4334 mV while charging; the
 * software end of charge two polls (20 s) after each start; then the cell relaxes, below 4290 mV
 * at the next poll, towards rest_mv.  VBATDET_LOW is the comparator at 4280 mV.  with_rest 0
 * leaves the rest out (q20k_idle_ended() never called): the supervisor before this header.
 * Returns the number of starts in polls polls of 10 s.
 */
static int full_battery(bool with_rest, int rest_mv, int sink_after_polls, int sink_mv, int polls, int *first_restart_poll)
{
    struct q20k_idle s = { 0, false };
    bool charging = false;
    int starts = 0, charged = 0, since_stop = 1000, i;

    *first_restart_poll = -1;
    for (i = 0; i < polls; i++) {
        int vcell;

        if (charging) {
            vcell = 4334;
            if (++charged >= 2) {           /* the end of charge needs its condition twice */
                charging = false;
                since_stop = 0;
                if (with_rest)
                    q20k_idle_ended(&s);
            }
            continue;
        }
        since_stop++;
        /* 4332 mV at the stop, 4288 at the next poll, then 2 mV a poll down to where it rests */
        vcell = 4288 - 2 * (since_stop - 1);
        if (vcell < rest_mv)
            vcell = rest_mv;
        if (sink_after_polls && i >= sink_after_polls)
            vcell = sink_mv;
        if (q20k_idle_poll(&s, false, vcell, 4350, vcell < 4280, (unsigned int)since_stop * 10) != Q20K_START_NONE) {
            charging = true;
            charged = 0;
            if (starts == 1)
                *first_restart_poll = i;
            starts++;
        }
    }
    return starts;
}

static void scenarios(void)
{
    char what[240];
    int first, n, m;

    /* 405 s on the phone: polls 40, starts 10 */
    n = full_battery(false, 4285, 0, 0, 40, &first);
    snprintf(what, sizeof(what), "without the rest, a full cell that rests at 4285 mV: %d starts in 40 polls (the phone: 10)", n);
    ok(n >= 9 && n <= 11, what);
    n = full_battery(true, 4285, 0, 0, 40, &first);
    snprintf(what, sizeof(what), "with the rest, the same cell: %d start in 40 polls", n);
    ok(n == 1, what);
    n = full_battery(true, 4285, 0, 0, 8640, &first);
    snprintf(what, sizeof(what), "with the rest, the same cell for 24 hours: %d start", n);
    ok(n == 1, what);
    /* a cell that sinks under the comparator an hour later (load, self-discharge): BB10's restart */
    n = full_battery(true, 4285, 360, 4270, 400, &first);
    snprintf(what, sizeof(what), "with the rest, the cell at 4270 mV from poll 360 (an hour in): charged again at poll %d (%d starts)", first, n);
    ok(first == 361 && n == 2, what);
    /* a cell that is really drained does not wait for the 30 minutes */
    n = full_battery(true, 4285, 30, 4210, 40, &first);
    snprintf(what, sizeof(what), "with the rest, the cell at 4210 mV from poll 30 (5 minutes in): charged again at poll %d", first);
    ok(first == 31, what);
    /* a cell that rests just under the comparator: the 30 minutes bound the top-ups */
    n = full_battery(true, 4278, 0, 0, 40, &first);
    snprintf(what, sizeof(what), "with the rest, a cell that rests at 4278 mV, under the comparator: %d start in 40 polls", n);
    ok(n == 1, what);
    n = full_battery(true, 4278, 0, 0, 8640, &first);
    m = full_battery(false, 4278, 0, 0, 8640, &first);
    snprintf(what, sizeof(what), "the same cell for 24 hours: %d starts with the rest (at most two an hour), %d without", n, m);
    ok(n >= 40 && n <= 49 && m > 1000, what);
}

static void random_polls(int polls)
{
    struct q20k_idle s = { 0, false };
    int run = 0, i, bad_stop = 0, bad_single = 0, bad_rest_cell = 0, bad_warm = 0, bad_old = 0, bad_never = 0, bad_early = 0, starts = 0;

    for (i = 0; i < polls; i++) {
        uint32_t r = rnd();
        int vdd_max = (r & 3) ? 4350 : 4000;
        int vcell = 3800 + (int)((r >> 2) % 560);
        bool vbatdet_low = (r >> 12) & 1;
        bool stop = ((r >> 13) & 15) == 0;
        bool rest = s.rest;
        unsigned int rested_s = (r >> 27) & 1 ? 1800 + (r >> 17) % 5000 : (r >> 17) % 1800;
        enum q20k_start reason = q20k_idle_reason(&s, vcell, vdd_max, vbatdet_low, rested_s);
        enum q20k_start why;

        /* not resting, the reason is the condition of patches 0144 and 0146, nothing else */
        if (!rest && (reason != Q20K_START_NONE) != old_low(vcell, vdd_max, vbatdet_low))
            bad_old++;
        /* resting never starts where the old condition would not have */
        if (rest && reason != Q20K_START_NONE && !old_low(vcell, vdd_max, vbatdet_low))
            bad_never++;
        why = q20k_idle_poll(&s, stop, vcell, vdd_max, vbatdet_low, rested_s);
        run = (stop || reason == Q20K_START_NONE) ? 0 : run + 1;
        if (why != Q20K_START_NONE) {
            starts++;
            if (stop)
                bad_stop++;
            if (run < Q20K_START_POLLS)
                bad_single++;
            if (rest && why == Q20K_START_CELL)
                bad_rest_cell++;
            if (rest && vdd_max != 4350)
                bad_warm++;
            if (rest && why == Q20K_START_VBATDET && rested_s < Q20K_REST_MIN_S)
                bad_early++;
            run = 0;
            if ((r >> 20) & 1)
                q20k_idle_ended(&s);        /* this charge ends by itself */
        }
        if (((r >> 21) & 63) == 0)
            q20k_idle_usb_gone(&s);
        else if (((r >> 21) & 63) == 1)
            q20k_idle_ended(&s);
    }
    ok(starts > polls / 200, "made-up polls: charges do start");
    ok(!bad_stop, "made-up polls: never a start while a stop condition holds");
    ok(!bad_single, "made-up polls: never a start without the reason on two polls in a row");
    ok(!bad_rest_cell, "made-up polls: resting, never a start on the VDD_MAX - 60 mV threshold");
    ok(!bad_warm, "made-up polls: resting, never a start in the 4000 mV row");
    ok(!bad_early, "made-up polls: resting, never a start on VBATDET_LOW within 30 minutes of the end of charge");
    ok(!bad_old, "made-up polls: not resting, the reason to start is exactly the condition before the rest");
    ok(!bad_never, "made-up polls: resting never adds a start the old condition would not have made");
}

int main(int argc, char **argv)
{
    int polls = 200000, i;

    verbose = getenv("CHARGE_REST_VERBOSE") != NULL;
    rng_state = 20261210;
    for (i = 1; i < argc; i++) {
        if (!strncmp(argv[i], "seed=", 5))
            rng_state = (uint32_t)strtoul(argv[i] + 5, NULL, 10) | 1;
        else if (!strncmp(argv[i], "polls=", 6))
            polls = atoi(argv[i] + 6);
    }
    fixed_cases();
    scenarios();
    random_polls(polls);
    printf("SUMMARY %d %d\n", count, failed);
    return failed ? 1 : 0;
}
