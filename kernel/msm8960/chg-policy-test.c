// SPDX-License-Identifier: Apache-2.0
// Copyright The bb2droid Authors
/*
 * chg-policy-test.c - host harness for mach/q20_chg_policy.h, driven by chg-policy-test.py.
 *
 * Compiles the kernel's header (arch/arm/mach-msm/include/mach/q20_chg_policy.h, which
 * chg-policy-test.py takes out of the patch series) as it is and runs the decisions of
 * q20_chg=limit through fixed cases and through made-up polls.  Arguments: the limits
 * chg-policy-test.py read from devices/classic/hardware/charge-limits.tsv, as name=value,
 * and seed=<n> polls=<n>.  Prints one "ok" or "FAIL" line per item and "SUMMARY <n> <failed>".
 * Says nothing about the device.
 */
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

typedef uint8_t u8;
typedef uint16_t u16;
#include "mach/q20_chg_policy.h"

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

/* The table, as chg-policy-test.py read it. */
static int tab(int argc, char **argv, const char *name)
{
    size_t n = strlen(name);
    int i;

    for (i = 1; i < argc; i++)
        if (!strncmp(argv[i], name, n) && argv[i][n] == '=')
            return atoi(argv[i] + n + 1);
    fprintf(stderr, "missing argument %s\n", name);
    exit(2);
}

static uint32_t rng_state;

static uint32_t rnd(void)
{
    rng_state ^= rng_state << 13;
    rng_state ^= rng_state >> 17;
    rng_state ^= rng_state << 5;
    return rng_state;
}

static int pick(int lo, int hi)        /* lo..hi */
{
    return lo + (int)(rnd() % (uint32_t)(hi - lo + 1));
}

static struct q20c_pol_in good_in(int t_dc, int vcell, int avg)
{
    struct q20c_pol_in in;

    memset(&in, 0, sizeof(in));
    in.regs_ok = in.rt_ok = in.temp_ok = in.gauge_ok = in.online = in.id_ok = 1;
    in.temp_dc = t_dc;
    in.vcell_mv = vcell;
    in.avg_ma = avg;
    return in;
}

static void start(struct q20c_pol_state *st, int ma, int mv)
{
    const char *why = NULL;

    q20c_pol_init(st, (u8)q20c_pol_ibat_code(ma), (u8)q20c_pol_vdd_code(mv), 0x37, 0x14, &why);
}

static int band_name_is(const struct q20c_pol_state *st, const char *name)
{
    return st->band >= 0 && !strcmp(q20c_pol_bands[st->band].name, name);
}

static void test_table(int argc, char **argv)
{
    char msg[160];
    int cool = tab(argc, argv, "cool_temp") * 10, warm = tab(argc, argv, "warm_temp") * 10;
    int cold = tab(argc, argv, "btc_override_cold_degc") * 10;
    int hot = tab(argc, argv, "btc_override_hot_degc") * 10;
    int b;

    ok(Q20CP_TAB_IBAT_MA == tab(argc, argv, "max_bat_chg_current"), "table: 1075 mA = max_bat_chg_current");
    ok(Q20CP_TAB_VDD_MV == tab(argc, argv, "max_voltage"), "table: 4350 mV = max_voltage");
    ok(Q20CP_SAFE_IBAT_MA == tab(argc, argv, "safe_current_ma"), "table: 1250 mA = safe_current_ma");
    ok(Q20CP_HYST_DC == tab(argc, argv, "hysteresis_temp") * 10, "table: hysteresis = hysteresis_temp");
    ok(Q20CP_RESUME_MV == tab(argc, argv, "resume_voltage_delta"), "table: resume delta = resume_voltage_delta");
    ok(Q20CP_SAFE_VDD_MV == tab(argc, argv, "max_voltage") + tab(argc, argv, "VDD_MAX_INCREASE_MV"),
       "table: 4360 mV = max_voltage + VDD_MAX_INCREASE_MV");
    ok(q20c_pol_bands[0].hi == cold && q20c_pol_bands[0].ma == 0, "bands: no charging below btc_override_cold_degc");
    ok(q20c_pol_bands[1].lo == cold && q20c_pol_bands[1].hi == cool &&
       q20c_pol_bands[1].ma == tab(argc, argv, "cool_bat_chg_current") &&
       q20c_pol_bands[1].mv == tab(argc, argv, "cool_bat_voltage"), "bands: cool = cool_temp, cool_bat_chg_current, cool_bat_voltage");
    ok(q20c_pol_bands[2].lo == cool && q20c_pol_bands[2].hi == warm &&
       q20c_pol_bands[2].ma == tab(argc, argv, "max_bat_chg_current") &&
       q20c_pol_bands[2].mv == tab(argc, argv, "max_voltage"), "bands: normal = max_bat_chg_current, max_voltage");
    ok(q20c_pol_bands[3].lo == warm && q20c_pol_bands[3].hi == hot &&
       q20c_pol_bands[3].ma == tab(argc, argv, "warm_bat_chg_current") &&
       q20c_pol_bands[3].mv == tab(argc, argv, "warm_bat_voltage"), "bands: warm = warm_temp, warm_bat_chg_current, warm_bat_voltage");
    ok(q20c_pol_bands[4].lo == hot && q20c_pol_bands[4].ma == 0, "bands: no charging at btc_override_hot_degc and above");
    for (b = 0; b < Q20CP_NBANDS; b++) {
        snprintf(msg, sizeof(msg), "bands: %s within the table maxima", q20c_pol_bands[b].name);
        ok(q20c_pol_bands[b].ma <= Q20CP_TAB_IBAT_MA && q20c_pol_bands[b].mv <= Q20CP_TAB_VDD_MV, msg);
    }
}

