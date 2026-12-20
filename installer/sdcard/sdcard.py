#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
# Copyright The bb2droid Authors
#
# Layout and write plan for the microSD card that holds Android on the BlackBerry Classic.
# Standard library only (Python 3.8 or later).
#
# This tool never writes to a card. It (1) computes and checks the MBR layout for a card
# size, (2) makes a plan (plan.json) of which MiB ranges of the card get which bytes, and
# (3) emits one range ("run") of the plan on standard output. The card in the phone is
# written by the installer (installer/bb2droid), which imports this file for the plan and
# streams each run to the phone-side writer installer/phone/card.sh. sdcard-write.sh applies
# a plan to an ordinary file (tests, card image files).
#
# Layout (must agree with rootdir/etc/fstab.classic in the device tree)
#   MBR
#   MiB 1 to 3                      the firmware area, outside every partition: the phone's own
#                                    Wi-Fi, Bluetooth and GPU files, put there on the phone by the
#                                    installer (installer/phone/firmware.sh) and read by Android
#                                    at boot. No run of a plan writes here
#   p1  FAT32 LBA (0x0C)  256 MiB   the partition BB10 reads. BB10 reading the card at the
#                                    moment of the handoff is what keeps the card's supply
#                                    rails on
#   p2  Linux (0x83)      system    size of the image (3 GiB)
#   p3  Linux (0x83)      vendor    size of the image (256 MiB)
#   p4  Linux (0x83)      userdata  the rest. Its first MiB is written as zeros, so that
#                                    Android formats it on first boot
#
# Not sending empty blocks (sparse mode), and when that is safe
#   The zero blocks of a raw ext4 image cannot simply be skipped: a block that is allocated
#   but all zero (a file of zeros, a bitmap, an inode table) would keep whatever the card
#   held before. So the ext4 block bitmaps are read and
#       ranges to write = ranges with a non-zero byte
#                         + blocks the bitmaps mark as allocated
#                         + the bitmaps and inode tables of every group
#   (in units of 1 MiB). Only ranges that are neither allocated nor non-zero are skipped. An
#   image whose bitmaps cannot be interpreted (block size other than 4 KiB, meta_bg, no
#   magic) is written whole, and --mode full always writes everything.
#   Check: verify-sparse applies the plan to a target filled with garbage and runs
#   e2fsck -fn on it (inside the build container).
#
# Usage
#   sdcard.py layout --card-bytes N | --card-mib M
#   sdcard.py plan   --card-bytes N --system system.img --vendor vendor.img -o plan.json [--mode sparse|full]
#   sdcard.py show   plan.json            summary of the plan, amount to send, time estimate
#   sdcard.py runs   plan.json            one line per run: "<id> <dev_mib> <mib> <crc> <bytes> <sha256> <what>"
#   sdcard.py info   plan.json            one line: "<card_bytes> <card_mib> <runs> <MiB to send> <mode>"
#   sdcard.py emit   plan.json <id>       the bytes of that run on standard output (exit code 3 if the sha256 differs from the plan)
#   sdcard.py apply  plan.json <file>     apply every run to a file (for tests and for making a card image file)
#   sdcard.py verify-file plan.json <file>   compare every run of the plan with the file (reading only)
#   sdcard.py verify-sparse plan.json     apply to a garbage-filled target, e2fsck -fn per partition, compare allocated
#                                         blocks (needs e2fsprogs)
#   sdcard.py selftest                    self-test of the MBR, FAT32, cksum and layout checks
import argparse
import hashlib
import json
import os
import struct
import subprocess
import sys
import time
import zlib

MIB = 1 << 20
SECTOR = 512
VERSION = 1
DISK_SIGNATURE = 0x51323041          # "A02Q". A fixed value, the same on every card (not a device or card identifier)
FAT_VOLUME_ID = 0x51323001
FAT_LABEL = b'Q20BB10    '
MARKER_NAME = b'SDCARD   TXT'
# The firmware area: FIRMWARE_AREA_MIB MiB from MiB FIRMWARE_AREA_START, between the first MiB (the
# partition table) and p1. Every card of this layout has it, because p1 starts at the first 4 MiB
# boundary; check_layout() keeps it so.
FIRMWARE_AREA_START = 1
FIRMWARE_AREA_MIB = 3


def die(msg):
    sys.stderr.write('sdcard: ' + msg + '\n')
    sys.exit(1)


# ---------------------------------------------------------------------------
# POSIX cksum (the same value as the cksum command of QNX, macOS and Linux), computed with
# zlib.crc32 (the reflected form) by reversing the bits.
# ---------------------------------------------------------------------------
_REV8 = bytes(int('{:08b}'.format(i)[::-1], 2) for i in range(256))


def _rev32(v):
    return int('{:032b}'.format(v)[::-1], 2)


class PosixCksum:
    def __init__(self):
        self._c = 0xFFFFFFFF      # start value that corresponds to a zlib internal register of 0
        self.n = 0

    def update(self, data):
        self._c = zlib.crc32(data.translate(_REV8), self._c)
        self.n += len(data)

    def value(self):
        c, n = self._c, self.n
        tail = bytearray()
        while n:
            tail.append(n & 0xFF)
            n >>= 8
        c = zlib.crc32(bytes(tail).translate(_REV8), c)
        return _rev32(c ^ 0xFFFFFFFF) ^ 0xFFFFFFFF


