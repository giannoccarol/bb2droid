#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
# Copyright The bb2droid Authors
"""Builds fake /proc trees for the tzwdt-state logic test and the values an independent model expects.

    mkfake.py <stock /proc/boot dir> <output dir>

The layout comes from the real bide-msm8x60 and trustzone-msm8x60 files of BB10 10.3.3.3216: where
their segments sit in the file and the offsets of devices/classic/bb10/tzwdt-firmware-profile.h. The model of bide's memory
hash below is written with hashlib from the description of the procedure, not from the tool's C
code, so the two are independent.
One sub-directory per scenario, plus expect.sh (shell variables for cases.sh).
"""
import hashlib
import os
import shutil
import struct
import sys

MAP_PRIVATE, MAP_SHARED, MAP_ELF, MAP_PHYS, MAP_ANON = 2, 1, 0x20, 0x10000, 0x80000
PROT_READ, PROT_WRITE, PROT_EXEC, PROT_NOCACHE = 0x100, 0x200, 0x400, 0x800
PG_MODIFIED, PG_REFERENCED, PG_HWMAPPED = 0x100000, 0x200000, 0x400000
RX = MAP_PRIVATE | MAP_ELF | PROT_READ | PROT_EXEC | PG_REFERENCED | PG_HWMAPPED
RO = MAP_PRIVATE | MAP_ELF | PROT_READ | PG_REFERENCED | PG_HWMAPPED
RW = MAP_PRIVATE | MAP_ELF | PROT_READ | PROT_WRITE | PG_REFERENCED | PG_MODIFIED | PG_HWMAPPED
RWX = RW | PROT_EXEC
RX_UNTOUCHED = MAP_PRIVATE | MAP_ELF | PROT_READ | PROT_EXEC | PG_HWMAPPED
HEAP = MAP_PRIVATE | MAP_ANON | PROT_READ | PROT_WRITE | PG_REFERENCED | PG_MODIFIED | PG_HWMAPPED
SHARED = MAP_SHARED | MAP_PHYS | MAP_ANON | PROT_READ | PROT_WRITE | PROT_NOCACHE | PG_HWMAPPED

BIDE_PID, BIDE_BASE = 1564702, 0x78A40000
TZ_PID, TZ_BASE = 1298459, 0x78B10000
TZ_BUF_VA, TZ_BUF_PA = 0x28040000, 0x9E510000
COUNTER = 0x5A17C3E2 + 37
# Per-firmware values, the same as in devices/classic/bb10/tzwdt-firmware-profile.h (BIDE_WDT, BIDE_TIMER, BIDE_WFLAG,
# TZ_BUF). The file offsets in build() that cut the two executables into their mapped segments
# belong to the same firmware build.
WDT, TIMER, WFLAG, TZ_BUF = 0x18E74, 0x182C0, 0x18910, 0xC1EC
WDT_TIMER_ID = 2
PET_ID = 0x0003F840


def model_h(segments, seek32fail=False):
    """bide's memory hash: per-range SHA-256 of referenced read-only ELF pages,
    digests sorted, SHA-256 of the sorted list. Returns None where bide gives up."""
    digests, total = [], 0
    for vaddr, size, flags, data in segments:
        if flags & 0x200620 == 0x200620:
            return None, 0, 0
        if flags & 0x200320 != 0x200120:
            continue
        if seek32fail and vaddr >= 0x80000000:
            continue
        digests.append(hashlib.sha256(data[:size].ljust(size, b"\0")).digest())
        total += size
    if not digests:
        return None, 0, 0
    return hashlib.sha256(b"".join(sorted(digests))).digest(), len(digests), total


def token(counter, h):
    return hashlib.sha256(struct.pack("<I", counter & 0xFFFFFFFF) + h).digest()


def tzbuf(last_id, tok, status=0, value=0x1234ABCD):
    head = struct.pack("<6I", 0x18, 0x10, 0, last_id, TZ_BUF_PA + 0x18, 0x2C)
    return head + struct.pack("<II", status, value) + tok + struct.pack("<I", 0x20)


