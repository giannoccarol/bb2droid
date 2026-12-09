#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
# Copyright The bb2droid Authors
"""Synthetic segment bundles for the host tests of `handoff-loader handoff`.

    mkfake.py <bb10/payload/make-payload.py> <bb10/loader/pack-bundle.py> <work dir>

Writes <work dir>/ow-seg-*.bundle. The "kernel" is 0x404 bytes that only look like a zImage to the
loader (magic at +0x24, the Q20 breadcrumb address block) and start with an ARM stub that stores
r0, r1, r2 and a marker at 0x92000380.. and loops, so that handofftest.py can see the entry state.
The ATAG list is a real one (ATAG_CORE, ATAG_CMDLINE, ATAG_NONE). Every blob is made by
make-payload.py; where make-payload.py would refuse (overlapping destinations, a destination on the
trace object), the header is patched afterwards and its checksum recomputed.

For the TrustZone pet: also ow-hold-tzpet*.blob / ow-hold-tzpet-long.blob (make-payload.py presets hold-tzpet and hold-tzpet-long, and
header variants) and bide-*.txt, files in the format of `tzwdt-state export` with made-up tokens for the
fake bide process of shim.c (pid 1957923, counter 0x1a4 at 0x0806af74, buffer page 0x81ed0000, the
clock of BB2DROID_FAKE_MONO_BASE=1000000000000).

    mkfake.py tzcmp <make-payload.py> <export file> <table dump> [<pets>]

compares a token table the loader wrote (BB2DROID_FAKE_TZ_DUMP of shim.c, or `tabletest tztab`) with
make_tz_table() of make-payload.py for the same export, time left and free words.

For the bide state of a Linux kernel and the initrd segment: also ow-seg-park*.bundle (q20_park= in
the command line), ow-seg-initrd*.bundle (a third segment and ATAG_INITRD2), bide-noh.txt and
bide-badh.txt.

    mkfake.py zcmp <export file> <block dump> [cleared]

compares a Q20Z block the loader wrote (BB2DROID_FAKE_Q20Z_DUMP of shim.c, or `tabletest q20z`) with
q20z_reference() below, which is written from the text of the contract and shares no code with the
loader. "cleared": the dump is what a rehearsal leaves (H zero, the two sums those of the block with H).
"""
import hashlib
import importlib.util
import os
import struct
import subprocess
import sys

PMEM = 0xBFEFB000
KERNEL_AT, ATAGS_AT = 0x92000000, 0x90000100
M32 = 0xFFFFFFFF


def load(path, name):
    sys.dont_write_bytecode = True  # no __pycache__ next to pack-bundle.py (python3 -I ignores the env)
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def fake_zimage(page):
    z = bytearray(0x401)
    code = [0xE28F3FDE,   # add r3, pc, #0x378  -> zImage + 0x380
            0xE5830000,   # str r0, [r3]
            0xE5831004,   # str r1, [r3, #4]
            0xE5832008,   # str r2, [r3, #8]
            0xE3A00A0F,   # mov r0, #0xF000
            0xE583000C,   # str r0, [r3, #12]
            0xEAFFFFFE]   # b .
    struct.pack_into("<%dI" % len(code), z, 0, *code)
    struct.pack_into("<I", z, 0x24, 0x016F2818)
    struct.pack_into("<II", z, 0x30, 0x42303251, 0x220)
    struct.pack_into("<IIII", z, 0x220, 0x50303251, page, ~page & M32, 0xBFEFC000)
    z[0x400] = 0x5A
    return bytes(z)


