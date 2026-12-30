#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
# Copyright The bb2droid Authors
"""Host check of what the charge supervisor writes when a cable comes to a phone started without one.

    charge-source-test.py            run every item; exit status 1 if one fails
    charge-source-test.py -v         also print the items that pass

Why: BB10 raises the charger's voltage limits only when it sees a source. Started without a cable it
hands over VDD_MAX and VDD_SAFE at 3600 mV and the USB input closed, and the supervisor of
q20_charge=on, which wants BB10's limits, stayed off until the next start (a phone, 2026-12-30: the
cable in, "connected", and the battery going down).

The header with the decision and the writes, arch/arm/mach-msm/include/mach/q20_charge_source.h
(taken from the patch series, see series_files.py), is compiled as it is with the host's cc
(charge-source-test.c) and run against:

  1. Phone     that phone's 23 registers: the case is recognized, the writes end at the registers of a
               start with a computer's cable, four registers change, VDD_MAX never passes VDD_SAFE on
               the way and the input opens last, at 500 mA
  2. Failures  each write refused by the chip in turn: an error, and the input stays closed
  3. Others    registers that are neither BB10's nor the chip's own are left alone
  4. Polls     a source on two polls in a row, the battery above the weak threshold, nothing against it
  5. Random    made-up registers, polls and failures
  6. Source    board-q20-batt.c writes the table and its undo and nothing else for this, only while
               waiting, reads the registers again after it, checks them with the limits of every other
               start, and starts no charge there

What it cannot show: whether the PM8922 takes a new VDD_SAFE while Android runs, or anything else
about the phone. The PMIC in the harness is an array.
"""
import os
import re
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
WORK = os.path.join(HERE, 'out', 'work', 'charge-source-test')
VERBOSE = '-v' in sys.argv[1:]

sys.dont_write_bytecode = True
sys.path.insert(0, HERE)
from series_files import extract        # noqa: E402

HEADER = 'arch/arm/mach-msm/include/mach/q20_charge_source.h'
DRIVER = 'arch/arm/mach-msm/board-q20-batt.c'
KSRC = os.environ.get('CHARGE_SOURCE_KSRC') or extract([HEADER, DRIVER], os.path.join(WORK, 'kernel'))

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
    global count
    os.makedirs(WORK, exist_ok=True)
    exe = os.path.join(WORK, 'charge-source-test')
    subprocess.check_call(['cc', '-std=c11', '-O1', '-Wall', '-Wextra', '-Werror', '-Wno-unused-function',
                           '-I', os.path.join(KSRC, 'arch/arm/mach-msm/include'), '-o', exe,
                           os.path.join(HERE, 'charge-source-test.c')], cwd=HERE)
    env = dict(os.environ)
    if VERBOSE:
        env['CHARGE_SOURCE_VERBOSE'] = '1'
    res = subprocess.run([exe, 'seed=20261230', 'polls=300000'], capture_output=True, text=True, env=env)
    lines = res.stdout.splitlines()
    for line in lines:
        if line.startswith('FAIL') or (VERBOSE and line.startswith('ok')):
            print(line)
    summary = [x for x in lines if x.startswith('SUMMARY ')]
    if not summary:
        ok(False, 'the harness ran to its end (exit %d): %s' % (res.returncode, res.stderr.strip()[-200:]))
        return
    n, bad = (int(x) for x in summary[-1].split()[1:3])
    count += n - bad
    fails.extend(['harness item'] * bad)
    ok(res.returncode == (1 if bad else 0) and n >= 25, 'the harness ran %d items, %d failed' % (n, bad))


def body(src, name):
    """Text of the C function name (from its first line to the closing brace at column 0)."""
    m = re.search(r'(?ms)^[^\n;]*\b%s\([^;{]*\)\n\{\n(.*?)^\}' % re.escape(name), src)
    return m.group(1) if m else ''


def source_checks():
    hdr = open(os.path.join(KSRC, HEADER), encoding='utf-8').read()
    drv = open(os.path.join(KSRC, DRIVER), encoding='utf-8').read()
    ok(not re.search(r'(?m)^#\s*include', hdr), 'the header includes nothing (plain arithmetic, the same text on the host)')
    wait = body(drv, 'q20k_wait_step')
    step = body(drv, 'q20_charge_step')
    check = body(drv, 'q20_charge_check')
    gate = body(drv, 'q20k_wr')
    ok(all((wait, step, check, gate)), 'the four functions are found in board-q20-batt.c')
    ok('(q20k.waiting && q20k_src_write_ok(reg, mask, val))' in gate and gate.count('msm_ssbi_write(') == 1
       and drv.count('q20k_src_write_ok(') == 1, 'q20k_wr: the new writes pass the one gate, and only while waiting')
    ok(wait.count('q20k_wr(') == 2 and 'q20k_wr(q20k_src_writes[i].reg, q20k_src_writes[i].mask, q20k_src_writes[i].val)' in wait
       and 'q20k_wr(q20k_src_undo.reg, q20k_src_undo.mask, q20k_src_undo.val)' in wait and 'ssbi' not in wait,
       'q20k_wait_step: writes the table and its undo, nothing else')
    order = [wait.find(x) for x in ('q20k_src_not_waiting(', 'q20k_src_held_off()', 'q20k_src_poll(', 'q20k_src_writes[i].reg',
                                    'q20p_read_regs(', 'q20k_limits_bad(true)', 'q20k_src_undo.reg', 'q20k.waiting = false')]
    ok(-1 not in order and order == sorted(order), 'q20k_wait_step: recognize, hold off, two polls, write, read again, check, undo on an error')
    ok(wait.find('q20k_src_undo.reg') < wait.find('q20k.waiting = false'), 'q20k_wait_step: the undo comes while the gate is open')
    ok('q20k_start(' not in wait and 'Q20K_CHG_EN' not in wait, 'q20k_wait_step: starts no charge')
    ok(re.search(r'if \(q20k\.waiting\) \{\s*q20k_wait_step\(\);\s*goto out;\s*\}', step) is not None
       and step.find('q20k.failed || q20k.manual') < step.find('q20k_wait_step()') < step.find('q20k_idle_poll('),
       'q20_charge_step: waiting comes after "failed" and "stopped by hand" and before anything that charges')
    ok(drv.count('q20k.waiting = true') == 1 and re.search(r'if \(not\) \{.*?return;\s*\}\s*q20k\.waiting = true;', check, re.S) is not None,
       'q20_charge_check: only a start with those registers waits')
    held = body(drv, 'q20k_src_held_off')
    ok(all(x in held for x in ('rt_ok', 'q20g.ok', 'q20a_temp_known()', 'q20a_id_classic()', 'BATT_INSERTED', 'CHGFAIL', '> 4350',
                               '.ibat', 'BATTTEMP_HOT', 'BATTTEMP_COLD', 'Q20T_LVL_HOT')),
       'q20k_src_held_off: status bits, gauge, temperature, identity, battery, failure, cell, row, comparator, SoC')


def main():
    run_harness()
    source_checks()
    print('charge-source-test: %d items, %d failed' % (count, len(fails)))
    return 1 if fails else 0


if __name__ == '__main__':
    sys.exit(main())
