#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
# Copyright The bb2droid Authors
"""Host check of the data formats of the TrustZone watchdog pet driver (CONFIG_Q20_TZ_WDT).

    tz-proto-test.py            run every item; exit status 1 if one fails
    tz-proto-test.py -v         also print the items that pass

The header the kernel uses, arch/arm/mach-msm/include/mach/q20_tz_proto.h (taken from the
patch series, see series_files.py), is compiled as it is with the host's cc
(tz-proto-test.c) and compared with the other two parties of the format: the payload
(bb10/payload) and the loader (bb10/loader).  Only a made-up H and made-up counters are
used.  Nothing here touches or describes a device.

  1. Token    The 36 bytes the kernel hashes = LE32(counter) || H.  Their SHA-256 equals the
              independent hashlib.sha256(struct.pack('<I', counter) + H).  The `tzwdt-state
              export` text made from those tokens is accepted by parse_export() of
              bb10/payload/make-payload.py, and the table of make_tz_table() is byte-identical
              to the table made from independently computed tokens.
  2. Command  The words the kernel writes into the command buffer give the same 0x44 bytes
              as the BB10 service that pets the watchdog, and use the same constants as
              the payload (bb10/payload/payload/payload.h).  +0x18, +0x1C and everything
              after 0x44 are left alone.
  3. Q20Z     The block made by the loader's ow_q20z() (bb10/loader/loader-handoff.h) is read
              back with the same values by the kernel's q20z_parse().  For blocks with one
              byte damaged, with H wiped, or filled with zeros, the kernel's verdict is
              the loader's ow_q20z_valid().
  4. Source   The driver never prints H or a token (arguments of its print calls), and
              does not use scm_call.

The kernel's SHA-256 implementation itself is not run here (the driver checks it at boot
with the "abc" vector and does not pet when that fails).
"""
import hashlib
import os
import random
import re
import struct
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
PAYLOAD = os.path.join(ROOT, 'bb10', 'payload')
LOADER = os.path.join(ROOT, 'bb10', 'loader')
# The loader's header takes its device constants from devices/<DEVICE>/bb10/device-profile.h.
PROFILE = os.path.join(ROOT, 'devices', os.environ.get('DEVICE', 'classic'), 'bb10')
WORK = os.path.join(HERE, 'out', 'work', 'tz-proto-test')
VERBOSE = '-v' in sys.argv[1:]

sys.dont_write_bytecode = True          # bb10/payload is only read; leave no __pycache__ there
sys.path.insert(0, HERE)
sys.path.insert(0, PAYLOAD)
from series_files import extract        # noqa: E402
import importlib.util                   # noqa: E402
_spec = importlib.util.spec_from_file_location('make_payload', os.path.join(PAYLOAD, 'make-payload.py'))
make_payload = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(make_payload)

KSRC = extract(['arch/arm/mach-msm/include/mach/q20_tz_proto.h',
                'arch/arm/mach-msm/board-q20-tzwdt.c',
                'arch/arm/mach-msm/q20-tz-smc.S'], os.path.join(WORK, 'kernel'))
PROTO = os.path.join(KSRC, 'arch/arm/mach-msm/include/mach/q20_tz_proto.h')
DRIVER = os.path.join(KSRC, 'arch/arm/mach-msm/board-q20-tzwdt.c')
SMC = os.path.join(KSRC, 'arch/arm/mach-msm/q20-tz-smc.S')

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


def build():
    os.makedirs(WORK, exist_ok=True)
    exe = os.path.join(WORK, 'tz-proto-test')
    subprocess.check_call(['cc', '-std=c11', '-O1', '-Wall', '-Wextra', '-Wno-unused-function',
                           '-I', LOADER, '-I', PROFILE, '-I', os.path.join(KSRC, 'arch/arm/mach-msm/include'), '-o', exe,
                           os.path.join(HERE, 'tz-proto-test.c')], cwd=HERE)
    return exe