def fake_atags(cmdline, banks=((0x10000000, 0x90000000),), initrd=None):
    """ATAG_CORE, one ATAG_MEM (size, start) per bank, ATAG_CMDLINE, [ATAG_INITRD2 (start, size)], ATAG_NONE."""
    cmd = cmdline.encode() + b"\0"
    cmd += bytes(-len(cmd) % 4)
    mem = b"".join(struct.pack("<IIII", 4, 0x54410002, size, start) for size, start in banks)
    ird = struct.pack("<IIII", 4, 0x54420005, initrd[0], initrd[1]) if initrd else b""
    return (struct.pack("<IIIII", 5, 0x54410001, 0, 0, 0) + mem +
            struct.pack("<II", 2 + len(cmd) // 4, 0x54410009) + cmd + ird + struct.pack("<II", 0, 0))


def fake_bytes(length, seed):
    """`length` bytes that do not compress to nothing and are the same every time."""
    out = bytearray()
    block = hashlib.sha256(seed).digest()
    while len(out) < length:
        out += block * 512
        block = hashlib.sha256(block).digest()
    return bytes(out[:length])


def q20z_reference(fields, left_ms, cleared=False):
    """The Q20Z block of the contract (park page + 0x400, 0x80 bytes), from the export's key/value pairs:
    +0x00 magic 0x5A303251, +0x04 version 1, +0x08 counter, +0x0C tzbuf_pa, +0x10 period_ms, +0x14 left_ms,
    +0x18 bide pid, +0x1C 0, +0x20..+0x3F H, +0x40 sum of the 32-bit words of the first 0x40 bytes,
    +0x44 its complement, the rest 0."""
    head = struct.pack("<8I", 0x5A303251, 1, int(fields["counter"], 16), int(fields["tzbuf_pa"], 16),
                       int(fields["timer_period_ns"]) // 1000000, left_ms, int(fields["bide_pid"]), 0)
    head += bytes.fromhex(fields["h"])
    assert len(head) == 0x40
    total = sum(struct.unpack("<16I", head)) & M32
    if cleared:
        head = head[:0x20] + bytes(0x20)
    return head + struct.pack("<II", total, ~total & M32) + bytes(0x80 - 0x48)


def zcmp(argv):
    """zcmp <export> <dump> [cleared]: the dump is q20z_reference() of that export and the dump's left_ms."""
    fields = dict(line.split("=", 1) for line in open(argv[0]).read().splitlines())
    dump = open(argv[1], "rb").read()
    cleared = len(argv) > 2 and argv[2] == "cleared"
    if len(dump) != 0x80:
        sys.exit("zcmp: the dump is %d bytes, not 0x80" % len(dump))
    left_ms, = struct.unpack_from("<I", dump, 0x14)
    want = q20z_reference(fields, left_ms, cleared)
    differ = sum(1 for a, b in zip(dump, want) if a != b)
    print("zcmp: %s: counter 0x%08x, buffer 0x%08x, period_ms %d, left_ms %d, pid %d, H %s, sum 0x%08x; "
          "differing bytes against the contract's layout: %d"
          % ("IDENTICAL" if differ == 0 else "DIFFERENT", *struct.unpack_from("<4I", dump, 0x08),
             struct.unpack_from("<I", dump, 0x18)[0], "cleared (rehearsal)" if cleared else "present",
             struct.unpack_from("<I", dump, 0x40)[0], differ))
    sys.exit(0 if differ == 0 else 1)


BIDE_PID, BIDE_BASE, BIDE_COUNTER, BIDE_VA, TZBUF = 1957923, 0x08052000, 0x1A4, 0x0806AF74, 0x81ED0000
MONO_BASE = 1000 * 10**9          # flow.sh: BB2DROID_FAKE_MONO_BASE
PERIOD = 480 * 10**9


def fake_token(number):
    return hashlib.sha256(b"handoff-loader host test token %08x" % number).digest()


def export_lines(tokens=16, left_s=450, counter=BIDE_COUNTER, pid=BIDE_PID, tzbuf=TZBUF, check="MATCH",
                 found=1, counter_va=BIDE_VA, period=PERIOD):
    """The lines of `tzwdt-state export` (tzwdt-state.c: same keys, same order), as a list of (key, value)."""
    lines = [("tzwdt_export", "1"), ("time_epoch", "1796307000"), ("mono_ns", "%d" % MONO_BASE),
             ("bide_pid", "%d" % pid), ("bide_base", "0x%08x" % BIDE_BASE), ("counter", "0x%08x" % counter),
             ("counter_va", "0x%08x" % counter_va), ("h", hashlib.sha256(b"handoff-loader host test H").hexdigest()),
             ("h_entries", "311"), ("h_hashed", "300"), ("h_seek_skipped", "11"), ("timer_found", "%d" % found),
             ("timer_period_ns", "%d" % period), ("timer_left_ns", "%d" % (left_s * 10**9)),
             ("timer_expiry_clock_ns", "%d" % (MONO_BASE + left_s * 10**9)), ("next_pet_epoch", "1796307450"),
             ("tzbuf_check", check)]
    if check != "UNAVAILABLE":
        lines += [("tzbuf_pa", "0x%08x" % tzbuf),
                  ("tzbuf_words", "0xc,0xc,0x1,0x0003f840,0x%08x,0x20" % counter), ("tzbuf_status", "0x0"),
                  ("tzbuf_value", "0x00000001")]
    lines.append(("tokens", "%d" % tokens))
    lines += [("token.0x%08x" % (counter + 1 + i), fake_token(counter + 1 + i).hex()) for i in range(tokens)]
    lines.append(("end", "1"))
    return lines


def export_text(lines):
    return "".join("%s=%s\n" % line for line in lines).encode()


def tz_files(make_payload, mb, work):
    def put(name, data):
        with open(os.path.join(work, name), "wb") as handle:
            handle.write(data)

    def blob(name, preset):
        path = os.path.join(work, name)
        subprocess.run([sys.executable, "-I", make_payload, "build", "--preset", preset, "--pmem-base", "0x%x" % PMEM,
                        "--run-id", "0x1203a101", "-o", path], check=True, stdout=subprocess.DEVNULL)
        return open(path, "rb").read()

    t1 = blob("ow-hold-tzpet.blob", "hold-tzpet")
    blob("ow-hold-tzpet-long.blob", "hold-tzpet-long")

    def variant(name, offset, value):
        out = bytearray(t1)
        struct.pack_into("<I", out, offset, value)
        struct.pack_into("<I", out, mb.O_SUM, mb.blob_sum(out))
        put("ow-hold-tzpet-%s.blob" % name, bytes(out))

    flags, = struct.unpack_from("<I", t1, 0x20)
    variant("v1flag", 0x0C, 1)                   # F_TZ_PET in a version 1 header
    variant("noflag", 0x20, flags & ~0x80)       # version 2 without the flag: a version 1 blob
    variant("deny8", 0x88, 8)
    variant("winodd", 0x178, 0x81CC5800)
    variant("wintz", 0x17C, 0x8F7FFFFF)          # the window runs into TrustZone RAM
    variant("count0", 0xBC, 0x100000)
    variant("count25", 0xBC, 0x100019)
    variant("nocap", 0xBC, 0x000001)
    variant("kpss0", 0x24, 0)
    variant("win1", 0x17C, 0x81CC5FFF)           # a window of one page, not the export's

    good = export_lines()
    put("bide-ok.txt", export_text(good))
    put("bide-30.txt", export_text(export_lines(tokens=30)))
    put("bide-4.txt", export_text(export_lines(tokens=4)))
    put("bide-nofirst.txt", export_text(good[1:]))
    put("bide-noend.txt", export_text(good[:-1]))
    put("bide-cut.txt", export_text(good)[:-40])
    put("bide-repeat.txt", export_text(good[:6] + [good[5]] + good[6:]))
    put("bide-noeq.txt", export_text(good[:-1]) + b"this line has no equals sign\nend=1\n")
    put("bide-empty.txt", b"")
    put("bide-big.txt", export_text(good[:-1]) + b"filler=" + b"x" * 0x4000 + b"\nend=1\n")
    put("bide-mismatch.txt", export_text(export_lines(check="MISMATCH")))
    put("bide-unavailable.txt", export_text(export_lines(check="UNAVAILABLE")))
    put("bide-verified.txt", export_text(export_lines(check="VERIFIED-H")))  # fork: tzwdt-state --verified-h
    put("bide-notimer.txt", export_text(export_lines(found=0)))
    put("bide-nova.txt", export_text([line for line in good if line[0] != "counter_va"]))  # an older tzwdt-state
    put("bide-gap.txt", export_text([line for line in good if line[0] != "token.0x%08x" % (BIDE_COUNTER + 5)]))
    put("bide-skip.txt", export_text([("token.0x%08x" % (BIDE_COUNTER + 17), line[1])
                                      if line[0] == "token.0x%08x" % (BIDE_COUNTER + 5) else line for line in good]))
    put("bide-from2.txt", export_text([line for line in export_lines(tokens=17)
                                       if line[0] != "token.0x%08x" % (BIDE_COUNTER + 1)][:-1]
                                      ).replace(b"tokens=17", b"tokens=16") + b"end=1\n")  # starts at counter + 2
    put("bide-shorttoken.txt", export_text([(line[0], line[1][:62]) if line[0] == "token.0x%08x" % (BIDE_COUNTER + 3)
                                            else line for line in good]))
    put("bide-pid.txt", export_text(export_lines(pid=BIDE_PID + 1)))
    put("bide-va.txt", export_text(export_lines(counter_va=BIDE_VA + 4)))
    put("bide-oldcounter.txt", export_text(export_lines(counter=BIDE_COUNTER - 1)))
    put("bide-left300.txt", export_text(export_lines(left_s=300)))
    put("bide-overdue.txt", export_text(export_lines(left_s=-5)))
    put("bide-far.txt", export_text(export_lines(left_s=500)))
    put("bide-bufodd.txt", export_text(export_lines(tzbuf=TZBUF + 0x800)))
    put("bide-bufout.txt", export_text(export_lines(tzbuf=0x8EC00000)))   # QNX sysram, not the blob's window
    put("bide-buflow.txt", export_text(export_lines(tzbuf=0x81CC4000)))
    put("bide-bufelse.txt", export_text(export_lines(tzbuf=0x81ED1000)))  # in the window, not bide's page
    # the Q20Z block needs the "h" line
    put("bide-noh.txt", export_text([line for line in good if line[0] != "h"]))
    put("bide-badh.txt", export_text([(line[0], line[1][:63] + "x") if line[0] == "h" else line for line in good]))
    put("bide-shorth.txt", export_text([(line[0], line[1][:62]) if line[0] == "h" else line for line in good]))
    put("bide-bufdst.txt", export_text(export_lines(tzbuf=0x92000000)))   # on the kernel's destination
    print("mkfake.py: TrustZone pet blobs (t1 %d bytes) and bide state files written to %s" % (len(t1), work))


def tzcmp(argv):
    """tzcmp <make-payload.py> <export> <dump> [<pets>]: the dump is make_tz_table() of that export."""
    mk = load(argv[0], "make_payload")
    buf_pa, counter0, tokens, fields = mk.parse_export(open(argv[1]).read())
    dump = open(argv[2], "rb").read()
    if len(dump) != 0x400:
        sys.exit("tzcmp: the dump is %d bytes, not 0x400" % len(dump))
    count, left_ms, info0, info1 = (struct.unpack_from("<I", dump, at)[0] for at in (0x04, 0x14, 0x18, 0x1C))
    want = mk.make_tz_table(buf_pa, counter0, tokens[:24], left_ms, (info0, info1))
    differ = sum(1 for a, b in zip(dump, want) if a != b)
    pets = int(argv[3]) if len(argv) > 3 else 1
    ok = (differ == 0 and count == min(len(tokens), 24) and count >= pets and
          info0 == int(fields["counter"], 16))
    print("tzcmp: %s: %d token(s) from counter 0x%08x, buffer 0x%08x, left_ms %d, free words 0x%08x,%d, "
          "checksum 0x%08x; differing bytes against make_tz_table(): %d"
          % ("IDENTICAL" if ok else "DIFFERENT", count, counter0, buf_pa, left_ms, info0, info1,
             struct.unpack_from("<I", dump, 0x10)[0], differ))
    sys.exit(0 if ok else 1)


def main():
    if sys.argv[1] == "tzcmp":
        tzcmp(sys.argv[2:])
    if sys.argv[1] == "zcmp":
        zcmp(sys.argv[2:])
    make_payload, mkbundle_path, work = sys.argv[1:4]
    mb = load(mkbundle_path, "mkbundle")

    def put(name, data):
        path = os.path.join(work, name)
        open(path, "wb").write(data)
        return path

    def blob(name, segs, extra=()):
        path = os.path.join(work, name)
        command = [sys.executable, "-I", make_payload, "build", "--preset", "kernel", "--pmem-base", "0x%x" % PMEM,
                   "--run-id", "0x12030801", "-o", path] + list(extra)
        for dst, file in segs:
            command += ["--seg", "0x%x:%s" % (dst, file)]
        subprocess.run(command, check=True, stdout=subprocess.DEVNULL)
        return path

    def bundle(name, blob_path, files):
        data = mb.build(blob_path, files)
        put(name, data)
        return data

    def reheader(blob_bytes, patch):
        out = bytearray(blob_bytes)
        patch(out)
        struct.pack_into("<I", out, mb.O_SUM, mb.blob_sum(out))
        return bytes(out)

    z = put("ow-seg-zimage.bin", fake_zimage(PMEM + 0x1000))
    a = put("ow-seg-atags.bin", fake_atags("nosmp q20_wdt=deadman q20_ramcon=0x40000@0x%X" % (PMEM + 0x40000)))
    good_blob = blob("ow-seg.blob", [(KERNEL_AT, z), (ATAGS_AT, a)])
    good = bundle("ow-seg-ok.bundle", good_blob, [z, a])
    blob_len = len(open(good_blob, "rb").read())

    # --- address mismatches (the files are consistent, they point at another object)
    z_bad = put("ow-seg-zimage-bad.bin", fake_zimage(PMEM + 0x2000))
    bundle("ow-seg-crumb.bundle", blob("ow-seg-t.blob", [(KERNEL_AT, z_bad), (ATAGS_AT, a)]), [z_bad, a])
    half = bytearray(fake_zimage(PMEM + 0x1000))
    struct.pack_into("<I", half, 0x228, 0)
    z_half = put("ow-seg-zimage-half.bin", bytes(half))
    bundle("ow-seg-crumbhalf.bundle", blob("ow-seg-t.blob", [(KERNEL_AT, z_half), (ATAGS_AT, a)]), [z_half, a])
    z_plain = put("ow-seg-zimage-plain.bin", bytes(0x30) + b"\xff" * 0x200)
    bundle("ow-seg-nozimage.bundle", blob("ow-seg-t.blob", [(KERNEL_AT, z_plain), (ATAGS_AT, a)]), [z_plain, a])
    for name, cmdline in (("ramcon", "nosmp q20_ramcon=0x40000@0x%X" % (PMEM + 0x41000)),
                          ("ramconbig", "q20_ramcon=0x80000@0x%X" % (PMEM + 0x40000)),
                          ("ramconlast", "q20_ramcon=0x40000@0x%X q20_ramcon=0x40000@0xBFF00000" % (PMEM + 0x40000)),
                          ("ramconoff", "nosmp q20_ramcon=0"),
                          ("noramcon", "nosmp xq20_ramcon=0x40000@0x%X" % (PMEM + 0x40000)),
                          ("ramconk", "q20_ramcon=256K@0x%X console=null" % (PMEM + 0x40000))):
        a_other = put("ow-seg-atags-%s.bin" % name, fake_atags(cmdline))
        bundle("ow-seg-%s.bundle" % name, blob("ow-seg-t.blob", [(KERNEL_AT, z), (ATAGS_AT, a_other)]), [z, a_other])
    # --- the memory banks against CPU1's park page: the device's two banks leave the
    # preservedmem tail out; a bank up to 0xbfffffff covers it; a list without banks proves nothing
    ramcon = "nosmp q20_ramcon=0x40000@0x%X" % (PMEM + 0x40000)
    for name, banks in (("twobanks", ((0x2F100000, 0x90000000), (0x40000000, 0xC0000000))),
                        ("membank", ((0x30000000, 0x90000000),)), ("nomem", ())):
        a_other = put("ow-seg-atags-%s.bin" % name, fake_atags(ramcon, banks))
        bundle("ow-seg-%s.bundle" % name, blob("ow-seg-t.blob", [(KERNEL_AT, z), (ATAGS_AT, a_other)]), [z, a_other])
    a_none = put("ow-seg-atags-none.bin", b"\x11" * 64)
    bundle("ow-seg-noatags.bundle", blob("ow-seg-t.blob", [(KERNEL_AT, z), (ATAGS_AT, a_none)]), [z, a_none])
    bundle("ow-seg-r2.bundle", blob("ow-seg-t.blob", [(KERNEL_AT, z), (ATAGS_AT + 0x100, a)]), [z, a])  # nothing at r2

    # --- damage
    flipped = bytearray(good)
    flipped[blob_len + 0x300] ^= 1
    put("ow-seg-sum.bundle", bytes(flipped))
    flipped = bytearray(good)
    flipped[len(good) - 12] ^= 0x80
    put("ow-seg-sum2.bundle", bytes(flipped))
    put("ow-seg-short.bundle", good[:-4])
    put("ow-seg-long.bundle", good + bytes(4))
    put("ow-seg-nodata.bundle", good[:blob_len])
    flipped = bytearray(good)
    flipped[mb.O_SEG + 4] ^= 4                      # a length in the header: the blob checksum catches it
    put("ow-seg-hdr.bundle", bytes(flipped))

    # --- overlap
    def overlap(out):                                # segment 1 moved onto segment 0
        struct.pack_into("<I", out, mb.O_SEG + 16, KERNEL_AT + 0x100)
        struct.pack_into("<I", out, mb.O_R2, KERNEL_AT + 0x100)
    put("ow-seg-dstdst.bundle", reheader(good[:blob_len], overlap) + good[blob_len:])

    def on_object(out):                              # segment 1 onto the ram_console
        struct.pack_into("<I", out, mb.O_SEG + 16, PMEM + 0x40000)
        struct.pack_into("<I", out, mb.O_R2, PMEM + 0x40000)
    put("ow-seg-onobject.bundle", reheader(good[:blob_len], on_object) + good[blob_len:])

    def entry_inside(out):                           # the entry is not the first byte of a segment
        struct.pack_into("<I", out, mb.O_ENTRY, KERNEL_AT + 4)
    put("ow-seg-entry.bundle", reheader(good[:blob_len], entry_inside) + good[blob_len:])

    def nine(out):
        struct.pack_into("<I", out, mb.O_NSEG, 9)
    put("ow-seg-nine.bundle", reheader(good[:blob_len], nine) + good[blob_len:])
    # The default fake layout puts the first buffer at 0x90901000: a destination there makes the
    # loader go on to the next buffer.
    bundle("ow-seg-own.bundle", blob("ow-seg-t.blob", [(0x9090A000, z), (ATAGS_AT, a)], ["--entry", "0x9090A000"]), [z, a])
    blob("ow-seg-entryonly.blob", [], ["--entry-only"])

    # --- q20_park= of the command line against --park-base (flow.sh: bff7b000)
    for name, word in (("park", "q20_park=0xBFF7B000"), ("parkbad", "q20_park=0xBFF7C000"),
                       ("parkmal", "q20_park=here"), ("parklast", "q20_park=0xBFF7B000 q20_park=0xBFF7C000"),
                       ("parktail", "q20_park=0xBFF7B000x")):
        a_other = put("ow-seg-atags-%s.bin" % name, fake_atags(ramcon + " " + word))
        bundle("ow-seg-%s.bundle" % name, blob("ow-seg-t.blob", [(KERNEL_AT, z), (ATAGS_AT, a_other)]), [z, a_other])
    # --- an initrd as a third segment. 1,372,264 bytes is the size of a real
    # LineageOS ramdisk.img; "big" fills the bundle to the loader's limit of 12 MiB.
    INITRD_AT = 0x93000000
    cmd3 = ramcon + " q20_park=0xBFF7B000"
    r = put("ow-seg-initrd.bin", fake_bytes(1372264, b"handoff-loader host test initrd"))

    def three(name, initrd_path, tag, dst=INITRD_AT, files=3):
        a3 = put("ow-seg-atags-%s.bin" % name, fake_atags(cmd3, initrd=tag))
        segs = [(KERNEL_AT, z), (ATAGS_AT, a3), (dst, initrd_path)][:files]
        return bundle("ow-seg-%s.bundle" % name, blob("ow-seg-t.blob", segs), [path for _, path in segs])

    three("initrd", r, (INITRD_AT, 1372264))
    three("initrdsize", r, (INITRD_AT, 1372260))               # the tag is four bytes short of the segment
    three("initrdaddr", r, (INITRD_AT + 0x1000, 1372264))      # the tag names another start
    three("initrdnoseg", r, (INITRD_AT, 1372264), files=2)     # the tag, but nobody places the bytes
    three("initrdnotag", r, None)                              # a third segment the kernel is not told about
    three("initrdkernel", r, (KERNEL_AT, 0x401))               # the tag names the kernel's own segment
    base = len(three("initrdbig", r, (INITRD_AT, 1372264))) - ((1372264 + 3) & ~3)
    room = mb.BUNDLE_MAX - base                                # what is left for the initrd at the limit
    a_len = len(fake_atags(cmd3, initrd=(INITRD_AT, room)))
    assert a_len == len(fake_atags(cmd3, initrd=(INITRD_AT, 1372264)))
    big = put("ow-seg-initrd-big.bin", fake_bytes(room, b"handoff-loader host test big initrd"))
    assert len(three("initrdbig", big, (INITRD_AT, room))) == mb.BUNDLE_MAX
    over = put("ow-seg-initrd-over.bin", fake_bytes(room + 4, b"handoff-loader host test big initrd"))
    three_blob = blob("ow-seg-t.blob", [(KERNEL_AT, z), (ATAGS_AT, put("ow-seg-atags-over.bin",
                      fake_atags(cmd3, initrd=(INITRD_AT, room + 4)))), (INITRD_AT, over)])
    data = open(three_blob, "rb").read()                        # pack-bundle.py refuses to build this one
    for path in (z, os.path.join(work, "ow-seg-atags-over.bin"), over):
        body = open(path, "rb").read()
        data += body + bytes(-len(body) % 4)
    put("ow-seg-initrdover.bundle", data)
    os.remove(big)
    os.remove(over)
    print("mkfake.py: initrd bundles: 3 segments, %d bytes; at the limit the initrd is %d bytes (0x%x)" %
          (len(open(os.path.join(work, "ow-seg-initrd.bundle"), "rb").read()), room, room))
    tz_files(make_payload, mb, work)
    print("mkfake.py: bundles written to %s (good bundle %d bytes, blob part %d)" % (work, len(good), blob_len))


if __name__ == "__main__":
    main()
