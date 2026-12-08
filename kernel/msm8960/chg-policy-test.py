#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
# Copyright The bb2droid Authors
"""Host check of the charge control q20_chg=limit (patch 0085 of the series).

    chg-policy-test.py            run every item; exit status 1 if one fails
    chg-policy-test.py -v         also print the items that pass

The header with the decisions, arch/arm/mach-msm/include/mach/q20_chg_policy.h (taken from the
patch series, see series_files.py), is compiled as it is with the host's cc
(chg-policy-test.c) and run against:

  1. Table    its constants and temperature bands equal devices/classic/hardware/charge-limits.tsv
  2. Codes    the IBAT_MAX and VDD_MAX encodings of pm8921-charger.c, rounded down
  3. Ceiling  the ceiling is what BB10 left, never above 1075 mA / 4350 mV; the start is refused when
              VDD_SAFE or IBAT_SAFE read above the stock values
  4. Gate     only IBAT_MAX and VDD_MAX, only at or below the ceiling; the VDD_MAX walk in 20 mV
              steps never passes the ceiling and ends at its target
  5. Bands    where the bands change when warming and cooling (hysteresis toward the safe side)
  6. Stops    every failed read, a hot SoC, CHGFAIL, a foreign battery and a cell above 4360 mV stop
              charging; end of charge and resume
  7. Random   made-up polls: charging is never allowed above the ceiling, the table or the band of
              the temperature, never outside 6-53 C, never after a failed read; with a simulated
              temperature (patch 0087) the result is never looser than the real decision
  8. Source   board-q20-batt.c uses the header for limit, routes its writes through the gate, keeps
              q20_chg=leave the default, never clears a stop it did not set or a chg=stop, and
              combines a simulated temperature with q20c_pol_tighter_of() only

What it cannot show: that the registers behave on the PM8922 as pm8921-charger.c says, that the
thermistor reading is right, or anything else about the phone.
"""
import os
import re
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
LIMITS = os.path.join(ROOT, 'devices', 'classic', 'hardware', 'charge-limits.tsv')
WORK = os.path.join(HERE, 'out', 'work', 'chg-policy-test')
VERBOSE = '-v' in sys.argv[1:]

sys.dont_write_bytecode = True
sys.path.insert(0, HERE)
from series_files import extract        # noqa: E402

HEADER = 'arch/arm/mach-msm/include/mach/q20_chg_policy.h'
DRIVER = 'arch/arm/mach-msm/board-q20-batt.c'
KSRC = extract([HEADER, DRIVER], os.path.join(WORK, 'kernel'))

fails = []
count = 0


def ok(cond, what):
    global count
    count += 1
    if not cond:
        fails.append(what)
        print('FAIL', what)
    elif VERBOSE:
        print('ok  ', what)


def limits():
    """field -> value of the rows of charge-limits.tsv whose value is a whole number."""
    out = {}
    with open(LIMITS, encoding='utf-8') as f:
        for line in f:
            if line.startswith('#') or not line.strip():
                continue
            cols = line.rstrip('\n').split('\t')
            if len(cols) >= 3 and re.fullmatch(r'-?\d+', cols[2]):
                out[cols[1]] = int(cols[2])
    return out


def run_harness():
    os.makedirs(WORK, exist_ok=True)
    exe = os.path.join(WORK, 'chg-policy-test')
    subprocess.check_call(['cc', '-std=c11', '-O1', '-Wall', '-Wextra', '-Werror', '-Wno-unused-function',
                           '-I', os.path.join(KSRC, 'arch/arm/mach-msm/include'), '-o', exe,
                           os.path.join(HERE, 'chg-policy-test.c')], cwd=HERE)
    tab = limits()
    names = ['max_bat_chg_current', 'max_voltage', 'safe_current_ma', 'hysteresis_temp', 'resume_voltage_delta',
             'VDD_MAX_INCREASE_MV', 'btc_override_cold_degc', 'btc_override_hot_degc', 'cool_temp', 'warm_temp',
             'cool_bat_chg_current', 'cool_bat_voltage', 'warm_bat_chg_current', 'warm_bat_voltage']
    missing = [n for n in names if n not in tab]
    ok(not missing, 'charge-limits.tsv has every limit the test compares (missing: %s)' % (', '.join(missing) or 'none'))
    if missing:
        return
    args = [exe, 'seed=20261208', 'polls=300000'] + ['%s=%d' % (n, tab[n]) for n in names]
    env = dict(os.environ)
    if VERBOSE:
        env['CHG_POLICY_VERBOSE'] = '1'
    res = subprocess.run(args, capture_output=True, text=True, env=env)
    lines = res.stdout.splitlines()
    for line in lines:
        if line.startswith('FAIL') or (VERBOSE and line.startswith('ok')) or line.startswith('     '):
            print(line)
    summary = [x for x in lines if x.startswith('SUMMARY ')]
    if not summary:
        ok(False, 'the harness ran to its end (exit %d): %s' % (res.returncode, res.stderr.strip()[-200:]))
        return
    n, bad = (int(x) for x in summary[-1].split()[1:3])
    global count
    count += n - bad
    if bad:
        fails.extend(['harness item'] * bad)
    ok(res.returncode == (1 if bad else 0) and n > 50, 'the harness ran %d items, %d failed' % (n, bad))