def ask(exe, lines):
    out = subprocess.run([exe], input='\n'.join(lines) + '\n', capture_output=True, text=True, check=True)
    res = out.stdout.splitlines()
    assert len(res) == len(lines), (len(res), len(lines), res[-1:])
    return res


def defines(path, prefix):
    d = {}
    for m in re.finditer(r'^#define\s+(%s\w*)\s+(0x[0-9A-Fa-f]+|\d+)u?\b' % prefix, open(path).read(), re.M):
        d[m.group(1)] = int(m.group(2), 0)
    return d


def main():
    exe = build()
    rnd = random.Random(20261204)
    cases = [(0x000001A4, bytes(range(32))), (0, bytes(32)), (0xFFFFFFFE, bytes([0xFF]) * 32),
             (0x7FFFFFFF, bytes(rnd.getrandbits(8) for _ in range(32))),
             (0x00FF00FF, bytes(rnd.getrandbits(8) for _ in range(32)))]

    # ---- 1. token --------------------------------------------------------------
    for counter, h in cases:
        nums = [(counter + 1 + i) & 0xFFFFFFFF for i in range(24)]
        res = ask(exe, ['token %x %s' % (c, h.hex()) for c in nums])
        ins = [bytes.fromhex(r.split()[1]) for r in res]
        ok(all(len(x) == 36 for x in ins), 'token input is 36 bytes (counter 0x%08x)' % counter)
        ok(all(x == struct.pack('<I', c) + h for x, c in zip(ins, nums)), 'token input = LE32(counter) || H (0x%08x)' % counter)
        kernel = [hashlib.sha256(x).digest() for x in ins]
        indep = [hashlib.sha256(struct.pack('<I', c) + h).digest() for c in nums]
        ok(kernel == indep, '24 tokens equal the independent computation (0x%08x)' % counter)
        if (counter + 24) > 0xFFFFFFFF:
            continue                     # an export text needs consecutive numbers (the loader refuses a wrap-around)
        text = ['tzwdt_export=1', 'bide_pid=420', 'counter=0x%08x' % counter, 'counter_va=0x08052d5c',
                'tzbuf_pa=0x81ed0000', 'tzbuf_check=MATCH', 'timer_found=1', 'timer_period_ns=480000000000',
                'timer_expiry_clock_ns=900000000000', 'h=' + h.hex(), 'tokens=24']
        text += ['token.0x%08x=%s' % (c, t.hex()) for c, t in zip(nums, kernel)]
        text += ['end=1']
        try:
            buf_pa, counter0, tokens, _fields = make_payload.parse_export('\n'.join(text) + '\n')
            ok(buf_pa == 0x81ED0000 and counter0 == nums[0] and tokens == kernel,
               'make-payload.py parse_export() reads the kernel-side tokens unchanged (0x%08x)' % counter)
            t_kernel = make_payload.make_tz_table(buf_pa, counter0, tokens, 123456, (counter, 7))
            t_indep = make_payload.make_tz_table(0x81ED0000, nums[0], indep, 123456, (counter, 7))
            ok(t_kernel == t_indep and len(t_kernel) == make_payload.D['TZ_TAB_BYTES'],
               'make_tz_table() tables are identical: sha256 %s (0x%08x)' % (hashlib.sha256(t_kernel).hexdigest()[:16], counter))
            first = t_kernel[make_payload.D['TZ_TAB_TOKENS']:make_payload.D['TZ_TAB_TOKENS'] + 32]
            ok(first == hashlib.sha256(struct.pack('<I', counter + 1) + h).digest(),
               'first token of the table = the first pet of the kernel (counter + 1) (0x%08x)' % counter)
        except Exception as e:           # Refused and the like
            ok(False, 'make-payload.py refused the export text (0x%08x): %s' % (counter, e))

    # ---- 2. command buffer-------------------------------------------------------
    K = defines(PROTO, 'Q20_TZ_')
    P = defines(os.path.join(PAYLOAD, 'payload', 'payload.h'), 'TZ_')
    for name in ('SCM_LEN', 'SCM_BUF_OFF', 'SCM_RESP_OFF', 'SCM_ID', 'SCM_ARG_LEN', 'BUF_STATUS', 'BUF_VALUE',
                 'BUF_TOKEN', 'BUF_HLEN', 'BUF_BYTES'):
        ok('Q20_TZ_' + name in K and K.get('Q20_TZ_' + name) == P.get('TZ_' + name),
           'constant %s: kernel %s = payload %s' % (name, K.get('Q20_TZ_' + name), P.get('TZ_' + name)))
    ok(K.get('Q20_TZ_TOKEN_BYTES') == P.get('TZ_TOKEN_BYTES') == 32, 'token is 32 bytes')
    pa = 0x81ED0000
    for counter, h in cases[:3]:
        token = hashlib.sha256(struct.pack('<I', (counter + 1) & 0xFFFFFFFF) + h).digest()
        # the buffer as the BB10 service leaves it after a pet; marker bytes behind it
        found = bytearray(b'\xA5' * 0x100)
        found[0:0x20] = struct.pack('<8I', 0xC, 0xC, 1, 0x0003F840, pa + 0x18, 0x2C, 0, 0x81ED0114)
        res = ask(exe, ['cmd %x %s %s' % (pa, token.hex(), bytes(found).hex())])[0].split()
        got = bytes.fromhex(res[1])
        want = bytearray(found)
        want[0:0x18] = struct.pack('<6I', 0x18, 0x10, 0, 0x0003F840, pa + 0x18, 0x2C)   # header words of a pet command
        want[0x20:0x40] = token
        want[0x40:0x44] = struct.pack('<I', 0x20)
        ok(got == bytes(want), 'the 0x44 bytes of the command buffer are those of the BB10 service (0x%08x)' % counter)
        ok(got[0x18:0x20] == bytes(found[0x18:0x20]), '+0x18 (status) and +0x1C (value) are not written')
        ok(got[0x44:] == bytes(found[0x44:]), 'nothing after 0x44 is written')
        steps = [tuple(int(x, 16) for x in s.split('=')) for s in res[3:]]
        ok(res[2] == 'steps=%d' % K['Q20_TZ_CMD_STEPS'] and len(steps) == K['Q20_TZ_CMD_STEPS'], '%d word writes' % len(steps))
        offs = [o for o, _v in steps]
        ok(len(set(offs)) == len(offs) and all(o % 4 == 0 and o < 0x44 and o not in (0x18, 0x1C) for o in offs),
           'the written offsets do not repeat, are below 0x44 and exclude +0x18 and +0x1C')
        ok(sorted(offs) == [0, 4, 8, 0xC, 0x10, 0x14] + list(range(0x20, 0x44, 4)), 'the set of written offsets')
        ok(offs[:9] == list(range(0x20, 0x44, 4)) and offs[9:] == [0, 4, 8, 0xC, 0x10, 0x14],
           'same order as tz_pet() of the payload (token, length, header, id, arguments)')

    # ---- 3. Q20Z block ---------------------------------------------------------
    O = defines(os.path.join(LOADER, 'loader-handoff.h'), 'OWQ_')
    Z = defines(PROTO, 'Q20Z_')
    for a, b in (('OFFSET', 'OFFSET'), ('BYTES', 'BYTES'), ('MAGIC', 'MAGIC'), ('VERSION', 'VERSION'),
                 ('O_MAGIC', 'O_MAGIC'), ('O_VERSION', 'O_VERSION'), ('O_COUNTER', 'O_COUNTER'), ('O_BUF_PA', 'O_BUF_PA'),
                 ('O_PERIOD_MS', 'O_PERIOD_MS'), ('O_LEFT_MS', 'O_LEFT_MS'), ('O_PID', 'O_PID'), ('O_H', 'O_H'),
                 ('O_SUM', 'O_SUM'), ('O_NSUM', 'O_NSUM')):
        ok('Q20Z_' + a in Z and Z.get('Q20Z_' + a) == O.get('OWQ_' + b), 'Q20Z constant %s: kernel %s = loader %s'
           % (a, Z.get('Q20Z_' + a), O.get('OWQ_' + b)))
    # the numbers of the format as agreed between loader and kernel
    ok(Z['Q20Z_OFFSET'] == 0x400 and Z['Q20Z_BYTES'] == 0x80 and Z['Q20Z_MAGIC'] == 0x5A303251 and Z['Q20Z_VERSION'] == 1
       and (Z['Q20Z_O_COUNTER'], Z['Q20Z_O_BUF_PA'], Z['Q20Z_O_PERIOD_MS'], Z['Q20Z_O_LEFT_MS'], Z['Q20Z_O_PID'],
            Z['Q20Z_O_H'], Z['Q20Z_O_SUM'], Z['Q20Z_O_NSUM']) == (8, 0xC, 0x10, 0x14, 0x18, 0x20, 0x40, 0x44),
       'the Q20Z constants are the agreed numbers')
    E = {m.group(1): i for i, m in enumerate(re.finditer(r'^\t(Q20Z_(?:OK|E_\w+)),', open(PROTO).read(), re.M))}
    ok(E.get('Q20Z_OK') == 0 and len(E) == 7, '%d result codes of q20z_parse' % len(E))
    for counter, h in cases:
        left = rnd.randrange(0, 480000)
        raw = bytes.fromhex(ask(exe, ['block %x 81ed0000 %x %x %x %s 0' % (counter, 480000, left, 0x1A4, h.hex())])[0].split()[1])
        # built independently from the agreed format
        mine = bytearray(0x80)
        mine[0:0x20] = struct.pack('<8I', 0x5A303251, 1, counter, 0x81ED0000, 480000, left, 0x1A4, 0)
        mine[0x20:0x40] = h
        s = sum(struct.unpack('<16I', bytes(mine[:0x40]))) & 0xFFFFFFFF
        mine[0x40:0x48] = struct.pack('<2I', s, ~s & 0xFFFFFFFF)
        ok(raw == bytes(mine), 'the block of the loader follows the format (0x%08x)' % counter)
        r = ask(exe, ['parse ' + raw.hex()])[0]
        ok(r == 'parse rc=0 loader_valid=1 counter=%08x tzbuf=81ed0000 period=%x left=%x pid=1a4 h=%s'
           % (counter, 480000, left, h.hex()), 'the kernel reads the same values from the block of the loader (0x%08x)' % counter)
        # a block with H wiped (the loader's dry run, and after the kernel wiped it): the sum must not match
        wiped = bytes.fromhex(ask(exe, ['block %x 81ed0000 %x %x %x %s 1' % (counter, 480000, left, 0x1A4, h.hex())])[0].split()[1])
        ok(wiped == raw[:0x20] + bytes(32) + raw[0x40:], 'block with H wiped = the same block with only H zero')
        r = ask(exe, ['parse ' + wiped.hex()])[0]
        if h == bytes(32):
            ok(r.startswith('parse rc=0 loader_valid=1'), 'when H was zero already, wiping gives the same block')
        else:
            ok(r == 'parse rc=%d loader_valid=0' % E['Q20Z_E_SUM'], 'a block with H wiped is not accepted (sum mismatch): ' + r)
        # damage every position, one byte at a time
        muts = []
        for at in range(0x80):
            for x in (0x01, 0x80, 0xFF):
                m = bytearray(raw)
                m[at] ^= x
                muts.append(bytes(m))
        res = ask(exe, ['parse ' + m.hex() for m in muts])
        ok(all(re.match(r'parse rc=[1-6] loader_valid=0$', r) for r in res),
           'all %d blocks with one byte changed are refused (same verdict as the loader) (0x%08x)' % (len(muts), counter))
    r = ask(exe, ['parse ' + bytes(0x80).hex()])[0]
    ok(r == 'parse rc=%d loader_valid=0' % E['Q20Z_E_EMPTY'], 'a block of zeros counts as no block: ' + r)
    for name, at, val in (('E_MAGIC', 0, 0x4B303251), ('E_VERSION', 4, 2)):
        m = bytearray(raw)
        m[at:at + 4] = struct.pack('<I', val)
        s = sum(struct.unpack('<16I', bytes(m[:0x40]))) & 0xFFFFFFFF
        m[0x40:0x48] = struct.pack('<2I', s, ~s & 0xFFFFFFFF)
        r = ask(exe, ['parse ' + bytes(m).hex()])[0]
        ok(r == 'parse rc=%d loader_valid=0' % E['Q20Z_' + name], 'sum correct but %s: %s' % (name, r))
    # random blocks: kernel and loader must always agree
    rand = [bytes(rnd.getrandbits(8) for _ in range(0x80)) for _ in range(2000)]
    res = ask(exe, ['parse ' + m.hex() for m in rand])
    ok(all((' rc=0 ' in r) == r.split()[2].endswith('=1') for r in res), 'kernel and loader agree on 2000 random blocks')

    # ---- 4. kernel source-------------------------------------------------------
    src = open(DRIVER).read()
    code = re.sub(r'/\*.*?\*/', '', src, flags=re.S)
    calls = re.findall(r'\b(?:pr_\w+|printk|scnprintf|snprintf|sprintf|dev_\w+|print_hex_dump\w*)\s*\((.*?)\);', code, re.S)
    ok(len(calls) >= 20, 'found %d print calls' % len(calls))
    leak = [c for c in calls if re.search(r'\b(token|digest|in|raw)\b|\.h\b|->h\b|\bh\[', re.sub(r'"(?:[^"\\]|\\.)*"', '""', c))]
    ok(not leak, 'no print call has H, a token or the raw block among its arguments' + (': %r' % leak[:2] if leak else ''))
    ok('%*ph' not in code and 'print_hex_dump' not in code, 'no hex dump output')
    ok(not re.search(r'\bscm_call\w*\s*\(', code), 'the driver does not call scm_call()')
    ok(sorted(re.findall(r'q20_tz_wipe\((\w+), sizeof', code)) == ['in', 'raw', 'token'], 'the hash input, the token and the block copy on the stack are wiped')
    ok(re.search(r'memset_io\(park \+ Q20Z_OFFSET \+ Q20Z_O_H, 0, Q20Z_H_BYTES\)', code) is not None, 'the H field of the block is wiped')
    asm = re.sub(r'/\*.*?\*/', '', open(SMC).read(), flags=re.S)
    ins = [re.sub(r'\s+', ' ', re.sub(r'@.*', '', l)).strip() for l in asm.splitlines()]
    ins = [re.sub(r'^\d+: ', '', l) for l in ins if l and not l.startswith(('#', '.', 'ENTRY', 'ENDPROC'))]
    pay = open(os.path.join(PAYLOAD, 'payload', 'start.S')).read()
    pay = pay[pay.index('\npayload_smc:'):]
    pay = pay[:pay.index('bx      lr') + 12]
    pins = [re.sub(r'\s+', ' ', re.sub(r'@.*', '', l)).strip() for l in pay.splitlines()]
    pins = [re.sub(r'^\d+: ', '', l) for l in pins if l and not l.endswith(':') and not l.startswith('.')]
    norm = {'stmfd sp!, {r4-r12, lr}': 'push {r4-r12, lr}', 'ldmfd sp!, {r4-r12, lr}': 'pop {r4-r12, lr}', 'mov pc, lr': 'bx lr'}
    mine = [norm.get(l, l) for l in ins]
    ok(mine == pins, 'the smc routine is, instruction by instruction, payload_smc of the payload: %d instructions' % len(pins))

    print('%d items, %d failed' % (count, len(fails)))
    return 1 if fails else 0


if __name__ == '__main__':
    sys.exit(main())