static void test_encoding(void)
{
    int c, v, mv, ma, good = 1;

    for (c = 0; c <= 0x3F; c++)
        good &= q20c_pol_ibat_code(q20c_pol_ibat_ma((u8)c)) == c;
    ok(good, "IBAT_MAX: code -> mA -> code for all 64 codes");
    good = 1;
    for (v = 0; v <= 0xFF; v++)
        good &= q20c_pol_vdd_mv((u8)q20c_pol_vdd_code(q20c_pol_vdd_mv((u8)v))) == q20c_pol_vdd_mv((u8)v);
    ok(good, "VDD_MAX: value -> mV -> value for all 256 values");
    good = 1;
    for (ma = 0; ma <= 4000; ma++) {
        c = q20c_pol_ibat_code(ma);
        if (ma < 225)
            good &= c == -1;
        else
            good &= c >= 0 && q20c_pol_ibat_ma((u8)c) <= ma && (ma - q20c_pol_ibat_ma((u8)c) < 50 || c == 0x3F);
    }
    ok(good, "IBAT_MAX: the code is the highest at or below the asked current");
    good = 1;
    for (mv = 0; mv <= 6000; mv++) {
        c = q20c_pol_vdd_code(mv);
        if (mv < 3240)
            good &= c == -1;
        else
            good &= c >= 0 && q20c_pol_vdd_mv((u8)c) <= mv && (mv - q20c_pol_vdd_mv((u8)c) < 10 || mv > 5790);
    }
    ok(good, "VDD_MAX: the value is the highest at or below the asked voltage");
    ok(q20c_pol_ibat_code(425) == 4 && q20c_pol_ibat_code(1075) == 17, "IBAT_MAX: 425 mA = 4, 1075 mA = 17 (pm8921-charger.c)");
    ok(q20c_pol_vdd_code(4350) == 0xB7 && q20c_pol_vdd_code(4000) == 0x26, "VDD_MAX: 4350 mV = 0xB7, 4000 mV = 0x26 (pm8921-charger.c)");
}

static void test_init(void)
{
    struct q20c_pol_state st;
    const char *why = NULL;
    int rc;

    rc = q20c_pol_init(&st, 17, 0xB7, 0x37, 0x14, &why);
    ok(!rc && st.ceil_ma == 1075 && st.ceil_mv == 4350 && st.band == -1, "init: BB10's 1075 mA / 4350 mV give that ceiling");
    rc = q20c_pol_init(&st, 4, 0x26, 0x37, 0x14, &why);
    ok(!rc && st.ceil_ma == 425 && st.ceil_mv == 4000, "init: 425 mA / 4000 mV as found stay the ceiling (never raised to the table)");
    rc = q20c_pol_init(&st, 0x3F, 0xFF, 0x37, 0x14, &why);
    ok(!rc && st.ceil_ma == 1075 && st.ceil_mv == 4350, "init: values above the table are cut to 1075 mA / 4350 mV");
    rc = q20c_pol_init(&st, 17, 0xB8, 0x37, 0x14, &why);
    ok(!rc && st.ceil_mv == 4350, "init: 4360 mV as found (VDD_MAX + 10 mV) gives a 4350 mV ceiling");
    rc = q20c_pol_init(&st, 17, 0xB7, 0x38, 0x14, &why);
    ok(!rc, "init: VDD_SAFE 4360 mV and IBAT_SAFE 1225 mA as found are accepted");
    why = NULL;
    rc = q20c_pol_init(&st, 17, 0xB7, 0x39, 0x14, &why);
    ok(rc == -1 && why, "init: refused when VDD_SAFE reads above 4360 mV");
    why = NULL;
    rc = q20c_pol_init(&st, 17, 0xB7, 0x37, 0x15, &why);
    ok(rc == -1 && why, "init: refused when IBAT_SAFE reads above 1250 mA");
}