def write_proc(root, pid, base, path, segments, timers=None):
    d = os.path.join(root, "proc", str(pid))
    os.makedirs(d)
    lines = []
    for i, (vaddr, size, flags, data) in enumerate(segments):
        name = "-"
        if data is not None:
            name = "seg%02d.bin" % i
            with open(os.path.join(d, name), "wb") as f:
                f.write(data)
        lines.append("%x %x %x %s\n" % (vaddr, size, flags, name))
    open(os.path.join(d, "as"), "w").writelines(lines)
    open(os.path.join(d, "debug.txt"), "w").write("%x %s\n" % (base, path))
    if timers is not None:
        open(os.path.join(d, "timers.txt"), "w").writelines("%d %d %d %d %d\n" % t for t in timers)
    return d


def build(stock, out, name, *, hashbuf=None, tz=None, wx=False, off=False, bad_file=False, patched=False,
          second_bide=False, no_tz=False, timer_left_ns=123456000000, counter=COUNTER, debug_base=BIDE_BASE,
          split_text=False, state_flags=RW):
    root = os.path.join(out, name)
    os.makedirs(os.path.join(root, "proc", "boot"))
    bide = open(os.path.join(stock, "bide-msm8x60"), "rb").read()
    tzbin = open(os.path.join(stock, "trustzone-msm8x60"), "rb").read()
    libc = open(os.path.join(stock, "libc.so.3"), "rb").read()
    open(os.path.join(root, "proc", "boot", "bide-msm8x60"), "wb").write(
        bide[:0x9000] + bytes([bide[0x9000] ^ 1]) + bide[0x9001:] if bad_file else bide)
    open(os.path.join(root, "proc", "boot", "trustzone-msm8x60"), "wb").write(tzbin)
    for other in ("self", "dumper"):
        os.makedirs(os.path.join(root, "proc", other))
    write_proc(root, 1, 0x100000, "proc/boot/procnto-smp-instr", [(0x100000, 0x1000, RX, b"\x11" * 0x1000)])
    write_proc(root, 4103, 0x8048000, "proc/boot/slogger2", [(0x8048000, 0x1000, RX, b"\x22" * 0x1000)])
    os.makedirs(os.path.join(root, "proc", "77777"))  # a pid that vanished: no "as"

    # bide: text (R+X), RELRO page (R), data+bss page (R+W) from the real file
    text = bytearray(bide[:0x17000])
    if patched:
        text[0xB312] ^= 0xFF
    relro = bytearray(0x1000)
    relro[0xC9C:0x1000] = bide[0x16C9C:0x16C9C + 0x364]
    data = bytearray(0x1000)
    data[0:0x3E0] = bide[0x16C9C + 0x364:0x16C9C + 0x744]
    if not off:
        path = ("/proc/%d/as" % BIDE_PID).encode()
        data[WDT - 0x18000:WDT - 0x18000 + len(path)] = path
        struct.pack_into("<I", data, WDT - 0x18000 + 0x100, counter)
        struct.pack_into("<i", data, TIMER - 0x18000, WDT_TIMER_ID)
    segments = [
        (0x08100000, 0x2000, HEAP, b"\x33" * 0x2000),
        (0x78100000, 0x4F37, RX, libc[:0x4F37]),            # odd length: the short last read
        (0x78105000, 0x3000, RX_UNTOUCHED, libc[0x5000:0x8000]),  # not referenced: left out
        (0x78108000, 0x1000, RO, libc[0x8000:0x9000]),
        (0x78109000, 0x1000, RW, libc[0x9000:0xA000]),
        (0x78200000, 0x1000, RO, b"\0" * 0x1000),           # two ranges with the same content
        (0x78201000, 0x1000, RO, b"\0" * 0x1000),
        (BIDE_BASE, 0x17000, RX, bytes(text)),
        (BIDE_BASE + 0x17000, 0x1000, RO, bytes(relro)),
        (BIDE_BASE + 0x18000, 0x1000, state_flags, bytes(data)),
        (0x7FF00000, 0x4000, HEAP | 0x1000, None),          # stack, unbacked
        (0x80120000, 0x2000, RX, libc[0x10000:0x12000]),    # above 2 GiB: the 32-bit lseek case
    ]
    if wx:
        segments.insert(3, (0x78300000, 0x1000, RWX, b"\x90" * 0x1000))
    if split_text:  # the tail of the text was never touched: not in H, and the tool must not read it
        i = [s[0] for s in segments].index(BIDE_BASE)
        segments[i:i + 1] = [(BIDE_BASE, 0x10000, RX, bytes(text[:0x10000])),
                             (BIDE_BASE + 0x10000, 0x7000, RX_UNTOUCHED, bytes(text[0x10000:]))]
    h, hashed, nbytes = model_h(segments)
    h_seekfail, hashed_seekfail, nbytes_seekfail = model_h(segments, True)
    if hashbuf == "token":
        data[WDT - 0x18000 + 0x104:WDT - 0x18000 + 0x124] = token(counter, h)
    elif hashbuf == "h":
        data[WDT - 0x18000 + 0x104:WDT - 0x18000 + 0x124] = h
    elif hashbuf == "junk":
        data[WDT - 0x18000 + 0x104:WDT - 0x18000 + 0x124] = b"\xA5" * 32
    segments[[s[0] for s in segments].index(BIDE_BASE + 0x18000)] = (BIDE_BASE + 0x18000, 0x1000, state_flags, bytes(data))
    timers = [(0, 1800 * 10**9, 700 * 10**9, 2, 1), (1, 1800 * 10**9, 701 * 10**9, 2, 2),
              (WDT_TIMER_ID, 480 * 10**9, timer_left_ns, 2, 3), (3, 60 * 10**9, 5 * 10**9, 2, 9)]
    if off:
        timers = timers[:2]
    bide_dir = write_proc(root, BIDE_PID, debug_base, "proc/boot/bide-msm8x60", segments, timers)
    if second_bide:
        write_proc(root, BIDE_PID + 4096, 0x78C00000, "tmp/bide-msm8x60", [(0x78C00000, 0x1000, RX, b"\x44" * 0x1000)])

    # trustzone-msm8x60: text, data page holding the buffer pointers, the shared SCM buffer
    tz_dir = None
    if not no_tz:
        tzdata = bytearray(0x2000)
        tzdata[0xF04:0xF04 + 0x2C0] = tzbin[0xAF04:0xAF04 + 0x2C0]
        struct.pack_into("<II", tzdata, TZ_BUF - 0xB000, TZ_BUF_VA, TZ_BUF_PA)
        if tz == "pet" or tz is None:
            image = tzbuf(PET_ID, token(counter, h) if h else b"\0" * 32)
        elif tz == "prev":      # bide has counted, the pet has not reached the buffer yet
            image = tzbuf(PET_ID, token(counter - 1, h))
        elif tz == "other":     # another SCM command used the buffer after the pet
            image = tzbuf(0x0003F828, b"\x5A" * 32)
        elif tz == "wrong":
            image = tzbuf(PET_ID, b"\xC3" * 32)
        elif tz == "register":  # the registration call: H itself
            image = tzbuf(PET_ID, h)
        buf = bytearray(0x10000)
        buf[:len(image)] = image
        tz_dir = write_proc(root, TZ_PID, TZ_BASE, "proc/boot/trustzone-msm8x60", [
            (TZ_BASE, 0xB000, RX, tzbin[:0xB000]),
            (TZ_BASE + 0xB000, 0x2000, RW, bytes(tzdata)),
            (TZ_BUF_VA, 0x10000, SHARED, bytes(buf)),
        ], [])
    return dict(root=root, h=h, hashed=hashed, h_seekfail=h_seekfail, hashed_seekfail=hashed_seekfail,
                nbytes=nbytes, nbytes_seekfail=nbytes_seekfail,
                bide_dir=bide_dir, tz_dir=tz_dir, data_seg=[s[0] for s in segments].index(BIDE_BASE + 0x18000),
                counter=counter)


