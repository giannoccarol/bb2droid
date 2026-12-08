#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
# Copyright The bb2droid Authors
"""Host check of the TSENS calibration code of the heat protection (CONFIG_Q20_BATT, patch 0085).

    tsens-cal-test.py            run every item; exit status 1 if one fails
    tsens-cal-test.py -v         also print the items that pass

arch/arm/mach-msm/board-q20-tsens-cal.c (taken from the patch series, see series_files.py) is
compiled as it is with the host's cc against three stand-in kernel headers and run on test
values.  Nothing here touches or describes a device; every byte and code below is made up.

  1. Arithmetic  q20_tsens_mdeg_from() is 30 C + (code - cal) * 0.910 C (msm8960_tsens.c with the
                 slope and factor of board-8960.c), and q20_tsens_code_for() gives the lowest code
                 that reads a temperature or more, for every byte and temperature tried.
  2. Check       named cases (a byte not blown, 0xFF, a threshold out of reach, a sensor out of
                 range, sensors that disagree, a battery far away, no valid sensor) give the
                 verdict board-q20-tsens-cal.h describes, and random cases agree with an
                 independent model written here.
  3. Thresholds  the SoC thresholds of board-q20-batt.c are what docs/hardware/thermal.md says,
                 every one is reachable below code 255 for the calibration bytes the check
                 accepts, and the threshold the check is given is the highest one the policy
                 acts on (emergency).
  4. Source      board-q20-batt.c checks the bytes of both sources before the policy uses them,
                 converts through this file, and only reads QFPROM: no write call in the
                 function that maps it, no register access at all in board-q20-tsens-cal.c.
"""
import os
import random
import re
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
WORK = os.path.join(HERE, 'out', 'work', 'tsens-cal-test')
VERBOSE = '-v' in sys.argv[1:]

sys.dont_write_bytecode = True
sys.path.insert(0, HERE)
from series_files import extract        # noqa: E402

KSRC = extract(['arch/arm/mach-msm/board-q20-tsens-cal.c',
                'arch/arm/mach-msm/board-q20-tsens-cal.h',
                'arch/arm/mach-msm/board-q20-batt.c'], os.path.join(WORK, 'kernel'))
MSM = os.path.join(KSRC, 'arch', 'arm', 'mach-msm')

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


# ---------------------------------------------------------------- the model (independent of the C file)

SLOPE = 910
CAL_MDEG = 30000
CODE_MIN, CODE_MAX = 1, 254
NO_REF = None
PLAUS = (-30000, 125000)
SPREAD = 25000
REF_BELOW, REF_ABOVE = 15000, 75000
VERDICTS = ['ok', 'unchecked', 'byte', 'top', 'range', 'spread', 'battery']


def m_mdeg(ref_code, ref_mdeg, code):
    return ref_mdeg + (code - ref_code) * SLOPE


def m_code_for(ref_code, ref_mdeg, mdeg):
    c = ref_code - 300
    while m_mdeg(ref_code, ref_mdeg, c) < mdeg:
        c += 1
    return c


def m_check(cal, code, valid, ref, top):
    for i, b in enumerate(cal):
        if not CODE_MIN <= b <= CODE_MAX:
            return -1, 'byte', i
        if m_code_for(b, CAL_MDEG, top) > CODE_MAX:
            return -1, 'top', i
    temps = [(m_mdeg(cal[i], CAL_MDEG, code[i]), i) for i in range(len(cal)) if valid[i]]
    for t, i in temps:
        if not PLAUS[0] <= t <= PLAUS[1]:
            return -1, 'range', i
    if not temps:
        return 0, 'unchecked', -1
    lo, hi = min(t for t, _ in temps), max(t for t, _ in temps)
    hot = [i for t, i in temps if t == hi][0]
    if hi - lo > SPREAD:
        return -1, 'spread', hot
    if ref is not None and (hi < ref - REF_BELOW or hi > ref + REF_ABOVE):
        return -1, 'battery', hot
    return 0, 'ok', -1


# ---------------------------------------------------------------- the C file, built for the computer