static void test_gate(void)
{
    struct q20c_pol_state st;
    int v, good = 1;

    start(&st, 725, 4200);
    for (v = 0; v <= 0xFF; v++) {
        good &= q20c_pol_write_ok(&st, 0x205, 0x3F, (u8)v) == (q20c_pol_ibat_ma((u8)v) <= 725);
        good &= q20c_pol_write_ok(&st, 0x220, 0xFF, (u8)v) ==
            (q20c_pol_vdd_mv((u8)v) <= 4200 && q20c_pol_vdd_mv((u8)v) >= 3400);
        good &= !q20c_pol_write_ok(&st, 0x205, 0xFF, (u8)v) && !q20c_pol_write_ok(&st, 0x220, 0x7F, (u8)v);
        good &= !q20c_pol_write_ok(&st, 0x204, 0x02, (u8)v) && !q20c_pol_write_ok(&st, 0x221, 0xFF, (u8)v) &&
            !q20c_pol_write_ok(&st, 0x210, 0x3F, (u8)v) && !q20c_pol_write_ok(&st, 0x005, 0xFF, (u8)v);
    }
    ok(good, "gate: IBAT_MAX and VDD_MAX only at or below the ceiling, every other register and mask refused");
}

static void test_walk(void)
{
    struct q20c_pol_state st;
    int ceil, cur, tgt, n, good = 1, steps_ok = 1, gate_ok = 1, worst = 0;

    for (ceil = 3400; ceil <= 4350; ceil += 10) {
        start(&st, 1075, ceil);
        for (cur = 0; cur <= 0xFF; cur++) {
            for (tgt = 0; tgt <= 0xFF; tgt++) {
                u8 c = (u8)cur, t = (u8)tgt;
                int prev;

                if (!q20c_pol_write_ok(&st, 0x220, 0xFF, t))
                    continue;           /* the glue never asks for such a target */
                for (n = 0; n < 200 && c != t; n++) {
                    prev = q20c_pol_vdd_mv(c);
                    c = q20c_pol_vdd_next(&st, c, t);
                    if (q20c_pol_vdd_mv(c) > ceil)
                        good = 0;
                    if (prev <= ceil && c != t && abs(q20c_pol_vdd_mv(c) - prev) > 20)
                        steps_ok = 0;
                    if (prev >= 3400 && !q20c_pol_write_ok(&st, 0x220, 0xFF, c))
                        gate_ok = 0;
                }
                if (c != t)
                    good = 0;
                if (n > worst)
                    worst = n;
            }
        }
    }
    ok(good, "VDD_MAX walk: every value on the way is at or below the ceiling, and the walk ends at the target");
    ok(steps_ok, "VDD_MAX walk: 20 mV steps once at or below the ceiling");
    ok(gate_ok, "VDD_MAX walk: every value on the way from a usable value passes the gate");
    ok(worst <= 130, "VDD_MAX walk: at most 130 writes");
}

