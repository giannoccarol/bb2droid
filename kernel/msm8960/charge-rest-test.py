#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
# Copyright The bb2droid Authors
"""Host check of the charge supervisor's rest after an end of charge (patch 0152 of the series).

    charge-rest-test.py            run every item; exit status 1 if one fails
    charge-rest-test.py -v         also print the items that pass

Why: on a phone (2026-12-10) the supervisor of q20_charge=on started a charge on a full battery
about every 40 s: 10 starts and 10 ends of charge in 405 s. Its start threshold, the cell below
VDD_MAX - 60 mV, holds again two polls after every end of charge, because a full cell rests
below 4290 mV. BB10 restarts a charge only when a source appears or on VBATDET_LOW, so the
threshold now counts once per source, and VBATDET_LOW restarts a rested charge no sooner than 30
minutes after its end (the header says how, and that the 30 minutes are the fork's own guard).

The header with the decision, arch/arm/mach-msm/include/mach/q20_charge_rest.h (taken from the
patch series, see series_files.py), is compiled as it is with the host's cc
(charge-rest-test.c) and run against:

  1. Cases    the thresholds of a new source and of the rest, two polls in a row, a stop condition,
              where the rest begins and ends
  2. Battery  a full cell that relaxes after each end of charge, with the phone's numbers: about
              10 starts in 40 polls without the rest, one with it, one in 24 hours; a cell that
              sinks under 4280 mV an hour later is charged again, as BB10 would; one that is
              really drained (4210 mV) at once; one that rests just under 4280 mV gets at most
              two top-ups an hour
  3. Random   made-up polls: never a start under a stop condition or on one poll alone; resting,
              never on the VDD_MAX - 60 mV threshold, never in the 4000 mV row and never on
              VBATDET_LOW within 30 minutes; not resting, exactly the condition of patches 0144
              and 0146
  4. Source   board-q20-batt.c takes every start while idle from q20k_idle_poll(), begins the
              rest at the three ends of a charge (end of charge, CHGDONE, the 4000 mV stop) and
              nowhere else, ends it when USB is removed, and ties the header's 4280 mV to the
              VBATDET code a stop writes

What it cannot show: how this phone's cell relaxes, whether the PM8922's VBATDET_LOW status bit
behaves as BB10 relies on, or anything else about the phone. The cell of item 2 is arithmetic.
"""
import os
import re
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
WORK = os.path.join(HERE, 'out', 'work', 'charge-rest-test')
VERBOSE = '-v' in sys.argv[1:]

sys.dont_write_bytecode = True
sys.path.insert(0, HERE)
from series_files import extract        # noqa: E402

HEADER = 'arch/arm/mach-msm/include/mach/q20_charge_rest.h'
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


def run_harness():
    os.makedirs(WORK, exist_ok=True)
    exe = os.path.join(WORK, 'charge-rest-test')
    subprocess.check_call(['cc', '-std=c11', '-O1', '-Wall', '-Wextra', '-Werror', '-Wno-unused-function',
                           '-I', os.path.join(KSRC, 'arch/arm/mach-msm/include'), '-o', exe,
                           os.path.join(HERE, 'charge-rest-test.c')], cwd=HERE)
    env = dict(os.environ)
    if VERBOSE:
        env['CHARGE_REST_VERBOSE'] = '1'
    res = subprocess.run([exe, 'seed=20261210', 'polls=300000'], capture_output=True, text=True, env=env)
    lines = res.stdout.splitlines()
    for line in lines:
        if line.startswith('FAIL') or (VERBOSE and line.startswith('ok')):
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
    ok(res.returncode == (1 if bad else 0) and n >= 30, 'the harness ran %d items, %d failed' % (n, bad))


def body(src, name):
    """Text of the C function name (from its first line to the closing brace at column 0)."""
    m = re.search(r'(?ms)^[^\n;]*\b%s\([^;{]*\)\n\{\n(.*?)^\}' % re.escape(name), src)
    return m.group(1) if m else ''


def source_checks():
    hdr = open(os.path.join(KSRC, HEADER), encoding='utf-8').read()
    drv = open(os.path.join(KSRC, DRIVER), encoding='utf-8').read()
    ok(not re.search(r'(?m)^#\s*include', hdr), 'the header includes nothing (plain arithmetic, the same text on the host)')
    ok(drv.count('#include <mach/q20_charge_rest.h>') == 1, 'board-q20-batt.c includes the header once')
    step = body(drv, 'q20_charge_step')
    ok(bool(step), 'q20_charge_step() found in board-q20-batt.c')
    ok(step.count('q20k_idle_poll(') == 1 and re.search(
        r'q20k_idle_poll\(&q20k\.idle, stop != NULL, vcell, bd->mv, Q20P_VBATDET_LOW\(&q20p\),\s*'
        r'rested \? jiffies_to_msecs\(jiffies - q20k\.ended_at\) / 1000 : 0\);', step) is not None,
       'q20_charge_step: one q20k_idle_poll() call, with the stop condition, the cell, the row\'s VDD_MAX, VBATDET_LOW '
       'and the seconds since the end of charge')
    ok(step.count('q20k_start(') == 1 and re.search(r'if \(why != Q20K_START_NONE\) \{.*?q20k_start\(st, bd->ibat\);', step, re.S) is not None,
       'q20_charge_step: the only start is the one q20k_idle_poll() allows')
    ok('bd->mv - 60' not in step and 'start_count' not in step,
       'q20_charge_step: the old threshold and its counter are gone from the driver (they are in the header)')
    ends = re.findall(r'q20k_ended\(\);\s*q20k_stop\("([^"]*)"', step)
    ok(len(ends) == 3 and step.count('q20k_ended()') == 3 and any('CHGDONE' in e for e in ends)
       and any(e.startswith('end of charge') for e in ends) and any('4000 mV' in e for e in ends),
       'q20_charge_step: the rest begins at the end of charge, CHGDONE and the 4000 mV stop, and nowhere else (%d places)'
       % step.count('q20k_ended()'))
    ok(drv.count('q20k_ended()') == 3 and drv.count('q20k_idle_ended(') == 1,
       'board-q20-batt.c: q20k_idle_ended() is called from q20k_ended() alone')
    ok(re.search(r'if \(!usb\) \{\s*q20k\.timeout = false;\s*q20k_idle_usb_gone\(&q20k\.idle\);\s*\}', step) is not None
       and drv.count('q20k_idle_usb_gone(') == 1, 'q20_charge_step: USB removed ends the rest, and nothing else does')
    ok('BUILD_BUG_ON(3240 + 20 * Q20K_VBATDET_4280 != Q20K_VBATDET_STOP_MV);' in drv,
       'the header\'s 4280 mV is tied to the VBATDET code a stop writes (BUILD_BUG_ON)')
    stop = body(drv, 'q20k_stop')
    ok('q20k_wr(Q20K_VBATDET, Q20K_VBATDET_MASK, Q20K_VBATDET_4280)' in stop and 'q20k.idle.start_count = 0;' in stop
       and 'rest' not in stop, 'q20k_stop: writes VBATDET 4280 mV as before and does not touch the rest')
    wr = body(drv, 'q20k_wr')
    ok(wr.count('msm_ssbi_write(') == 1 and 'rest' not in wr, 'q20k_wr: the write gate is as it was (the rest writes nothing)')


def main():
    run_harness()
    source_checks()
    print('charge-rest-test: %d items, %d failed' % (count, len(fails)))
    return 1 if fails else 0


if __name__ == '__main__':
    sys.exit(main())
