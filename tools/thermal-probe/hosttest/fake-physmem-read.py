#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
# Copyright The bb2droid Authors
"""Fake physmem-read for the host test of bb10-thermal-state.sh. Never copied to a phone.

Prints the lines the real tool prints for the peek (width 4 or 1) and ssbi subcommands (format of
bb10/physmem-read/physmem-read.c and bb10/common/toolio.h), from a register map file, and appends
every call and every address it was asked for to an access record.

Environment:
  THERMALPROBE_FAKE_MAP      lines "mmio <address> <value> [value ...]" (32-bit words),
                             "byte <address> <value>" and "ssbi <address> <value> [value ...]"
                             (hex). With several values, the k-th read of that address gets
                             value k, round robin
  THERMALPROBE_FAKE_ACCESS   access record (appended)
  THERMALPROBE_FAKE_FAULT    reading this address (hex) breaks off with a fault and exit code 4
"""

import os
import sys


def main():
    args = sys.argv[1:]
    log = None
    if args[:1] == ["-l"]:
        log, args = args[1], args[2:]
    tables = {"mmio": {}, "byte": {}, "ssbi": {}}
    for line in open(os.environ["THERMALPROBE_FAKE_MAP"]):
        f = line.split()
        if len(f) >= 3 and f[0] in tables:
            tables[f[0]][int(f[1], 16)] = [int(v, 16) for v in f[2:]]
    fault = int(os.environ["THERMALPROBE_FAKE_FAULT"], 16) if os.environ.get("THERMALPROBE_FAKE_FAULT") else None
    record = os.environ["THERMALPROBE_FAKE_ACCESS"]
    seen = {}
    if os.path.exists(record):
        for line in open(record):
            f = line.split()
            if len(f) == 2 and f[0] in ("MMIO", "BYTE", "SSBI"):
                seen[(f[0], f[1])] = seen.get((f[0], f[1]), 0) + 1
    access = open(record, "a")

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

    out("PHYSMEM begin fake\n")
    cmd = args[0] if args else ""
    if cmd == "peek":
        pa, count = int(args[1], 16), int(args[2]) if len(args) > 2 else 1
        width = int(args[3]) if len(args) > 3 else 4
        kind, table = ("MMIO", tables["mmio"]) if width == 4 else ("BYTE", tables["byte"])
        for i in range(count):
            a = pa + width * i
            access.write("%s 0x%08x\n" % (kind, a))
            out("PHYSMEM rd 0x%08x peek =" % a)
            if a == fault:
                out("\nPHYSMEM FAULT signal=7 at 0x%08x\nPHYSMEM RESULT rc=4 READ-FAULT\n" % a)
                sys.exit(4)
            if a in table:
                value = pick(table[a], kind, "0x%08x" % a)
            else:
                access.write("UNLISTED 0x%08x\n" % a)
                value = 0
            out(" 0x%08x\n" % value if width == 4 else " 0x%02x\n" % value)
        out("PHYSMEM RESULT rc=0 PEEK-OK\n")
    elif cmd == "ssbi":
        out("PHYSMEM ssbi open /dev/pmic O_RDWR calling\n")
        addr, count = int(args[1], 16), int(args[2]) if len(args) > 2 else 1
        for a in range(addr, addr + count):
            access.write("SSBI 0x%03x\n" % a)
            if a in tables["ssbi"]:
                value = pick(tables["ssbi"][a], "SSBI", "0x%03x" % a)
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