static void test_bands(void)
{
    struct q20c_pol_state st;
    struct q20c_pol_out out;
    struct q20c_pol_in in;
    int t, up[Q20CP_NBANDS], down[Q20CP_NBANDS], b, prev;

    for (b = 0; b < Q20CP_NBANDS; b++)
        up[b] = down[b] = -99999;
    start(&st, 1075, 4350);
    prev = -1;
    for (t = -100; t <= 600; t++) {
        in = good_in(t, 3800, 600);
        q20c_pol_decide(&in, &st, &out);
        if (st.band != prev && prev >= 0)
            up[st.band] = t;
        prev = st.band;
    }
    prev = -1;
    for (t = 600; t >= -100; t--) {
        in = good_in(t, 3800, 600);
        q20c_pol_decide(&in, &st, &out);
        if (st.band != prev && prev >= 0)
            down[st.band] = t;
        prev = st.band;
    }
    ok(up[1] == 90 && up[2] == 210 && up[3] == 420 && up[4] == 530,
       "bands warming: cool at 9.0 C, normal at 21.0 C (3 C inside), warm at 42.0 C, hot at 53.0 C (at once)");
    ok(down[3] == 499 && down[2] == 389 && down[1] == 179 && down[0] == 59,
       "bands cooling: warm below 50 C, normal below 39 C (3 C inside), cool below 18 C, cold below 6 C (at once)");
    start(&st, 1075, 4350);
    in = good_in(300, 3800, 600);
    q20c_pol_decide(&in, &st, &out);
    ok(!out.stop && out.ma == 1075 && out.mv == 4350 && out.ibat_code == 17 && out.vdd_code == 0xB7,
       "30 C, 3800 mV: 1075 mA / 4350 mV (IBAT_MAX 17, VDD_MAX 0xB7)");
    in = good_in(450, 3800, 600);
    q20c_pol_decide(&in, &st, &out);
    ok(!out.stop && out.ma == 425 && out.mv == 4000 && out.ibat_code == 4 && out.vdd_code == 0x26,
       "45 C: 425 mA / 4000 mV (IBAT_MAX 4, VDD_MAX 0x26)");
    in = good_in(100, 3800, 300);
    q20c_pol_decide(&in, &st, &out);
    ok(!out.stop && out.ma == 425 && out.mv == 4350 && band_name_is(&st, "cool"), "10 C: 425 mA / 4350 mV");
    in = good_in(550, 3800, 300);
    q20c_pol_decide(&in, &st, &out);
    ok(out.stop && band_name_is(&st, "hot"), "55 C: stop");
    in = good_in(20, 3800, 300);
    q20c_pol_decide(&in, &st, &out);
    ok(out.stop && band_name_is(&st, "cold"), "2 C: stop");
    start(&st, 725, 4200);
    in = good_in(300, 3800, 600);
    q20c_pol_decide(&in, &st, &out);
    ok(!out.stop && out.ma == 725 && out.mv == 4200, "30 C with BB10's 725 mA / 4200 mV: kept at 725 mA / 4200 mV");
    start(&st, 225, 3390);
    in = good_in(300, 3500, 100);
    q20c_pol_decide(&in, &st, &out);
    ok(out.stop, "a ceiling below 3400 mV: stop (nothing the charger can be set to)");
}

static void test_failsafe(void)
{
    struct q20c_pol_state st;
    struct q20c_pol_out out;
    struct q20c_pol_in in;
    int k;
    static const char *const names[] = { "charger registers", "charger status", "battery temperature",
                                         "gauge", "battery ID", "SoC hot", "CHGFAIL", "cell above 4360 mV" };
    char msg[120];

    for (k = 0; k < 8; k++) {
        start(&st, 1075, 4350);
        in = good_in(300, 3800, 600);
        q20c_pol_decide(&in, &st, &out);
        switch (k) {
        case 0: in.regs_ok = 0; break;
        case 1: in.rt_ok = 0; break;
        case 2: in.temp_ok = 0; break;
        case 3: in.gauge_ok = 0; break;
        case 4: in.id_ok = 0; break;
        case 5: in.soc_hot = 1; break;
        case 6: in.chgfail = 1; break;
        case 7: in.vcell_mv = 4361; break;
        }
        q20c_pol_decide(&in, &st, &out);
        snprintf(msg, sizeof(msg), "fail safe: %s -> stop", names[k]);
        ok(out.stop && out.why, msg);
    }
    start(&st, 1075, 4350);
    in = good_in(300, 4361, 600);
    q20c_pol_decide(&in, &st, &out);
    in.vcell_mv = 4300;
    q20c_pol_decide(&in, &st, &out);
    ok(out.stop, "above 4360 mV: still stopped at 4300 mV");
    in.vcell_mv = 4289;
    in.avg_ma = 0;
    q20c_pol_decide(&in, &st, &out);
    ok(!out.stop, "above 4360 mV: allowed again below 4290 mV");
}