SHIM = {
    'linux/kernel.h': '#include <limits.h>\n#include <stddef.h>\n',
    'linux/types.h': '#include <stdbool.h>\n#include <stdint.h>\n',
    'linux/errno.h': '#define EINVAL 22\n',
}
DRIVER = r'''
#include <stdio.h>
#include <string.h>
#include "board-q20-tsens-cal.h"

/* One command per line:
 *   m <ref_code> <ref_mdeg> <code>           -> q20_tsens_mdeg_from
 *   c <ref_code> <ref_mdeg> <mdeg>           -> q20_tsens_code_for
 *   k <cal x5> <code x5> <valid x5> <ref|n> <top>  -> q20_tsens_cal_check
 */
int main(void)
{
    char op[4];

    while (scanf("%3s", op) == 1) {
        if (!strcmp(op, "m") || !strcmp(op, "c")) {
            int a, b, c;

            if (scanf("%d %d %d", &a, &b, &c) != 3)
                return 2;
            printf("%d\n", op[0] == 'm' ? q20_tsens_mdeg_from(a, b, c) : q20_tsens_code_for(a, b, c));
        } else if (!strcmp(op, "k")) {
            int cal[Q20_TSENS_N], code[Q20_TSENS_N], v, i, top, ref, rc;
            bool valid[Q20_TSENS_N];
            char refs[16];
            struct q20_tsens_check res;

            for (i = 0; i < Q20_TSENS_N; i++)
                if (scanf("%d", &cal[i]) != 1)
                    return 2;
            for (i = 0; i < Q20_TSENS_N; i++)
                if (scanf("%d", &code[i]) != 1)
                    return 2;
            for (i = 0; i < Q20_TSENS_N; i++) {
                if (scanf("%d", &v) != 1)
                    return 2;
                valid[i] = v;
            }
            if (scanf("%15s %d", refs, &top) != 2)
                return 2;
            ref = !strcmp(refs, "n") ? Q20_TSENS_NO_REF : atoi_ref(refs);
            rc = q20_tsens_cal_check(cal, code, valid, Q20_TSENS_N, ref, top, &res);
            printf("%d %s %d %d %d %d\n", rc, q20_tsens_verdict_name(res.verdict), res.sensor,
                   res.value, res.min_mdeg, res.max_mdeg);
        } else {
            return 2;
        }
        fflush(stdout);
    }
    return 0;
}
'''


def build():
    shim = os.path.join(WORK, 'shim')
    for name, text in SHIM.items():
        path = os.path.join(shim, name)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, 'w') as f:
            f.write(text)
    drv = os.path.join(WORK, 'driver.c')
    with open(drv, 'w') as f:
        f.write('#include <stdlib.h>\nstatic int atoi_ref(const char *s) { return atoi(s); }\n' + DRIVER)
    exe = os.path.join(WORK, 'tsens-cal')
    cc = os.environ.get('CC', 'cc')
    cmd = [cc, '-std=gnu99', '-O1', '-Wall', '-Wextra', '-Werror', '-I', shim, '-I', MSM, '-o', exe,
           drv, os.path.join(MSM, 'board-q20-tsens-cal.c')]
    r = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, universal_newlines=True)
    if r.returncode:
        print(r.stdout)
        raise SystemExit('FAIL board-q20-tsens-cal.c does not build for the computer with ' + cc)
    return exe


class Runner:
    def __init__(self, exe):
        self.lines = []
        self.exe = exe

    def run(self, cmds):
        r = subprocess.run([self.exe], input='\n'.join(cmds) + '\n', stdout=subprocess.PIPE,
                           universal_newlines=True, check=True)
        return r.stdout.splitlines()


def kcmd(cal, code, valid, ref, top):
    return 'k %s %s %s %s %d' % (' '.join(map(str, cal)), ' '.join(map(str, code)),
                                 ' '.join('1' if v else '0' for v in valid),
                                 'n' if ref is None else str(ref), top)