# ---------------------------------------------------------------------------
# Layout
# ---------------------------------------------------------------------------
def make_layout(card_bytes, system_bytes, vendor_bytes, fat_mib=256, align_mib=4, tail_reserve_mib=4):
    if card_bytes % SECTOR:
        die('card size %d is not a multiple of 512' % card_bytes)
    card_mib = card_bytes // MIB                   # a tail of less than 1 MiB is not used
    for name, b in (('system', system_bytes), ('vendor', vendor_bytes)):
        if b % MIB:
            die('size %d of the %s image is not a multiple of 1 MiB' % (b, name))

    def up(v):
        return (v + align_mib - 1) // align_mib * align_mib
    parts = []
    cur = align_mib                                # p1 starts at the first alignment boundary (the gap after the MBR stays empty)
    for n, ptype, name, mib in ((1, 0x0C, 'bb10-fat32', fat_mib),
                                (2, 0x83, 'system', system_bytes // MIB),
                                (3, 0x83, 'vendor', vendor_bytes // MIB)):
        start = up(cur)
        parts.append({'n': n, 'type': ptype, 'name': name, 'start_mib': start, 'mib': up(mib), 'content_mib': mib})
        cur = start + up(mib)
    start = up(cur)
    end = (card_mib - tail_reserve_mib) // align_mib * align_mib
    parts.append({'n': 4, 'type': 0x83, 'name': 'userdata', 'start_mib': start, 'mib': end - start, 'content_mib': 1})
    for p in parts:
        p['start_lba'] = p['start_mib'] * MIB // SECTOR
        p['sectors'] = p['mib'] * MIB // SECTOR
    lay = {'card_bytes': card_bytes, 'card_mib': card_mib, 'align_mib': align_mib,
           'tail_reserve_mib': tail_reserve_mib, 'fat_mib': fat_mib, 'partitions': parts}
    errs = check_layout(lay)
    if errs:
        die('layout check failed:\n  ' + '\n  '.join(errs))
    return lay


def check_layout(lay):
    """Check alignment, overlap and bounds of a layout. Returns a list of error strings."""
    errs = []
    a = lay['align_mib']
    card_sectors = lay['card_bytes'] // SECTOR
    prev_end = 1                                   # sector 0 is the MBR
    ps = lay['partitions']
    if [p['n'] for p in ps] != [1, 2, 3, 4]:
        errs.append('there must be exactly four partitions, p1 to p4')
    for p in ps:
        s, n = p['start_lba'], p['sectors']
        if s != p['start_mib'] * 2048 or n != p['mib'] * 2048:
            errs.append('p%d: LBA and MiB values disagree' % p['n'])
        if p['start_mib'] % a:
            errs.append('p%d: start %d MiB is not aligned to %d MiB' % (p['n'], p['start_mib'], a))
        if p['mib'] % a:
            errs.append('p%d: size %d MiB is not a multiple of %d MiB' % (p['n'], p['mib'], a))
        if n <= 0:
            errs.append('p%d: size is zero or negative (the card is too small)' % p['n'])
        if s < prev_end:
            errs.append('p%d: overlaps the previous partition (or the MBR)' % p['n'])
        if s + n > card_sectors:
            errs.append('p%d: extends past the end of the card (%d sectors)' % (p['n'], card_sectors))
        if s + n > 0xFFFFFFFF:
            errs.append('p%d: exceeds the 32-bit LBA limit of the MBR' % p['n'])
        if p['content_mib'] > p['mib']:
            errs.append('p%d: content (%d MiB) is larger than the partition (%d MiB)' % (p['n'], p['content_mib'], p['mib']))
        prev_end = s + n
    if ps and ps[0]['type'] != 0x0C:
        errs.append('p1 must be FAT32 LBA (0x0C), which BB10 reads')
    if ps and ps[0]['start_mib'] < FIRMWARE_AREA_START + FIRMWARE_AREA_MIB:
        errs.append('p1 starts inside the firmware area (MiB %d to %d)'
                    % (FIRMWARE_AREA_START, FIRMWARE_AREA_START + FIRMWARE_AREA_MIB - 1))
    if len(ps) == 4 and ps[3]['mib'] < 1024:
        errs.append('userdata is smaller than 1 GiB (%d MiB)' % ps[3]['mib'])
    return errs


def make_mbr(lay):
    b = bytearray(SECTOR)
    struct.pack_into('<I', b, 0x1B8, DISK_SIGNATURE)
    for i, p in enumerate(lay['partitions']):
        # The CHS fields hold the conventional "use LBA" value (FE FF FF). No partition is
        # marked bootable.
        struct.pack_into('<B3sB3sII', b, 0x1BE + 16 * i, 0, b'\xfe\xff\xff', p['type'], b'\xfe\xff\xff',
                         p['start_lba'], p['sectors'])
    b[510:512] = b'\x55\xaa'
    return bytes(b)


def parse_mbr(b):
    if b[510:512] != b'\x55\xaa':
        return None
    out = []
    for i in range(4):
        st, _c0, t, _c1, lba, n = struct.unpack_from('<B3sB3sII', b, 0x1BE + 16 * i)
        out.append({'n': i + 1, 'status': st, 'type': t, 'start_lba': lba, 'sectors': n})
    return out


# ---------------------------------------------------------------------------
# FAT32 (p1). Only the metadata is generated: the reserved area, both FATs and the clusters
# of the root directory and of the marker file. The rest of the data area is not written
# (old contents of free clusters do no harm, since the FAT does not refer to them).
# ---------------------------------------------------------------------------
def fat32_geometry(total_sectors):
    mib = total_sectors * SECTOR // MIB
    spc = 1 if mib <= 64 else 2 if mib <= 128 else 4 if mib <= 256 else 8
    nfats = 2
    # The reserved sectors are padded so that the data area starts on a 1 MiB boundary. The
    # FAT size is first taken generously (Microsoft's formula).
    rsvd = 32
    fatsz = -(-(total_sectors - rsvd) // ((256 * spc + nfats) // 2))
    first_data = rsvd + nfats * fatsz
    pad = -first_data % 2048
    rsvd += pad
    first_data += pad
    clusters = (total_sectors - first_data) // spc
    if clusters < 65525:
        die('FAT32 cluster count %d is below 65525 (make p1 larger)' % clusters)
    if clusters + 2 > fatsz * SECTOR // 4:
        die('FAT size calculation error')
    return {'spc': spc, 'nfats': nfats, 'rsvd': rsvd, 'fatsz': fatsz, 'first_data': first_data, 'clusters': clusters}


def make_fat32_meta(part_start_lba, total_sectors, marker_text):
    g = fat32_geometry(total_sectors)
    spc, rsvd, fatsz = g['spc'], g['rsvd'], g['fatsz']
    csize = spc * SECTOR
    marker = marker_text.encode('ascii')
    if len(marker) > csize:
        die('the marker file is larger than one cluster')
    meta_sectors = g['first_data'] + 2 * spc            # cluster 2 (root), 3 (marker file)
    img = bytearray(meta_sectors * SECTOR)
    bs = bytearray(SECTOR)
    bs[0:3] = b'\xeb\x58\x90'
    bs[3:11] = b'MSDOS5.0'
    struct.pack_into('<HBHBHHBHHHII', bs, 11, SECTOR, spc, rsvd, g['nfats'], 0, 0, 0xF8, 0, 63, 255,
                     part_start_lba, total_sectors)
    struct.pack_into('<IHHIHH12sBBBI11s8s', bs, 36, fatsz, 0, 0, 2, 1, 6, b'\0' * 12, 0x80, 0, 0x29,
                     FAT_VOLUME_ID, FAT_LABEL, b'FAT32   ')
    bs[510:512] = b'\x55\xaa'
    fsi = bytearray(SECTOR)
    struct.pack_into('<I', fsi, 0, 0x41615252)
    struct.pack_into('<III', fsi, 484, 0x61417272, g['clusters'] - 2, 4)
    struct.pack_into('<I', fsi, 508, 0xAA550000)
    for base in (0, 6):                                  # main boot sector and its backup
        img[base * SECTOR:(base + 1) * SECTOR] = bs
        img[(base + 1) * SECTOR:(base + 2) * SECTOR] = fsi
        img[(base + 2) * SECTOR + 510:(base + 2) * SECTOR + 512] = b'\x55\xaa'
    fat = struct.pack('<IIII', 0x0FFFFFF8, 0x0FFFFFFF, 0x0FFFFFFF, 0x0FFFFFFF)
    for i in range(g['nfats']):
        o = (rsvd + i * fatsz) * SECTOR
        img[o:o + len(fat)] = fat
    root = g['first_data'] * SECTOR
    # Date and time are a fixed value (2026-12-04 00:00), so that the same input gives the
    # same bytes.
    d, t = ((2026 - 1980) << 9) | (12 << 5) | 4, 0
    img[root:root + 32] = struct.pack('<11sB10sHHHI', FAT_LABEL, 0x08, b'\0' * 10, t, d, 0, 0)
    img[root + 32:root + 64] = struct.pack('<11sBBBHHHHHHHI', MARKER_NAME, 0x20, 0, 0, t, d, d, 0, t, d, 3, len(marker))
    img[root + csize:root + csize + len(marker)] = marker
    return bytes(img), g


# ---------------------------------------------------------------------------
# ext4: decide, in units of 1 MiB, which ranges must be written
# ---------------------------------------------------------------------------
def ext4_must_units(f, size):
    """(units, info). units is the set of MiB numbers that must be written; (None, reason) if
    the image cannot be interpreted."""
    f.seek(1024)
    sb = f.read(1024)
    if len(sb) < 1024 or struct.unpack_from('<H', sb, 0x38)[0] != 0xEF53:
        return None, 'no ext4 magic'
    blocks_lo, = struct.unpack_from('<I', sb, 4)
    first_data, log_bs = struct.unpack_from('<II', sb, 0x14)
    bpg, = struct.unpack_from('<I', sb, 0x20)
    ipg, = struct.unpack_from('<I', sb, 0x28)
    inode_size, = struct.unpack_from('<H', sb, 0x58)
    incompat, ro_compat = struct.unpack_from('<II', sb, 0x60)
    desc_size, = struct.unpack_from('<H', sb, 0xFE)
    blocks_hi, = struct.unpack_from('<I', sb, 0x150)
    bs = 1024 << log_bs
    if bs != 4096:
        return None, 'block size %d (only 4096 is handled)' % bs
    if incompat & 0x10:
        return None, 'meta_bg'
    is64 = bool(incompat & 0x80)
    dsz = desc_size if is64 and desc_size >= 64 else 32
    blocks = blocks_lo | ((blocks_hi << 32) if is64 else 0)
    if blocks * bs > size:
        return None, 'the file system (%d blocks) is larger than the image (%d bytes)' % (blocks, size)
    groups = -(-(blocks - first_data) // bpg)
    itb = -(-(ipg * inode_size) // bs)
    f.seek((first_data + 1) * bs)
    gdt = f.read(groups * dsz)
    per = MIB // bs
    units = set()
    alloc_blocks = 0
    uninit = 0

    def mark(blk, n=1):
        for b in range(blk, blk + n):
            units.add(b // per)
    mark(0, first_data + 1 + -(-(groups * dsz) // bs))           # superblock and group descriptors
    for g in range(groups):
        d = gdt[g * dsz:(g + 1) * dsz]
        bbm, ibm, itab = struct.unpack_from('<III', d, 0)
        flags, = struct.unpack_from('<H', d, 18)
        if is64 and dsz >= 64:
            h1, h2, h3 = struct.unpack_from('<III', d, 0x20)
            bbm |= h1 << 32
            ibm |= h2 << 32
            itab |= h3 << 32
        for x, n in ((bbm, 1), (ibm, 1), (itab, itb)):
            if x <= 0 or x + n > blocks:
                return None, 'metadata block number of group %d is out of range' % g
            mark(x, n)
        start = first_data + g * bpg
        count = min(bpg, blocks - start)
        if flags & 0x2:                                           # BLOCK_UNINIT: the kernel computes the bitmap and does not read the one on disk
            uninit += 1
            continue
        f.seek(bbm * bs)
        bm = f.read(bs)
        for byte_i in range(-(-count // 8)):
            v = bm[byte_i]
            if not v:
                continue
            for bit in range(8):
                if v & (1 << bit) and byte_i * 8 + bit < count:
                    units.add((start + byte_i * 8 + bit) // per)
                    alloc_blocks += 1
    info = {'blocks': blocks, 'groups': groups, 'groups_block_uninit': uninit, 'allocated_blocks': alloc_blocks,
            'inode_table_blocks_per_group': itb, 'desc_size': dsz,
            'features': 'incompat=0x%x ro_compat=0x%x' % (incompat, ro_compat)}
    return units, info


def nonzero_units(f, size):
    """The set of MiB numbers that contain a non-zero byte."""
    out = set()
    f.seek(0)
    zero = bytes(MIB)
    i = 0
    while True:
        b = f.read(MIB)
        if not b:
            break
        if b != zero[:len(b)]:
            out.add(i)
        i += 1
    return out


def units_to_runs(units, gap, cap):
    """Sorted MiB numbers -> [(start, count)]. Gaps of at most `gap` are bridged (the real
    image content is written there) and runs are cut at `cap`."""
    runs = []
    for u in sorted(units):
        if runs and u - (runs[-1][0] + runs[-1][1]) <= gap and (u + 1 - runs[-1][0]) <= cap:
            runs[-1][1] = u + 1 - runs[-1][0]
        else:
            runs.append([u, 1])
    return [tuple(r) for r in runs]


# ---------------------------------------------------------------------------
# Plan
# ---------------------------------------------------------------------------
def marker_text(lay):
    L = ['bb2droid microSD card for the BlackBerry Classic', 'layout: MBR']
    for p in lay['partitions']:
        L.append('p%d type 0x%02x %-10s start %6d MiB size %6d MiB' % (p['n'], p['type'], p['name'], p['start_mib'], p['mib']))
    L.append('p1 is for BB10. Do not format this card from BB10.')
    return '\r\n'.join(L) + '\r\n'


def gen_blob(lay, name):
    if name == 'mbr':
        return make_mbr(lay) + bytes(MIB - SECTOR)
    if name == 'fat':
        p = lay['partitions'][0]
        meta, _g = make_fat32_meta(p['start_lba'], p['sectors'], marker_text(lay))
        return meta + bytes(-len(meta) % MIB)
    if name == 'zero':
        return bytes(MIB)
    die('unknown generated blob %s' % name)


def seg_reader(plan, seg, files):
    """Generator that yields the bytes of a segment in pieces of at most 1 MiB."""
    if seg['kind'] == 'gen':
        blob = gen_blob(plan['layout'], seg['name'])
        yield blob[seg['off']:seg['off'] + seg['len']]
        return
    src = plan['sources'][seg['src']]
    f = files.get(seg['src'])
    if f is None:
        st = os.stat(src['path'])
        if st.st_size != src['bytes']:
            die('the size of %s differs from the plan (%d != %d). Make the plan again' % (src['path'], st.st_size, src['bytes']))
        f = files[seg['src']] = open(src['path'], 'rb')
    f.seek(seg['off'])
    left = seg['len']
    while left:
        b = f.read(min(MIB, left))
        if not b:
            die('%s ended early' % src['path'])
        left -= len(b)
        yield b


def run_bytes(plan, run, files):
    for seg in run['segs']:
        for b in seg_reader(plan, seg, files):
            yield b


def build_plan(card_bytes, system, vendor, mode='sparse', fat_mib=256, align_mib=4, tail_reserve_mib=4, gap_mib=2,
               run_cap_mib=256):
    """The plan for a card of that size and the two image files, as a dictionary. Run 0 is the first MiB (the MBR)."""
    srcs = {}
    for name, path in (('system', system), ('vendor', vendor)):
        st = os.stat(path)
        srcs[name] = {'path': os.path.abspath(path), 'bytes': st.st_size}
    lay = make_layout(card_bytes, srcs['system']['bytes'], srcs['vendor']['bytes'], fat_mib, align_mib, tail_reserve_mib)
    parts = {p['name']: p for p in lay['partitions']}
    runs = []

    def add(dev_mib, mib, what, segs):
        runs.append({'id': len(runs), 'dev_mib': dev_mib, 'mib': mib, 'what': what, 'segs': segs})
    add(0, 1, 'mbr', [{'kind': 'gen', 'name': 'mbr', 'off': 0, 'len': MIB}])
    fat = gen_blob(lay, 'fat')
    add(parts['bb10-fat32']['start_mib'], len(fat) // MIB, 'p1 fat32 metadata',
        [{'kind': 'gen', 'name': 'fat', 'off': 0, 'len': len(fat)}])
    notes = {}
    for name in ('system', 'vendor'):
        src = srcs[name]
        total = src['bytes'] // MIB
        h = hashlib.sha256()
        with open(src['path'], 'rb') as f:
            nz = set()
            zero = bytes(MIB)
            i = 0
            while True:
                b = f.read(MIB)
                if not b:
                    break
                h.update(b)
                if b != zero[:len(b)]:
                    nz.add(i)
                i += 1
            src['sha256'] = h.hexdigest()
            if mode == 'full':
                units, info = set(range(total)), 'whole image (--mode full)'
            else:
                ext, info = ext4_must_units(f, src['bytes'])
                if ext is None:
                    units, info = set(range(total)), 'whole image (ext4 not interpreted: %s)' % info
                else:
                    info['nonzero_mib'] = len(nz)
                    info['bitmap_or_meta_only_mib'] = len(ext - nz)
                    units = nz | ext
        notes[name] = info
        for s, n in units_to_runs(units, gap_mib, run_cap_mib):
            add(parts[name]['start_mib'] + s, n, '%s +%d MiB' % (name, s),
                [{'kind': 'img', 'src': name, 'off': s * MIB, 'len': n * MIB}])
    add(parts['userdata']['start_mib'], 1, 'p4 userdata: zero the first MiB (formatted on first boot)',
        [{'kind': 'gen', 'name': 'zero', 'off': 0, 'len': MIB}])
    plan = {'version': VERSION, 'created': time.strftime('%Y-%m-%d %H:%M:%S %Z'), 'mode': mode,
            'gap_mib': gap_mib, 'run_cap_mib': run_cap_mib, 'layout': lay, 'sources': srcs, 'notes': notes,
            'runs': runs}
    files = {}
    for r in runs:
        h, c = hashlib.sha256(), PosixCksum()
        for b in run_bytes(plan, r, files):
            h.update(b)
            c.update(b)
        if c.n != r['mib'] * MIB:
            die('length of run %d is inconsistent' % r['id'])
        r['sha256'], r['cksum'], r['bytes'] = h.hexdigest(), c.value(), c.n
    for f in files.values():
        f.close()
    errs = check_plan(plan)
    if errs:
        die('plan check failed:\n  ' + '\n  '.join(errs))
    return plan


def cmd_plan(a):
    plan = build_plan(a.card_bytes, a.system, a.vendor, a.mode, a.fat_mib, a.align_mib, a.tail_reserve_mib, a.gap_mib,
                      a.run_cap_mib)
    with open(a.output, 'w') as f:
        json.dump(plan, f, indent=1, ensure_ascii=False)
        f.write('\n')
    show(plan, sys.stdout)


def check_plan(plan):
    errs = check_layout(plan['layout'])
    lay = plan['layout']
    prev = 0
    for r in plan['runs']:
        if r['dev_mib'] < prev:
            errs.append('run %d overlaps the previous run or is out of order' % r['id'])
        prev = r['dev_mib'] + r['mib']
        if prev > lay['card_mib']:
            errs.append('run %d extends past the end of the card' % r['id'])
        if r['id'] == 0:
            ok = r['dev_mib'] == 0
        else:
            ok = any(p['start_mib'] <= r['dev_mib'] and r['dev_mib'] + r['mib'] <= p['start_mib'] + p['mib']
                     for p in lay['partitions'])
        if not ok:
            errs.append('run %d (%d MiB from MiB %d) does not lie within one partition' % (r['id'], r['mib'], r['dev_mib']))
        if r['dev_mib'] < FIRMWARE_AREA_START + FIRMWARE_AREA_MIB and r['dev_mib'] + r['mib'] > FIRMWARE_AREA_START:
            errs.append('run %d overlaps the firmware area' % r['id'])
        if sum(s['len'] for s in r['segs']) != r['mib'] * MIB:
            errs.append('segment lengths of run %d do not add up' % r['id'])
    return errs


def show(plan, out):
    lay = plan['layout']
    w = out.write
    w('card %d bytes (%d MiB), alignment %d MiB, tail reserve %d MiB, mode %s\n' % (
        lay['card_bytes'], lay['card_mib'], lay['align_mib'], lay['tail_reserve_mib'], plan['mode']))
    w('  %-3s %-5s %-11s %12s %12s %10s %10s\n' % ('no', 'type', 'name', 'start LBA', 'sectors', 'start MiB', 'size MiB'))
    for p in lay['partitions']:
        w('  p%-2d 0x%02x  %-11s %12d %12d %10d %10d\n' % (p['n'], p['type'], p['name'], p['start_lba'], p['sectors'],
                                                         p['start_mib'], p['mib']))
    for name, src in plan['sources'].items():
        w('source %-6s %s  %d bytes  sha256 %s\n' % (name, src['path'], src['bytes'], src.get('sha256', '?')))
        w('       %s\n' % (plan['notes'][name],))
    if not plan['runs']:
        return
    total = sum(r['mib'] for r in plan['runs'])
    by = {}
    for r in plan['runs']:
        k = r['what'].split()[0]
        by[k] = by.get(k, 0) + r['mib']
    w('%d runs, %d MiB to send (%s)\n' % (len(plan['runs']), total, ', '.join('%s %d' % kv for kv in by.items())))
    full = 1 + sum(p['content_mib'] for p in lay['partitions'] if p['name'] in ('system', 'vendor')) + 2
    w('sent whole it would be about %d MiB; saved %d MiB (%.0f%%)\n' % (full, full - total, 100.0 * (full - total) / full))
    w('time estimate (a guess, the transfer rate was never measured): write plus read-back check (assuming the card reads at 18 MB/s)\n')
    for rate in (2, 4, 8, 12):
        t = total / rate + total / 18.0 + len(plan['runs']) * 2
        w('  writing at %2d MB/s: %4.1f minutes\n' % (rate, t / 60))


def load_plan(path):
    with open(path) as f:
        plan = json.load(f)
    if plan.get('version') != VERSION:
        die('the plan file has a different version')
    return plan


def cmd_show(a):
    plan = load_plan(a.plan)
    errs = check_plan(plan)
    show(plan, sys.stdout)
    if errs:
        die('plan check failed:\n  ' + '\n  '.join(errs))


def cmd_runs(a):
    plan = load_plan(a.plan)
    errs = check_plan(plan)
    if errs:
        die('plan check failed:\n  ' + '\n  '.join(errs))
    for r in plan['runs']:
        print('%d %d %d %d %d %s %s' % (r['id'], r['dev_mib'], r['mib'], r['cksum'], r['bytes'], r['sha256'],
                                       r['what'].replace(' ', '_')))


def cmd_info(a):
    """One line for the writer: "<card_bytes> <card_mib> <runs> <MiB to send> <mode>"."""
    plan = load_plan(a.plan)
    lay = plan['layout']
    print('%d %d %d %d %s' % (lay['card_bytes'], lay['card_mib'], len(plan['runs']),
                              sum(r['mib'] for r in plan['runs']), plan['mode']))


def cmd_emit(a):
    plan = load_plan(a.plan)
    r = plan['runs'][a.id]
    h = hashlib.sha256()
    out = sys.stdout.buffer
    for b in run_bytes(plan, r, {}):
        h.update(b)
        out.write(b)
    out.flush()
    if h.hexdigest() != r['sha256']:
        sys.stderr.write('sdcard: the sha256 of run %d differs from the plan (the image changed). Do not trust what was written for this run\n' % a.id)
        sys.exit(3)


def apply_plan(plan, path):
    files = {}
    with open(path, 'r+b') as o:
        for r in plan['runs']:
            o.seek(r['dev_mib'] * MIB)
            for b in run_bytes(plan, r, files):
                o.write(b)


def cmd_apply(a):
    plan = load_plan(a.plan)
    if not os.path.exists(a.target):
        with open(a.target, 'wb') as f:
            f.truncate(plan['layout']['card_bytes'] if a.whole_card else
                       max(r['dev_mib'] + r['mib'] for r in plan['runs']) * MIB)
    apply_plan(plan, a.target)
    print('applied: %s' % a.target)


def cmd_verify_file(a):
    """Compare every run of the plan with what the file holds at that place. Reading only."""
    plan = load_plan(a.plan)
    bad = 0
    with open(a.target, 'rb') as f:
        for r in plan['runs']:
            f.seek(r['dev_mib'] * MIB)
            h = hashlib.sha256()
            left = r['mib'] * MIB
            while left:
                b = f.read(min(MIB, left))
                if not b:
                    break
                h.update(b)
                left -= len(b)
            if left or h.hexdigest() != r['sha256']:
                bad += 1
                print('differs: run %d (%d MiB from MiB %d, %s)' % (r['id'], r['mib'], r['dev_mib'], r['what']))
    print('verify-file: %d runs, %d differ' % (len(plan['runs']), bad))
    if bad:
        sys.exit(1)


def cmd_verify_sparse(a):
    """Per partition (system, vendor): apply only that partition's runs to a file filled with
    garbage, run e2fsck -fn, compare the allocated blocks."""
    plan = load_plan(a.plan)
    lay = plan['layout']
    rc = 0
    garbage = hashlib.sha256(b'sdcard garbage').digest() * (MIB // 32)       # a fixed non-zero pattern
    for name in ('system', 'vendor'):
        p = [x for x in lay['partitions'] if x['name'] == name][0]
        src = plan['sources'][name]
        tmp = os.path.join(a.workdir, 'sdcard-verify-%s.img' % name)
        files = {}
        try:
            with open(tmp, 'wb') as o:
                for _ in range(src['bytes'] // MIB):
                    o.write(garbage)
            written = 0
            with open(tmp, 'r+b') as o:
                for r in plan['runs']:
                    if not (p['start_mib'] <= r['dev_mib'] < p['start_mib'] + p['mib']):
                        continue
                    o.seek((r['dev_mib'] - p['start_mib']) * MIB)
                    for b in run_bytes(plan, r, files):
                        o.write(b)
                    written += r['mib']
            res = subprocess.run(['e2fsck', '-fn', tmp], stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
            tail = res.stdout.decode('utf-8', 'replace').strip().splitlines()[-3:]
            # Do the allocated blocks equal the source? Walk them again using the source's bitmaps.
            with open(src['path'], 'rb') as f, open(tmp, 'rb') as g:
                units, info = ext4_must_units(f, src['bytes'])
                bad = 0
                if units is not None:
                    for u in sorted(units):
                        f.seek(u * MIB)
                        g.seek(u * MIB)
                        if f.read(MIB) != g.read(MIB):
                            bad += 1
            ok = res.returncode == 0 and bad == 0
            print('%s: applied %d/%d MiB to a garbage-filled target, e2fsck -fn rc=%d, MiB that must be written but differ from the source: %d -> %s' % (
                name, written, src['bytes'] // MIB, res.returncode, bad, 'pass' if ok else 'FAIL'))
            for line in tail:
                print('    ' + line)
            if not ok:
                rc = 1
        finally:
            for f in files.values():
                f.close()
            if os.path.exists(tmp):
                os.unlink(tmp)
    sys.exit(rc)


def cmd_layout(a):
    lay = make_layout(a.card_bytes, a.system_mib * MIB, a.vendor_mib * MIB, a.fat_mib, a.align_mib, a.tail_reserve_mib)
    plan = {'layout': lay, 'mode': '-', 'sources': {}, 'notes': {}, 'runs': []}
    show(plan, sys.stdout)


def cmd_fat_image(a):
    """Write the whole of p1 to a file (metadata, the rest a hole), for checking with a FAT
    checker such as fsck_msdos."""
    sectors = a.fat_mib * MIB // SECTOR
    lay = make_layout(a.card_bytes, a.system_mib * MIB, a.vendor_mib * MIB, a.fat_mib, a.align_mib, a.tail_reserve_mib)
    meta, g = make_fat32_meta(lay['partitions'][0]['start_lba'], sectors, marker_text(lay))
    with open(a.output, 'wb') as f:
        f.write(meta)
        f.truncate(sectors * SECTOR)
    print('FAT32 %d MiB: clusters of %d bytes x %d, %d reserved sectors, FAT %d sectors x %d, data starts at sector %d -> %s' % (
        a.fat_mib, g['spc'] * SECTOR, g['clusters'], g['rsvd'], g['fatsz'], g['nfats'], g['first_data'], a.output))


def cmd_selftest(_a):
    n = [0, 0]

    def ok(cond, what):
        n[0] += 1
        if not cond:
            n[1] += 1
            print('FAIL ' + what)
    # 1. cksum: known values (POSIX cksum of empty input 4294967295, of "123456789" 930766865)
    #    and the system's cksum command
    c = PosixCksum()
    ok(c.value() == 4294967295, 'cksum of empty input')
    c.update(b'123456789')
    ok(c.value() == 930766865, 'cksum 123456789 = %d' % c.value())
    data = hashlib.sha256(b'x').digest() * 40000
    c = PosixCksum()
    c.update(data[:777])
    c.update(data[777:])
    try:
        res = subprocess.run(['cksum'], input=data, stdout=subprocess.PIPE)
        sys_crc, sys_len = res.stdout.split()[:2]
        ok(int(sys_crc) == c.value() and int(sys_len) == len(data), 'differs from the system cksum (%s vs %d)' % (sys_crc, c.value()))
    except OSError:
        print('(no cksum command, comparison skipped)')
    # 2. layout for several card sizes
    for card in (31914983424, 31902400512, 15931539456, 63864569856):
        lay = make_layout(card, 3072 * MIB, 256 * MIB)
        ok(not check_layout(lay), 'layout %d' % card)
        ps = lay['partitions']
        ok(ps[0]['start_mib'] == 4 and ps[1]['start_mib'] == 260 and ps[2]['start_mib'] == 3332 and ps[3]['start_mib'] == 3588,
           'start positions %r' % [p['start_mib'] for p in ps])
        ok((ps[3]['start_lba'] + ps[3]['sectors']) * SECTOR <= card - 4 * MIB, 'tail reserve')
        m = parse_mbr(make_mbr(lay))
        ok(m and [(e['type'], e['start_lba'], e['sectors']) for e in m] ==
           [(p['type'], p['start_lba'], p['sectors']) for p in ps], 'MBR round trip')
        ok(all(e['status'] == 0 for e in m), 'no bootable flag')
    # 3. does the layout check catch errors
    lay = make_layout(31914983424, 3072 * MIB, 256 * MIB)
    bad = json.loads(json.dumps(lay))
    bad['partitions'][2]['start_lba'] -= 2048
    bad['partitions'][2]['start_mib'] -= 1
    ok(check_layout(bad), 'alignment or overlap not caught')
    bad = json.loads(json.dumps(lay))
    bad['partitions'][3]['sectors'] += 4 * 2048 * 4
    bad['partitions'][3]['mib'] += 16
    ok(check_layout(bad), 'overrun of the card end not caught')
    bad = json.loads(json.dumps(lay))
    bad['partitions'][0]['type'] = 0x83
    ok(check_layout(bad), 'wrong p1 type not caught')
    bad = json.loads(json.dumps(lay))
    bad['partitions'][0]['start_mib'] = 2
    bad['partitions'][0]['start_lba'] = 2 * 2048
    ok(any('firmware area' in e for e in check_layout(bad)), 'p1 inside the firmware area not caught')
    # 4. FAT32 structure
    p1 = lay['partitions'][0]
    meta, g = make_fat32_meta(p1['start_lba'], p1['sectors'], marker_text(lay))
    ok(meta[510:512] == b'\x55\xaa' and meta[6 * 512 + 510:6 * 512 + 512] == b'\x55\xaa', 'boot sector signature')
    ok(struct.unpack_from('<H', meta, 11)[0] == 512 and meta[13] == g['spc'], 'BPB')
    ok(struct.unpack_from('<I', meta, 28)[0] == p1['start_lba'], 'hidden sectors = partition start')
    ok(struct.unpack_from('<I', meta, 32)[0] == p1['sectors'], 'total sectors')
    ok(g['clusters'] >= 65525, 'FAT32 cluster count')
    ok(g['first_data'] % 2048 == 0, 'data area aligned to 1 MiB')
    ok(meta[82:90] == b'FAT32   ', 'fs type')
    fat0 = g['rsvd'] * 512
    fat1 = (g['rsvd'] + g['fatsz']) * 512
    ok(meta[fat0:fat0 + 16] == meta[fat1:fat1 + 16] and meta[fat0:fat0 + 4] == b'\xf8\xff\xff\x0f', 'FAT copies')
    ok(len(meta) % 512 == 0 and len(meta) <= 8 * MIB, 'metadata size %d' % len(meta))
    # The FSInfo sector (sector 1, backup in sector 7): BB10 mounts a card's FAT with fsi=use,fat=lazy
    # (its /etc/fsmon.conf), so the free space it shows is this count and not a count of the FAT.
    entries = struct.unpack_from('<%dI' % (g['clusters'] + 2), meta, fat0)
    free = sum(1 for e in entries[2:] if e == 0)
    for sector in (1, 7):
        o = sector * 512
        ok(struct.unpack_from('<I', meta, o)[0] == 0x41615252 and struct.unpack_from('<I', meta, o + 484)[0] == 0x61417272
           and struct.unpack_from('<I', meta, o + 508)[0] == 0xAA550000, 'FSInfo signatures in sector %d' % sector)
        ok(struct.unpack_from('<I', meta, o + 488)[0] == free == g['clusters'] - 2,
           'FSInfo free count in sector %d is the number of free FAT entries' % sector)
        ok(entries[struct.unpack_from('<I', meta, o + 492)[0]] == 0, 'FSInfo next free cluster in sector %d is free' % sector)
    ok(struct.unpack_from('<HH', meta, 48) == (1, 6), 'BPB names the FSInfo sector and the backup boot sector')
    ok(not any(meta[fat0 + 16:fat1]) and not any(meta[fat1 + 16:g['first_data'] * 512]), 'the rest of both FATs is zero')
    # 5. joining units into runs
    ok(units_to_runs({0, 1, 2, 5, 9, 10}, 2, 64) == [(0, 6), (9, 2)], 'joining runs %r' % units_to_runs({0, 1, 2, 5, 9, 10}, 2, 64))
    ok(units_to_runs(set(range(10)), 0, 4) == [(0, 4), (4, 4), (8, 2)], 'cutting runs')
    print('selftest: %d checks, %d failed' % (n[0], n[1]))
    sys.exit(1 if n[1] else 0)


def main():
    ap = argparse.ArgumentParser(description='microSD layout and write plan for the BlackBerry Classic')
    sub = ap.add_subparsers(dest='cmd')
    sub.required = True

    def geom(p):
        g = p.add_mutually_exclusive_group(required=True)
        g.add_argument('--card-bytes', type=int, help='size of the whole card in bytes')
        g.add_argument('--card-mib', type=int, help='card size in MiB, rounded down (the value that the size command reports for the phone target)')
        p.add_argument('--fat-mib', type=int, default=256)
        p.add_argument('--align-mib', type=int, default=4)
        p.add_argument('--tail-reserve-mib', type=int, default=4, help='space left unused at the end of the card')
    p = sub.add_parser('layout')
    geom(p)
    p.add_argument('--system-mib', type=int, default=3072)
    p.add_argument('--vendor-mib', type=int, default=256)
    p.set_defaults(fn=cmd_layout)
    p = sub.add_parser('plan')
    geom(p)
    p.add_argument('--system', required=True)
    p.add_argument('--vendor', required=True)
    p.add_argument('--mode', choices=('sparse', 'full'), default='sparse')
    p.add_argument('--gap-mib', type=int, default=2, help='gaps up to this size are bridged into one run')
    p.add_argument('--run-cap-mib', type=int, default=256, help='largest size of one run')
    p.add_argument('-o', '--output', required=True)
    p.set_defaults(fn=cmd_plan)
    for name, fn in (('show', cmd_show), ('runs', cmd_runs), ('info', cmd_info)):
        p = sub.add_parser(name)
        p.add_argument('plan')
        p.set_defaults(fn=fn)
    p = sub.add_parser('emit')
    p.add_argument('plan')
    p.add_argument('id', type=int)
    p.set_defaults(fn=cmd_emit)
    p = sub.add_parser('apply')
    p.add_argument('plan')
    p.add_argument('target')
    p.add_argument('--whole-card', action='store_true', help='create a new file with the size of the card (sparse file)')
    p.set_defaults(fn=cmd_apply)
    p = sub.add_parser('verify-file')
    p.add_argument('plan')
    p.add_argument('target')
    p.set_defaults(fn=cmd_verify_file)

    p = sub.add_parser('verify-sparse')
    p.add_argument('plan')
    p.add_argument('--workdir', default='/tmp')
    p.set_defaults(fn=cmd_verify_sparse)
    p = sub.add_parser('fat-image')
    geom(p)
    p.add_argument('--system-mib', type=int, default=3072)
    p.add_argument('--vendor-mib', type=int, default=256)
    p.add_argument('-o', '--output', required=True)
    p.set_defaults(fn=cmd_fat_image)
    p = sub.add_parser('selftest')
    p.set_defaults(fn=cmd_selftest)
    a = ap.parse_args()
    if getattr(a, 'card_mib', None) is not None:
        a.card_bytes = a.card_mib * MIB
    a.fn(a)


if __name__ == '__main__':
    main()