static void test_eoc(void)
{
    struct q20c_pol_state st;
    struct q20c_pol_out out;
    struct q20c_pol_in in;

    start(&st, 1075, 4350);
    in = good_in(300, 4320, 80);
    q20c_pol_decide(&in, &st, &out);
    ok(!out.stop, "end of charge: not on the first poll");
    q20c_pol_decide(&in, &st, &out);
    ok(out.stop, "end of charge: on the second poll in a row");
    in = good_in(300, 4295, -5);
    q20c_pol_decide(&in, &st, &out);
    ok(out.stop, "end of charge: still stopped at 4295 mV");
    in.vcell_mv = 4289;
    q20c_pol_decide(&in, &st, &out);
    ok(!out.stop, "end of charge: resumes below VDD_MAX - 60 mV");
    start(&st, 1075, 4350);
    in = good_in(300, 4200, 600);
    q20c_pol_decide(&in, &st, &out);
    in = good_in(450, 4200, 0);
    q20c_pol_decide(&in, &st, &out);
    ok(out.stop && band_name_is(&st, "warm"), "normal -> warm with a 4200 mV cell: stop (above 4000 mV + 50 mV)");
    in.vcell_mv = 3950;
    q20c_pol_decide(&in, &st, &out);
    ok(out.stop, "warm: still stopped at 3950 mV");
    in.vcell_mv = 3930;
    q20c_pol_decide(&in, &st, &out);
    ok(!out.stop && out.mv == 4000, "warm: resumes at 4000 mV below 3940 mV");
}

/* q20c_pol_tighter_of(): a simulated temperature can only stop or lower, never allow more. */
static void test_tighter(int polls)
{
    struct q20c_pol_state st, sim;
    struct q20c_pol_out real, o2, both;
    struct q20c_pol_in in;
    int i, t = 250, ts = 250, bad = 0, used = 0;

    start(&st, 1075, 4350);
    sim = st;
    for (i = 0; i < polls; i++) {
        t += pick(-30, 30);
        ts = pick(0, 9) ? ts + pick(-30, 30) : pick(-200, 800);
        if (t < -100 || t > 650)
            t = 250;
        in = good_in(t, pick(3400, 4400), pick(-300, 1100));
        in.gauge_ok = pick(0, 49) != 0;
        q20c_pol_decide(&in, &st, &real);
        in.temp_dc = ts;
        q20c_pol_decide(&in, &sim, &o2);
        both = real;
        q20c_pol_tighter_of(&both, &o2);
        if ((real.stop || o2.stop) != both.stop)
            bad++;
        if (!both.stop) {
            used++;
            if (both.ma > real.ma || both.ma > o2.ma || both.mv > real.mv || both.mv > o2.mv ||
                both.ma != q20c_pol_ibat_ma((u8)both.ibat_code) || both.mv != q20c_pol_vdd_mv((u8)both.vdd_code) ||
                !q20c_pol_write_ok(&st, 0x205, 0x3F, (u8)both.ibat_code) ||
                !q20c_pol_write_ok(&st, 0x220, 0xFF, (u8)both.vdd_code))
                bad++;
        }
    }
    ok(used > 0 && !bad, "simulated temperature: the tighter of the two decisions, never looser than either, always through the gate");
    start(&st, 1075, 4350);
    sim = st;
    in = good_in(300, 3800, 600);
    q20c_pol_decide(&in, &st, &real);
    in.temp_dc = 550;
    q20c_pol_decide(&in, &sim, &o2);
    q20c_pol_tighter_of(&real, &o2);
    ok(real.stop && band_name_is(&sim, "hot"), "simulated 55 C with a real 30 C: stop");
    start(&st, 1075, 4350);
    sim = st;
    in = good_in(300, 3800, 600);
    q20c_pol_decide(&in, &st, &real);
    in.temp_dc = 450;
    q20c_pol_decide(&in, &sim, &o2);
    q20c_pol_tighter_of(&real, &o2);
    ok(!real.stop && real.ma == 425 && real.mv == 4000, "simulated 45 C with a real 30 C: 425 mA / 4000 mV");
    start(&st, 1075, 4350);
    sim = st;
    in = good_in(450, 3800, 400);
    q20c_pol_decide(&in, &st, &real);
    in.temp_dc = 300;
    q20c_pol_decide(&in, &sim, &o2);
    q20c_pol_tighter_of(&real, &o2);
    ok(!real.stop && real.ma == 425 && real.mv == 4000, "simulated 30 C with a real 45 C: still 425 mA / 4000 mV");
}

