#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
# Copyright The bb2droid Authors
"""Fake physmem-read for the host test of bb10-led-state.sh. Never copied to a phone.

Prints the lines the real tool prints for its ssbi subcommand (format of
bb10/physmem-read/physmem-read.c and bb10/common/toolio.h) from a register map file, and
appends every call and every address it was asked for to an access record. Any other
subcommand is recorded as OTHER and refused.

Environment:
  LEDPROBE_FAKE_MAP      lines "ssbi <address> <value> [value ...]" (hex). With several values,
                         the k-th read of that address in this access record gets value k, round
                         robin: a register that changes between samples
  LEDPROBE_FAKE_ACCESS   access record (appended)
  LEDPROBE_FAKE_FAIL     reading this address (hex) fails the devctl, exit code 2
"""

import os
import sys


def main():
    args = sys.argv[1:]
    log = None
    if args[:1] == ["-l"]:
        log, args = args[1], args[2:]
    ssbi = {}
    for line in open(os.environ["LEDPROBE_FAKE_MAP"]):
        f = line.split()
        if len(f) >= 3 and f[0] == "ssbi":
            ssbi[int(f[1], 16)] = [int(v, 16) for v in f[2:]]
    fail = int(os.environ["LEDPROBE_FAKE_FAIL"], 16) if os.environ.get("LEDPROBE_FAKE_FAIL") else None
    seen = {}
    if os.path.exists(os.environ["LEDPROBE_FAKE_ACCESS"]):
        for line in open(os.environ["LEDPROBE_FAKE_ACCESS"]):
            f = line.split()
            if len(f) == 2 and f[0] == "SSBI":
                seen[f[1]] = seen.get(f[1], 0) + 1
    access = open(os.environ["LEDPROBE_FAKE_ACCESS"], "a")
    access.write("CALL %s%s\n" % ("-l " if log else "", " ".join(args)))

    def out(text):
        sys.stdout.write(text)
        if log:
            with open(log, "a") as fh:
                fh.write(text)

    out("PHYSMEM begin fake\n")
    if not args or args[0] != "ssbi":
        access.write("OTHER %s\n" % (args[0] if args else ""))
        out("PHYSMEM RESULT rc=1 USAGE\n")
        sys.exit(1)
    out("PHYSMEM ssbi open /dev/pmic O_RDWR calling\n")
    addr, count = int(args[1], 16), int(args[2]) if len(args) > 2 else 1
    done = 0
    for a in range(addr, addr + count):
        name = "0x%03x" % a
        access.write("SSBI %s\n" % name)
        out("PHYSMEM ssbi %s reg =" % name)
        if a == fail:
            out(" DEVCTL-FAILED ret=5(Input/output error)\n")
            out("PHYSMEM ssbi read=%d of %d\nPHYSMEM RESULT rc=2 SSBI-FAILED\n" % (done, count))
            sys.exit(2)
        if a in ssbi:
            k = seen.get(name, 0)
            seen[name] = k + 1
            value = ssbi[a][k % len(ssbi[a])]
        else:
            access.write("UNLISTED %s\n" % name)
            value = 0
        out(" 0x%02x status=0\n" % value)
        done += 1
    out("PHYSMEM ssbi read=%d of %d\nPHYSMEM RESULT rc=0 SSBI-OK\n" % (done, count))


if __name__ == "__main__":
    main()
