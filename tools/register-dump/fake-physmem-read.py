#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
# Copyright The bb2droid Authors
"""Fake physmem-read for the host test. Never copied to the phone.

host-test.sh puts it in place of the real physmem-read when it runs device-regdump.sh on the host. Its
output lines have the format of the real tool. Register values come from the JSON written by
regdump-compare.py --make-fake.

It imitates what the phone would do:
  - Reading a DSI, MDP or SMMU address whose clock is off breaks off at '=' without a value and
    ends with 137 (a stalled bus). A HANG line is left in the access record, so the test can catch
    "read although the gate was off".
  - Reading an address that is not in the map leaves an UNLISTED line in the access record.
  - 0x330, 0x339 and 0x..FC are refused with 6, like the real tool.

Environment:
  BB2DROID_FAKE_MAP        register map JSON
  BB2DROID_FAKE_ACCESS     access record file (appended on every call)
  BB2DROID_FAKE_OFF_AFTER  after this many calls the MDP, DSI and SMMU clocks count as off
  BB2DROID_FAKE_FAULT      reading this address (hex) prints a FAULT line and ends with 4
"""

import json
import os
import sys

OFF = {0x04000008: 0, 0x04000018: 0, 0x040000C0: 0, 0x04000090: 0, 0x040000CC: 0,
       0x040001D0: 1 << 10, 0x040001D8: 1 << 8, 0x040001DC: 1 << 11 | 1 << 18 | 1 << 19 | 1 << 21 | 1 << 22}


def main():
    args = sys.argv[1:]
    log = None
    if args[:1] == ["-l"]:
        log, args = args[1], args[2:]
    if "--risky" in args:
        sys.exit("fake physmem-read: --risky must never be used by device-regdump.sh")
    data = json.load(open(os.environ["BB2DROID_FAKE_MAP"]))
    mmio = {int(k, 16): v for k, v in data["mmio"].items()}
    ssbi = {int(k, 16): v for k, v in data["ssbi"].items()}
    access = open(os.environ["BB2DROID_FAKE_ACCESS"], "a")
    access.write("CALL " + " ".join(args) + "\n")
    access.flush()
    calls = sum(1 for line in open(os.environ["BB2DROID_FAKE_ACCESS"]) if line.startswith("CALL "))
    off_after = int(os.environ.get("BB2DROID_FAKE_OFF_AFTER", "0"))
    if off_after and calls > off_after:
        mmio.update(OFF)
    fault = int(os.environ["BB2DROID_FAKE_FAULT"], 16) if os.environ.get("BB2DROID_FAKE_FAULT") else None
    lines = []

    def out(text):
        lines.append(text)
        sys.stdout.write(text)
        sys.stdout.flush()
        if log:
            with open(log, "a") as fh:
                fh.write(text)

    def gated(addr):
        ahb, f = mmio[0x04000008], mmio[0x040001DC]
        if 0x04700000 <= addr < 0x04800000:
            return not (ahb >> 9 & 1 and ahb >> 18 & 1) or f >> 19 & 1 or f >> 21 & 1
        if 0x05100000 <= addr < 0x05200000:
            return not (ahb >> 10 & 1 and mmio[0x040000C0] & 1) or f >> 11 & 1
        if 0x07500000 <= addr < 0x07700000:
            return not (ahb >> 15 & 1 and mmio[0x04000018] >> 23 & 1) or f >> 22 & 1
        return False

    def read(addr, label):
        out(f"PHYSMEM rd 0x{addr:08x} {label} =")
        access.write(f"mmio 0x{addr:08x}\n")
        if gated(addr):
            access.write(f"HANG 0x{addr:08x}\n")
            access.close()
            os._exit(137)
        if addr == fault:
            out(f" FAULT sig=10(SIGBUS) si_code=3 si_addr=0x{addr:08x}\n")
            out("PHYSMEM RESULT rc=4 READ-FAULT\n")
            sys.exit(4)
        if addr not in mmio:
            access.write(f"UNLISTED mmio 0x{addr:08x}\n")
        value = mmio.get(addr, 0xDEADBEEF)
        out(f" 0x{value:08x}\n")
        return value

    out(f"PHYSMEM begin pid={os.getpid()} uid=0 euid=0 time=0 log={log} risky=0 args={' '.join(args)}\n")
    command = args[0]
    if command == "peek":
        addr, count = int(args[1], 16), int(args[2])
        out(f"PHYSMEM map-ro pa=0x{addr & ~0xFFF:08x} len=0x1000 prot=READ|NOCACHE flags=PHYS|SHARED calling\n")
        for i in range(count):
            read(addr + 4 * i, "peek")
        out("PHYSMEM RESULT rc=0 PEEK-OK\n")
    elif command == "tlmm":
        first, last = (int(args[1]), int(args[2])) if len(args) == 3 else (0, 151)
        out("PHYSMEM map-ro pa=0x00801000 len=0x1000 prot=READ|NOCACHE flags=PHYS|SHARED calling\n")
        for n in range(first, last + 1):
            cfg = read(0x00801000 + 0x10 * n, f"GPIO_CFG{n}")
            io = read(0x00801004 + 0x10 * n, f"GPIO_IN_OUT{n}")
            pull = ("none", "down", "keeper", "up")[cfg & 3]
            out(f"PHYSMEM tlmm gpio={n} func={cfg >> 2 & 15} dir={'out' if cfg >> 9 & 1 else 'in'} pull={pull} "
                f"drv={((cfg >> 6 & 7) + 1) * 2}mA oe={cfg >> 9 & 1} in={io & 1} out={io >> 1 & 1}\n")
        out("PHYSMEM RESULT rc=0 TLMM-OK\n")
    elif command == "ssbi":
        first, count = int(args[1], 16), int(args[2]) if len(args) == 3 else 1
        for addr in range(first, first + count):
            if addr > 0x3FF or addr in (0x330, 0x339) or addr & 0xFF == 0xFC:
                out(f"PHYSMEM ssbi 0x{addr:03x} refused: server writes a page-select register for 0x330, 0x339 and 0x..FC\n")
                out("PHYSMEM RESULT rc=6 REFUSED\n")
                sys.exit(6)
        out("PHYSMEM ssbi open /dev/pmic O_RDWR calling\n")
        for addr in range(first, first + count):
            access.write(f"ssbi 0x{addr:03x}\n")
            if addr not in ssbi:
                access.write(f"UNLISTED ssbi 0x{addr:03x}\n")
            out(f"PHYSMEM ssbi 0x{addr:03x} reg = 0x{ssbi.get(addr, 0xEE):02x} status=0\n")
        out(f"PHYSMEM ssbi read={count} of {count}\n")
        out("PHYSMEM RESULT rc=0 SSBI-OK\n")
    else:
        access.write(f"FORBIDDEN-COMMAND {command}\n")
        sys.exit(1)


if __name__ == "__main__":
    main()