def body(src, name):
    """Text of the C function name (from its first line to the closing brace at column 0)."""
    m = re.search(r'(?ms)^[^\n;]*\b%s\([^;{]*\)\n\{\n(.*?)^\}' % re.escape(name), src)
    return m.group(1) if m else ''


def source_checks():
    hdr = open(os.path.join(KSRC, HEADER), encoding='utf-8').read()
    drv = open(os.path.join(KSRC, DRIVER), encoding='utf-8').read()
    ok(not re.search(r'(?m)^#\s*include', hdr), 'the header includes nothing (plain arithmetic, the same text on the host)')
    ok('#include <mach/q20_chg_policy.h>' in drv, 'board-q20-batt.c includes the header')
    ok(re.search(r'(?m)^static int q20c_mode = Q20C_LEAVE;$', drv) is not None, 'q20_chg=leave is the default')
    ok(re.search(r'q20c_names\[\] = \{ "leave", "guard", "stock", "limit" \}', drv) is not None,
       'q20_chg knows leave, guard, stock and limit, in the order of the enum')
    mw = body(drv, 'q20c_masked_write')
    ok(re.search(r'q20c_mode == Q20C_LIMIT && !q20c\.refused\) \{\s*if \(!\(reg == Q20B_CHG_CNTRL && mask == Q20C_DIS\) &&\s*'
                 r'!q20c_pol_write_ok\(&q20l, reg, mask, val\)\)', mw) is not None,
       'q20c_masked_write: in limit only CHG_CNTRL bit 1 and what q20c_pol_write_ok() allows')
    ok(mw.count('q20b_pm_wr(') == 1, 'q20c_masked_write: one register write, after the gate')
    st = body(drv, 'q20c_limit_step')
    writes = re.findall(r'q20c_masked_write\(([^,]+),', st)
    ok(writes == ['Q20B_CHG_IBAT_MAX'] and 'q20c_vdd_walk(out.vdd_code)' in st and 'q20b_pm_wr' not in st,
       'q20c_limit_step: writes IBAT_MAX and walks VDD_MAX through the gate, nothing else')
    ok(st.find('if (out.stop)') < st.find('q20c_masked_write') < st.find('q20c_start('),
       'q20c_limit_step: a stop is acted on first, and charging is allowed only after the limits are set')
    walk = body(drv, 'q20c_vdd_walk')
    ok('q20c_pol_vdd_next(&q20l, cur, target)' in walk and 'q20c_masked_write(Q20B_CHG_VDD_MAX, 0xFF, next)' in walk
       and 'q20b_pm_wr' not in walk, 'q20c_vdd_walk: every step from q20c_pol_vdd_next() through q20c_masked_write')
    start = body(drv, 'q20c_start')
    ok(re.search(r'if \(!q20c\.dis_by_us(\s*\|\|[^)]*)?\)\s*return;', start) is not None,
       'q20c_start: never clears a stop this file did not set')
    chk = body(drv, 'q20c_check')
    ok('q20c_pol_init(&q20l, Q20P_R(0x205), Q20P_R(0x220),' in chk and 'Q20C_LIMIT && !q20b_rt' in chk,
       'q20c_check: the ceiling from the registers as found; limit refused without rt')
    ok(re.search(r'if \(!q20c\.dis_by_us \|\| q20c\.held\)\s*return;', start) is not None,
       'q20c_start: never clears a stop after chg=stop')
    ok(re.search(r'#ifdef CONFIG_Q20_CHG_SIM\n\tif \(q20l_sim_on\) \{.*?q20c_pol_decide\(&in, &q20l_sim, &o2\);.*?'
                 r'q20c_pol_tighter_of\(&out, &o2\);.*?#endif', st, re.S) is not None
       and st.count('out = ') == 0 and st.count('out.') == st.count('out.stop') + st.count('out.why') + st.count('out.ibat_code')
       + st.count('out.vdd_code'),
       'q20c_limit_step: a simulated temperature only through q20c_pol_tighter_of(), and nothing else changes the decision')
    pw = body(drv, 'q20b_proc_write')
    ok(re.search(r'"chg_sim=", 8\)\) \{\s*int dc;\s*mutex_lock\(&q20b_lock\);\s*if \(q20c_mode != Q20C_LIMIT \|\| q20c\.refused\) \{', pw)
       is not None and re.search(r'#ifdef CONFIG_Q20_CHG_SIM\n\t\} else if \(!strncmp\(s, "chg_sim="', pw) is not None,
       '/proc/q20_batt: chg_sim= only with CONFIG_Q20_CHG_SIM and only while limit runs')
    step = body(drv, 'q20c_step')
    ok(re.search(r'if \(q20c_mode == Q20C_LIMIT && !q20c\.refused\) \{\s*q20c_limit_step\(\);\s*return;', step) is not None,
       'q20c_step: limit goes through q20c_limit_step(); a refused limit falls back to guard')


def main():
    run_harness()
    source_checks()
    print('chg-policy-test: %d items, %d failed' % (count, len(fails)))
    return 1 if fails else 0


if __name__ == '__main__':
    sys.exit(main())
