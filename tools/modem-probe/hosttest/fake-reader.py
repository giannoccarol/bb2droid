#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
# Copyright The bb2droid Authors
"""Stands in for the phone's readers in the host test. Never copied to a phone.

    fake-reader.py physmem-read [-l log] peek <pa hex> <count> [4]
    fake-reader.py devmem <address> [width [value]]
    fake-reader.py pathtrust (-t <file> | !<file>)
    fake-reader.py md5sum <file>

The memory is a synthetic image (synth.Image.save) in FAKE_IMAGE. Every word read is appended
to FAKE_ACCESS as "<address hex>"; every call that would not be a plain read (another
physmem-read subcommand, --risky, devmem with a value or a width other than 32) is appended to
FAKE_VIOLATION and refused. FAKE_FAULT=<address hex> makes that word fault. FAKE_TRUST is the
file PathTrust's state is kept in.
"""

import hashlib
import json
import os
import struct
import sys

SMEM_BASE = 0x80000000
SMEM_SIZE = 0x200000


def note(kind, text):
    path = os.environ.get(kind)
    if path:
        with open(path, 'a') as handle:
            handle.write(text + '\n')


def image():
    folder = os.environ['FAKE_IMAGE']
    with open(os.path.join(folder, 'smem.bin'), 'rb') as handle:
        smem = handle.read()
    with open(os.path.join(folder, 'regs.json')) as handle:
        regs = {int(a, 16): v for a, v in json.load(handle).items()}
    return smem, regs


def word(smem, regs, addr):
    note('FAKE_ACCESS', '%08x' % addr)
    if SMEM_BASE <= addr < SMEM_BASE + SMEM_SIZE:
        return struct.unpack_from('<I', smem, addr - SMEM_BASE)[0]
    if addr in regs:
        return regs[addr]
    note('FAKE_VIOLATION', 'read outside the image %08x' % addr)
    return 0


def physmem_read(args):
    if args[:1] == ['-l']:
        args = args[2:]
    print('PHYSMEM begin pid=1 uid=0 euid=0 time=0 log=- risky=0 args=' + ' '.join(args))
    if '--risky' in args or len(args) not in (3, 4) or args[0] != 'peek' or args[3:] not in ([], ['4']):
        note('FAKE_VIOLATION', 'physmem-read ' + ' '.join(args))
        print('PHYSMEM RESULT rc=1 usage')
        return 1
    pa, count = int(args[1], 16), int(args[2], 0)
    if count < 1 or count > 4096 or pa % 4:
        print('PHYSMEM RESULT rc=1 usage')
        return 1
    smem, regs = image()
    fault = os.environ.get('FAKE_FAULT')
    print('PHYSMEM map-ro pa=0x%08x len=0x%x prot=READ|NOCACHE flags=PHYS|SHARED calling' % (pa & ~0xFFF, 4 * count))
    for i in range(count):
        addr = pa + 4 * i
        if fault and int(fault, 16) == addr:
            print('PHYSMEM rd 0x%08x peek = FAULT sig=7(SIGBUS) si_code=1 si_addr=0x%08x' % (addr, addr))
            print('PHYSMEM RESULT rc=4 READ-FAULT')
            return 4
        print('PHYSMEM rd 0x%08x peek = 0x%08x' % (addr, word(smem, regs, addr)))
    print('PHYSMEM RESULT rc=0 PEEK-OK')
    return 0


def devmem(args):
    if len(args) != 2 or args[1] != '32':
        note('FAKE_VIOLATION', 'devmem ' + ' '.join(args))
        sys.stderr.write('devmem: refused by the fake\n')
        return 1
    addr = int(args[0], 16)
    fault = os.environ.get('FAKE_FAULT')
    if fault and int(fault, 16) == addr:
        sys.stderr.write('devmem: Bus error\n')
        return 135
    smem, regs = image()
    print('0x%08X' % word(smem, regs, addr))
    return 0


def pathtrust(args):
    state = os.environ['FAKE_TRUST']
    trusted = set(open(state).read().split()) if os.path.exists(state) else set()
    if len(args) == 2 and args[0] == '-t':
        return 0 if args[1] in trusted else 1
    if len(args) == 1 and args[0].startswith('!'):
        with open(state, 'a') as handle:
            handle.write(args[0][1:] + '\n')
        print('registered')
        return 0
    note('FAKE_VIOLATION', 'pathtrust ' + ' '.join(args))
    return 2


def md5sum(args):
    with open(args[0], 'rb') as handle:
        print('%s  %s' % (hashlib.md5(handle.read()).hexdigest(), args[0]))
    return 0


def main():
    tool, args = sys.argv[1], sys.argv[2:]
    return {'physmem-read': physmem_read, 'devmem': devmem, 'pathtrust': pathtrust,
            'md5sum': md5sum}[tool](args)


if __name__ == '__main__':
    sys.exit(main())