def main():
    exe = build()
    run = Runner(exe).run
    rnd = random.Random(20261208)

    # 1. Arithmetic
    cmds, want = [], []
    for cal in (1, 40, 97, 128, 200, 254):
        for code in (1, cal - 1, cal, cal + 1, 254):
            cmds.append('m %d %d %d' % (cal, CAL_MDEG, code))
            want.append(m_mdeg(cal, CAL_MDEG, code))
        for t in (-30000, -1, 0, 29999, 30000, 30001, 30910, 75000, 100000, 110000, 125000):
            cmds.append('c %d %d %d' % (cal, CAL_MDEG, t))
            want.append(m_code_for(cal, CAL_MDEG, t))
    for boot in (60, 150, 199, 200):
        cmds.append('c %d 40000 90000' % boot)
        want.append(m_code_for(boot, 40000, 90000))
    got = [int(x) for x in run(cmds)]
    ok(got == want, 'arithmetic: %d conversions agree with 30 C + (code - cal) * 0.910 C and the lowest-code rule'
       % len(cmds))
    ok(m_mdeg(100, CAL_MDEG, 100) == 30000 and m_mdeg(100, CAL_MDEG, 111) == 40010,
       'arithmetic: the model itself (code 100 of byte 100 is 30 C, 11 codes are 10.01 C)')

    # 2. Check: named cases
    top = 110000
    named = [
        ('typical bytes, sensors 39-43 C', [100] * 5, [110, 111, 112, 109, 113], [1] * 5, None, 0, 'ok'),
        ('byte not blown', [100, 0, 100, 100, 100], [110] * 5, [1] * 5, None, -1, 'byte'),
        ('byte 0xFF', [100, 100, 100, 100, 255], [110] * 5, [1] * 5, None, -1, 'byte'),
        ('emergency threshold out of reach (byte 180 needs code 268)', [180] * 5, [180] * 5, [1] * 5, None, -1, 'top'),
        ('a sensor at -97 C', [150] * 5, [10, 150, 150, 150, 150], [1] * 5, None, -1, 'range'),
        ('a sensor at 130 C', [100] * 5, [100, 100, 100, 100, 211], [1] * 5, None, -1, 'range'),
        ('sensors 27 C apart', [100] * 5, [100, 100, 100, 100, 130], [1] * 5, None, -1, 'spread'),
        ('an invalid sensor far away is not counted', [100] * 5, [100, 100, 100, 100, 30], [1, 1, 1, 1, 0], None, 0, 'ok'),
        ('hottest sensor 20 C below the battery', [140] * 5, [134] * 5, [1] * 5, 45000, -1, 'battery'),
        ('hottest sensor 80 C above the battery', [100] * 5, [194] * 5, [1] * 5, 33000, -1, 'battery'),
        ('hottest sensor 30 C above the battery', [100] * 5, [127] * 5, [1] * 5, 25000, 0, 'ok'),
        ('no valid sensor', [100] * 5, [0] * 5, [0] * 5, 25000, 0, 'unchecked'),
    ]
    out = run([kcmd(c, k, v, r, top) for _n, c, k, v, r, _rc, _vd in named])
    for (name, c, k, v, r, rc, vd), line in zip(named, out):
        f = line.split()
        ok(int(f[0]) == (0 if rc == 0 else -22) and f[1] == vd and m_check(c, k, v, r, top)[1] == vd,
           'check: %s -> %s (C: %s)' % (name, vd, line))

    # 2. Check: random cases against the model
    cases = []
    for _ in range(3000):
        base = rnd.randint(40, 170)
        cal = [base + rnd.randint(-8, 8) for _ in range(5)]
        if rnd.random() < 0.05:
            cal[rnd.randrange(5)] = rnd.choice((0, 255, rnd.randint(1, 254)))
        lvl = rnd.randint(-40, 150)
        code = [min(255, max(0, c + (lvl * 1000 - CAL_MDEG) // SLOPE + rnd.randint(-15, 15))) for c in cal]
        valid = [rnd.random() > 0.1 for _ in range(5)] if rnd.random() > 0.03 else [False] * 5
        ref = None if rnd.random() < 0.3 else rnd.randint(-20, 70) * 1000
        t = rnd.choice((100000, 110000, 120000))
        cases.append((cal, code, valid, ref, t))
    out = run([kcmd(*c) for c in cases])
    bad = []
    seen = set()
    for c, line in zip(cases, out):
        f = line.split()
        rc, vd, sensor = m_check(*c)
        seen.add(vd)
        if int(f[0]) != (0 if rc == 0 else -22) or f[1] != vd or int(f[2]) != sensor:
            bad.append('%r -> C %s, model %s %s %d' % (c, line, rc, vd, sensor))
    ok(not bad, 'check: %d random cases agree with the model%s' % (len(cases), ('; first: ' + bad[0]) if bad else ''))
    ok(seen == set(VERDICTS), 'check: the random cases reach every verdict (%s)' % ', '.join(sorted(seen)))

    # 3. Thresholds of board-q20-batt.c
    with open(os.path.join(MSM, 'board-q20-batt.c')) as f:
        batt = f.read()
    m = re.search(r'q20t_soc_thr\[Q20T_NLVL\]\s*=\s*\{([^}]*)\}', batt)
    soc = [int(x) for x in m.group(1).split(',')] if m else []
    ok(soc == [0, 75000, 85000, 100000, 110000], 'thresholds: SoC warm 75, hot 85, critical 100, emergency 110 C (%r)' % soc)
    m = re.search(r'#define Q20T_EST_MARGIN\s+(\d+)', batt)
    ok(m and int(m.group(1)) == 10000, 'thresholds: the estimate applies them 10 C lower')
    reach = [b for b in range(1, 255) if m_check([b] * 5, [b] * 5, [1] * 5, None, 110000)[0] == 0]
    ok(reach and all(m_code_for(b, CAL_MDEG, t) <= CODE_MAX for b in reach for t in soc[1:]),
       'thresholds: every SoC threshold is reachable below code 255 for every byte the check accepts (bytes %d..%d)'
       % (reach[0], reach[-1]))
    ok(all(m_mdeg(b, CAL_MDEG, m_code_for(b, CAL_MDEG, t)) >= t > m_mdeg(b, CAL_MDEG, m_code_for(b, CAL_MDEG, t) - 1)
           for b in reach for t in soc[1:]),
       'thresholds: the code a threshold needs is the first one at or above it (no level entered early or late)')
    calls = re.findall(r'q20_tsens_cal_check\(([^;]*)\);', batt)
    ok(len(calls) >= 1 and all('q20t_soc_thr[Q20T_LVL_EMERG]' in c for c in calls),
       'thresholds: every check is given the emergency threshold (%d calls)' % len(calls))

    # 4. Source
    init = re.search(r'static void __init q20t_init\(void\)\n\{(.*?)\n\}\n', batt, re.S)
    body = init.group(1) if init else ''
    i_check = body.find('q20_tsens_cal_check(')
    i_pick = body.find('q20t_fuse_pick(')
    i_cmd = body.find('memcpy(q20t.cal, q20t_cmd_cal')
    i_read2 = body.rfind('q20t_read();')
    ok(init and 0 <= i_pick < i_check and 0 <= i_cmd < i_check and i_check < i_read2,
       'source: q20t_init takes the bytes from q20_tsens_cal= or the fuses, checks them, and only then converts')
    ok('Q20T_CAL_NONE;' in body[i_check:i_read2] and 'rej_src = q20t.cal_src' in body[i_check:i_read2],
       'source: refused bytes fall back to the estimate and are kept')
    c2m = re.search(r'static int q20t_code_to_mdeg\(int i, int code\)\n\{(.*?)\n\}', batt, re.S)
    ok(c2m and c2m.group(1).count('q20_tsens_mdeg_from(') == 2 and '910' not in c2m.group(1),
       'source: q20t_code_to_mdeg converts through board-q20-tsens-cal.c, for the estimate as well')
    fr = re.search(r'static noinline int q20t_fuse_read\(([^)]*)\)\n\{(.*?)\n\}', batt, re.S)
    frb = fr.group(2) if fr else ''
    ok(fr and 'readb_relaxed' in frb and not re.search(r'write|__raw_|memcpy_toio|memset_io', frb),
       'source: q20t_fuse_read only reads (readb_relaxed, no write call)')
    ok(len(re.findall(r'\bQ20T_QFPROM_PHYS\b', batt)) == 2,
       'source: QFPROM is mapped in one place (q20t_fuse_read)')
    with open(os.path.join(MSM, 'board-q20-tsens-cal.c')) as f:
        cal_src = f.read()
    code_only = re.sub(r'/\*.*?\*/', '', cal_src, flags=re.S)
    ok(not re.search(r'\b(readl|readb|writel|writeb|ioremap|__raw_\w+|msm_ssbi_\w+)\b', code_only),
       'source: board-q20-tsens-cal.c has no register access')

    if fails:
        print('TSENS-CAL-TEST pass=%d fail=%d' % (count - len(fails), len(fails)))
        return 1
    print('TSENS-CAL-TEST pass=%d fail=0' % count)
    return 0


if __name__ == '__main__':
    sys.exit(main())
