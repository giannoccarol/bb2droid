#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
# Copyright The bb2droid Authors
"""Fake physmem-read for the host test of bb10-audio-state.sh and bb10-amp-finder.sh. Never
copied to a phone.

Prints the lines the real tool prints for the peek, tlmm and ssbi subcommands (format of
bb10/physmem-read/physmem-read.c and bb10/common/toolio.h), from a register map file, and
appends every call and every address it was asked for to an access record.

Environment:
  AUDIOPROBE_FAKE_MAP      lines "mmio <address> <value> [value ...]" and "ssbi <address> <value>
                           [value ...]" (hex). With several values, the k-th read of that address
                           in this access record gets value k, round robin: a register that
                           changes between samples
  AUDIOPROBE_FAKE_ACCESS   access record (appended)
  AUDIOPROBE_FAKE_FAULT    reading this address (hex) breaks off with a fault and exit code 4
"""

import os
import sys


def main():
    args = sys.argv[1:]
    log = None
    if args[:1] == ["-l"]:
        log, args = args[1], args[2:]
    mmio, ssbi = {}, {}
    for line in open(os.environ["AUDIOPROBE_FAKE_MAP"]):
        f = line.split()
        if len(f) >= 3:
            (mmio if f[0] == "mmio" else ssbi)[int(f[1], 16)] = [int(v, 16) for v in f[2:]]
    fault = int(os.environ["AUDIOPROBE_FAKE_FAULT"], 16) if os.environ.get("AUDIOPROBE_FAKE_FAULT") else None
    seen = {}
    if os.path.exists(os.environ["AUDIOPROBE_FAKE_ACCESS"]):
        for line in open(os.environ["AUDIOPROBE_FAKE_ACCESS"]):
            f = line.split()
            if len(f) == 2 and f[0] in ("MMIO", "SSBI"):
                seen[(f[0], f[1])] = seen.get((f[0], f[1]), 0) + 1
    access = open(os.environ["AUDIOPROBE_FAKE_ACCESS"], "a")

    def pick(values, kind, name):
        k = seen.get((kind, name), 0)
        seen[(kind, name)] = k + 1
        return values[k % len(values)]

    access.write("CALL %s%s\n" % ("-l " if log else "", " ".join(args)))

    def out(text):
        sys.stdout.write(text)
        if log:
            with open(log, "a") as fh:
                fh.write(text)

    def rd(pa, label):
        access.write("MMIO 0x%08x\n" % pa)
        out("PHYSMEM rd 0x%08x %s =" % (pa, label))
        if pa == fault:
            out("\nPHYSMEM FAULT signal=7 at 0x%08x\nPHYSMEM RESULT rc=4 READ-FAULT\n" % pa)
            sys.exit(4)
        if pa in mmio:
            value = pick(mmio[pa], "MMIO", "0x%08x" % pa)
        else:
            access.write("UNLISTED 0x%08x\n" % pa)
            value = 0
        out(" 0x%08x\n" % value)
        return value

    out("PHYSMEM begin fake\n")
    cmd = args[0] if args else ""
    if cmd == "peek":
        pa, count = int(args[1], 16), int(args[2]) if len(args) > 2 else 1
        for i in range(count):
            rd(pa + 4 * i, "peek")
        out("PHYSMEM RESULT rc=0 PEEK-OK\n")
    elif cmd == "tlmm":
        pulls = ["none", "down", "keeper", "up"]
        for n in range(int(args[1]), int(args[2]) + 1):
            config = rd(0x00801000 + 0x10 * n, "GPIO_CFG%d" % n)
            level = rd(0x00801004 + 0x10 * n, "GPIO_IN_OUT%d" % n)
            out("PHYSMEM tlmm gpio=%d func=%d dir=%s pull=%s drv=%dmA oe=%d in=%d out=%d\n" % (
                n, config >> 2 & 0xF, "out" if config >> 9 & 1 else "in", pulls[config & 3],
                ((config >> 6 & 7) + 1) * 2, config >> 9 & 1, level & 1, level >> 1 & 1))
        out("PHYSMEM RESULT rc=0 TLMM-OK\n")
    elif cmd == "ssbi":
        out("PHYSMEM ssbi open /dev/pmic O_RDWR calling\n")
        addr, count = int(args[1], 16), int(args[2]) if len(args) > 2 else 1
        for a in range(addr, addr + count):
            access.write("SSBI 0x%03x\n" % a)
            if a in ssbi:
                value = pick(ssbi[a], "SSBI", "0x%03x" % a)
            else:
                access.write("UNLISTED-SSBI 0x%03x\n" % a)
                value = 0
            out("PHYSMEM ssbi 0x%03x reg = 0x%02x status=0\n" % (a, value))
        out("PHYSMEM ssbi read=%d of %d\nPHYSMEM RESULT rc=0 SSBI-OK\n" % (count, count))
    else:
        access.write("OTHER %s\n" % cmd)
        out("PHYSMEM RESULT rc=1 USAGE\n")
        sys.exit(1)


if __name__ == "__main__":
    main()