/* Made-up polls: random inputs, failures and ceilings, against the properties of the mode. */
static void test_random(int polls)
{
    struct q20c_pol_state st;
    struct q20c_pol_out out;
    struct q20c_pol_in in;
    int i, ceil_ma = 1075, ceil_mv = 4350, t = 250;
    int bad_limit = 0, bad_inputs = 0, bad_gate = 0, bad_temp = 0, bad_live = 0, runs = 0, stops = 0;

    start(&st, ceil_ma, ceil_mv);
    for (i = 0; i < polls; i++) {
        int raw;

        if (i % 5000 == 0) {
            ceil_ma = pick(0, 1400);
            ceil_mv = pick(3200, 4500);
            start(&st, ceil_ma < 225 ? 225 : ceil_ma, ceil_mv < 3240 ? 3240 : ceil_mv);
            ceil_ma = st.ceil_ma;
            ceil_mv = st.ceil_mv;
        }
        t += pick(-30, 30);             /* accepted readings move by 3 C at most */
        if (t < -200 || t > 700)
            t = pick(0, 500);
        memset(&in, 0, sizeof(in));
        in.regs_ok = pick(0, 99) != 0;
        in.rt_ok = pick(0, 99) != 0;
        in.temp_ok = pick(0, 49) != 0;
        in.temp_dc = t;
        in.gauge_ok = pick(0, 49) != 0;
        in.vcell_mv = pick(3300, 4450);
        in.avg_ma = pick(-500, 1200);
        in.online = pick(0, 9) != 0;
        in.id_ok = pick(0, 99) != 0;
        in.soc_hot = pick(0, 199) == 0;
        in.chgfail = pick(0, 199) == 0;
        q20c_pol_decide(&in, &st, &out);
        raw = q20c_pol_band_raw(t);
        if (out.stop) {
            stops++;
            continue;
        }
        runs++;
        if (out.ma > ceil_ma || out.mv > ceil_mv || out.ma > Q20CP_TAB_IBAT_MA || out.mv > Q20CP_TAB_VDD_MV ||
            out.ma > q20c_pol_bands[raw].ma || out.mv > q20c_pol_bands[raw].mv ||
            out.ma != q20c_pol_ibat_ma((u8)out.ibat_code) || out.mv != q20c_pol_vdd_mv((u8)out.vdd_code))
            bad_limit++;
        if (!in.regs_ok || !in.rt_ok || !in.temp_ok || !in.gauge_ok || !in.id_ok || in.soc_hot || in.chgfail ||
            in.vcell_mv > 4360 || st.hv_latch || in.vcell_mv >= out.mv + Q20CP_OVER_MV)
            bad_inputs++;
        if (!q20c_pol_write_ok(&st, 0x205, 0x3F, (u8)out.ibat_code) ||
            !q20c_pol_write_ok(&st, 0x220, 0xFF, (u8)out.vdd_code))
            bad_gate++;
        if (t < 60 || t >= 530)
            bad_temp++;
    }
    /* liveness: everything fine, a cell that wants charge, 6-53 C, a usable ceiling */
    for (i = 0; i < polls / 10; i++) {
        int tt = pick(60 + 30, 530 - 30 - 1);

        start(&st, pick(225, 1075), pick(3800, 4350));
        in = good_in(tt, 3600, 900);
        q20c_pol_decide(&in, &st, &out);
        if (out.stop)
            bad_live++;
    }
    ok(runs > polls / 20 && stops > polls / 20, "random polls: both charging and stops occur");
    ok(!bad_limit, "random polls: never above the ceiling, the table or the band of the temperature");
    ok(!bad_inputs, "random polls: charging only when every read worked and every guard passed");
    ok(!bad_gate, "random polls: every value asked for passes the gate");
    ok(!bad_temp, "random polls: charging only between 6 and 53 C");
    ok(!bad_live, "random polls: charging is allowed at 9-50 C when all is well");
    if (bad_limit + bad_inputs + bad_gate + bad_temp + bad_live)
        printf("     counts: limit %d inputs %d gate %d temp %d live %d (runs %d stops %d)\n",
               bad_limit, bad_inputs, bad_gate, bad_temp, bad_live, runs, stops);
}

int main(int argc, char **argv)
{
    verbose = getenv("CHG_POLICY_VERBOSE") != NULL;
    rng_state = (uint32_t)tab(argc, argv, "seed") | 1u;
    test_table(argc, argv);
    test_encoding();
    test_init();
    test_gate();
    test_walk();
    test_bands();
    test_failsafe();
    test_eoc();
    test_tighter(tab(argc, argv, "polls") / 3);
    test_random(tab(argc, argv, "polls"));
    printf("SUMMARY %d %d\n", count, failed);
    return failed ? 1 : 0;
}