def main():
    stock, out = sys.argv[1], sys.argv[2]
    shutil.rmtree(out, ignore_errors=True)
    os.makedirs(out)
    base = build(stock, out, "base")
    build(stock, out, "prev", tz="prev")
    build(stock, out, "other", tz="other")
    build(stock, out, "wrong", tz="wrong")
    build(stock, out, "register", tz="register")
    build(stock, out, "failed", tz="other", hashbuf="token")
    build(stock, out, "midpet", tz="other", hashbuf="h")
    build(stock, out, "junk", tz="other", hashbuf="junk")
    build(stock, out, "wx", wx=True)
    build(stock, out, "off", off=True)
    build(stock, out, "badfile", bad_file=True)
    build(stock, out, "patched", patched=True)
    build(stock, out, "twobide", second_bide=True)
    build(stock, out, "notz", no_tz=True)
    shutil.rmtree(build(stock, out, "nobide")["bide_dir"])
    build(stock, out, "soon", timer_left_ns=30 * 10**9)
    build(stock, out, "wrongbase", debug_base=BIDE_BASE + 0x2000)
    build(stock, out, "lostbase", debug_base=0x10000000)
    partial = build(stock, out, "partial", split_text=True)
    build(stock, out, "nostate", state_flags=MAP_PRIVATE | MAP_ELF | PROT_READ | PROT_WRITE)
    watch = build(stock, out, "watch", timer_left_ns=2500 * 10**6)

    h, c = base["h"], base["counter"]
    # what a stock pet does to the fake memory, as a shell script for the watch case
    pet = os.path.join(watch["root"], "pet")
    os.makedirs(pet)
    open(os.path.join(pet, "counter.bin"), "wb").write(struct.pack("<I", c + 1))
    open(os.path.join(pet, "token.bin"), "wb").write(token(c + 1, h))
    open(os.path.join(pet, "zero.bin"), "wb").write(b"\0" * 32)
    open(os.path.join(pet, "tzbuf.bin"), "wb").write(tzbuf(PET_ID, token(c + 1, h), value=0x1234ABCE))
    # paths relative to the script: the tree is made on the host and used inside the container
    data_file = "$K/../proc/%d/seg%02d.bin" % (BIDE_PID, watch["data_seg"])
    state = WDT - 0x18000
    # Each change is one write() so the tool never sees half of it. The SCM buffer comes last
    # (on the phone it is written before the token is cleared) so that the tool's snapshot,
    # which is taken when the buffer shows the new token, is the same in every run.
    open(os.path.join(pet, "pet.sh"), "w").write(
        "#!/bin/sh\n# a stock pet as seen from outside: counter+1 and token in place, token cleared, SCM buffer\n"
        "K=$(dirname \"$0\")\nsleep \"$1\"\n"
        "cat $K/counter.bin $K/token.bin | dd of=%s bs=36 seek=%d oflag=seek_bytes conv=notrunc 2>/dev/null\n"
        "sleep 0.3\n"
        "dd if=$K/zero.bin of=%s bs=32 seek=%d oflag=seek_bytes conv=notrunc 2>/dev/null\n"
        "printf '0 1800000000000 700000000000 2 1\\n%d 480000000000 479900000000 2 3\\n' > $K/../proc/%d/timers.txt\n"
        "dd if=$K/tzbuf.bin of=$K/../proc/%d/seg02.bin bs=68 seek=0 conv=notrunc 2>/dev/null\n"
        % (data_file, state + 0x100, data_file, state + 0x104, WDT_TIMER_ID, BIDE_PID, TZ_PID))

    with open(os.path.join(out, "expect.sh"), "w") as f:
        f.write("# from mkfake.py's model (hashlib), not from the tool\n")
        f.write("H8=%s\nHFULL=%s\nHASHED=%d\n" % (h.hex()[:16], h.hex(), base["hashed"]))
        f.write("H8_SEEKFAIL=%s\nHASHED_SEEKFAIL=%d\n" % (base["h_seekfail"].hex()[:16], base["hashed_seekfail"]))
        f.write("BYTES=0x%x\nBYTES_SEEKFAIL=0x%x\n" % (base["nbytes"], base["nbytes_seekfail"]))
        f.write("COUNTER=0x%08x\nCOUNTER1=0x%08x\n" % (c, c + 1))
        f.write("TOK0_8=%s\nTOK1_8=%s\nTOK1_FULL=%s\nTOK16_FULL=%s\n" % (
            token(c, h).hex()[:16], token(c + 1, h).hex()[:16], token(c + 1, h).hex(), token(c + 16, h).hex()))
        f.write("TOK2_FULL=%s\n" % token(c + 2, h).hex())
        f.write("BIDE_PID=%d\nTZ_PA=0x%08x\n" % (BIDE_PID, TZ_BUF_PA))
        f.write("H8_PARTIAL=%s\nHASHED_PARTIAL=%d\n" % (partial["h"].hex()[:16], partial["hashed"]))
    print("fake roots made; H=%s hashed=%d counter=0x%08x" % (h.hex()[:16], base["hashed"], c))


if __name__ == "__main__":
    main()
