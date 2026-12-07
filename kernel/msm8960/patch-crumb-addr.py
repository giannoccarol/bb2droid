#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
# Copyright The bb2droid Authors
"""Change the breadcrumb page address inside a Q20 zImage without rebuilding (runs on the build host).

    patch-crumb-addr.py show  zImage [--build-info FILE]
    patch-crumb-addr.py set   zImage --object ADDR -o NEWFILE     # real physical address of the object bb2droid_trace
    patch-crumb-addr.py set   zImage --addr ADDR   -o NEWFILE     # the breadcrumb page address directly
    patch-crumb-addr.py set   zImage --default     -o NEWFILE     # back to the build default
    patch-crumb-addr.py selftest

Why it is needed
    The kernel breadcrumb page and ram_console live inside the object bb2droid_trace that the loader reserves in
    BB10 preserved memory (page = object + 0x1000, ram_console = object + 0x40000, size 0x40000). When
    only the five stock objects precede it the object is at 0xBFEFB000, but it moves back when another
    stock object is reserved first. ram_console follows through q20_ramcon= on the command line. The
    breadcrumb page is used from the first instruction of the decompressor, so its address is read from
    a block inside the zImage. This tool fixes the two words of that block.

Where the block is (arch/arm/boot/compressed/head.S, mach/q20_breadcrumb.h)
    zImage+0x24  0x016f2818   zImage magic
    zImage+0x30  0x42303251   "Q20B": this zImage has the block
    zImage+0x34  offset B of the block (the decompressor is linked at address 0, so it equals the file offset)
    B+0          0x50303251   "Q20P"
    B+4          physical address of the breadcrumb page         <- fixed
    B+8          bitwise complement of that address (~address)   <- fixed
    B+12         build default (CONFIG_Q20_BREADCRUMB_PHYS). Not fixed
    When the loader fixes it on the device, it finds the block in the same order and writes only the two
    words at B+4 and B+8 (little-endian).

The decompressor uses the address only when (1) B+8 is the complement of B+4, (2) it is 4 KiB aligned and
(3) it lies inside the trace window (default 0xBFEFB000-0xBFFF6FFF). Otherwise it writes no breadcrumbs at
all and passes "no page" on to the kernel. The kernel uses the values the decompressor hands over in r3
(address) and r5 (~address). So fixing just these two words moves the decompressor and the kernel together.

set refuses: an address that is not 4 KiB aligned, the forbidden regions (the stock objects of preserved
memory 0xBF1F7000-0xBFEFAFFF, the ramdump descriptor 0xBFFFF000, IMEM 0x2A03F000), an address outside the
trace window, an address whose 0x80000-byte object would leave the free space, and an input whose block is
corrupt or that is not a Q20 zImage. The input file is not modified (it is overwritten only with
--in-place).

Exit status: 0 success, 1 refused or mismatch, 2 usage or file error.
"""
import argparse
import hashlib
import importlib.util
import os
import struct
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.dont_write_bytecode = True


def load_make_atags():
    spec = importlib.util.spec_from_file_location('make_atags', os.path.join(HERE, 'make-atags.py'))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


ma = load_make_atags()


def sha256(b):
    return hashlib.sha256(b).hexdigest()


def with_addr(z, blk, addr):
    """A copy with only the address and its complement in the block changed."""
    out = bytearray(z)
    struct.pack_into('<II', out, blk['offset'] + 4, addr, addr ^ 0xffffffff)
    return bytes(out)


def canonical_sha(z, blk):
    """sha256 of the image with the address put back to the build default. Must equal zImage_sha256 in build-info.txt."""
    return sha256(with_addr(z, blk, blk['default']))


def addr_errors(addr, blk):
    """Reasons why this address must not be put in the block (empty list if none)."""
    errs = list(ma.crumb_addr_errors(addr))
    try:
        ma.trace_object_layout(addr - ma.TRACE_OBJ_CRUMB[0])
    except ma.AtagError as e:
        errs.append('the breadcrumb page does not fit the layout in which it is +0x%x of the object: %s' % (ma.TRACE_OBJ_CRUMB[0], e))
    win = blk.get('window')
    if win and not (win[0] <= addr < win[1]):
        errs.append('0x%08x: outside the window 0x%08x-0x%08x that the decompressor of this zImage accepts'
                    % (addr, win[0], win[1] - 1))
    return errs


def describe(z, blk, build_sha=None):
    """(list of output lines, list of problems)"""
    L, bad = [], []
    L.append('zImage %d bytes, sha256 %s' % (len(z), sha256(z)))
    L.append('block: zImage+0x%x (tag +0x30, offset +0x34)' % blk['offset'])
    L.append('  address       0x%08x  (+0x%x)' % (blk['addr'], blk['offset'] + 4))
    L.append('  complement    0x%08x  (+0x%x)  %s' % (blk['inv'], blk['offset'] + 8,
                                                      'matches' if blk['intact'] else 'does not match'))
    L.append('  build default 0x%08x  (+0x%x)' % (blk['default'], blk['offset'] + 12))
    if blk['window']:
        L.append('  decompressor window 0x%08x-0x%08x' % (blk['window'][0], blk['window'][1] - 1))
        if blk['window'] != ma.Q20_PMEM_FREE:
            bad.append('the decompressor window differs from the free space this tool knows, 0x%08x-0x%08x'
                       % (ma.Q20_PMEM_FREE[0], ma.Q20_PMEM_FREE[1] - 1))
    else:
        bad.append('the window constants of the decompressor were not found in the code before the block')
    if not blk['intact']:
        bad.append('the block is corrupt (complement mismatch): the decompressor writes no breadcrumbs')
    else:
        bad.extend(addr_errors(blk['addr'], blk))
    if blk['addr'] == blk['default']:
        L.append('state: build default, unchanged')
    else:
        L.append('state: fixed (default 0x%08x -> 0x%08x)' % (blk['default'], blk['addr']))
    canon = canonical_sha(z, blk)
    L.append('sha256 with the default put back %s' % canon)
    if build_sha:
        if canon == build_sha:
            L.append('  equals zImage_sha256 in build-info.txt (as built, apart from the two address words)')
        else:
            bad.append('even with the default put back it differs from zImage_sha256 %s in build-info.txt (another build, or damaged)' % build_sha)
    if blk['intact'] and not addr_errors(blk['addr'], blk):
        lay = ma.trace_object_layout(blk['addr'] - ma.TRACE_OBJ_CRUMB[0])
        L.append('layout this address assumes (object bb2droid_trace = 0x%08x, 0x%x bytes)' % (lay['object'], ma.TRACE_OBJ_SIZE))
        L.append('  0x%08x  traces of the loader and the payload (not used by the kernel)' % lay['loader'][0])
        L.append('  0x%08x  kernel breadcrumb page' % lay['crumb'])
        L.append('  0x%08x  payload log, 0x%x bytes (not used by the kernel)' % lay['payload_log'])
        L.append('  0x%08x  ram_console, 0x%x bytes' % lay['ramcon'])
        L.append('for the command line: q20_ramcon=0x%x@0x%08X' % (lay['ramcon'][1], lay['ramcon'][0]))
        L.append('ATAG: make-atags.py build -c <config.json> --trace-object 0x%08X --zimage-file <this file> -o atags.bin'
                 % lay['object'])
    return L, bad


def read_build_sha(zpath, explicit):
    path = explicit or os.path.join(os.path.dirname(os.path.abspath(zpath)), 'build-info.txt')
    if not os.path.exists(path):
        if explicit:
            raise ma.AtagError('%s not found' % path)
        return None
    return ma.read_kv(path).get('zImage_sha256')


def cmd_show(args):
    with open(args.zimage, 'rb') as f:
        z = f.read()
    blk = ma.zimage_crumb_block(z)
    L, bad = describe(z, blk, read_build_sha(args.zimage, args.build_info))
    print('\n'.join(L))
    for b in bad:
        print('problem: ' + b)
    return 1 if bad else 0


def cmd_set(args):
    with open(args.zimage, 'rb') as f:
        z = f.read()
    blk = ma.zimage_crumb_block(z)
    if args.default:
        addr = blk['default']
    elif args.object is not None:
        obj = ma.parse_num(args.object)
        try:
            addr = ma.trace_object_layout(obj)['crumb']
        except ma.AtagError as e:
            sys.stderr.write('refused: %s\nnothing was written.\n' % e)
            return 1
    else:
        addr = ma.parse_num(args.addr)
    errs = addr_errors(addr, blk)
    if errs:
        for e in errs:
            sys.stderr.write('refused: %s\n' % e)
        sys.stderr.write('nothing was written.\n')
        return 1
    out = args.zimage if args.in_place else args.output
    if not out:
        raise ma.AtagError('give -o NEWFILE (or --in-place to overwrite the input)')
    if not args.in_place and os.path.abspath(out) == os.path.abspath(args.zimage):
        raise ma.AtagError('-o is the same file as the input (use --in-place to overwrite)')
    new = with_addr(z, blk, addr)
    # Check again that only the two words of the block changed.
    diff = [i for i in range(len(z)) if z[i] != new[i]]
    lo, hi = blk['offset'] + 4, blk['offset'] + 12
    if len(new) != len(z) or any(not (lo <= i < hi) for i in diff):
        raise ma.AtagError('internal error: something outside the block changed')
    nblk = ma.zimage_crumb_block(new)
    if nblk['addr'] != addr or not nblk['intact'] or canonical_sha(new, nblk) != canonical_sha(z, blk):
        raise ma.AtagError('internal error: the block read back differs from what was expected')
    tmp = out + '.tmp'
    with open(tmp, 'wb') as f:
        f.write(new)
    os.replace(tmp, out)
    print('input   %s' % args.zimage)
    print('        sha256 %s, address 0x%08x' % (sha256(z), blk['addr']))
    print('output  %s' % out)
    print('        %d bytes changed (inside zImage+0x%x-0x%x)' % (len(diff), lo, hi - 1))
    L, bad = describe(new, nblk, read_build_sha(args.zimage, args.build_info))
    print('\n'.join(L))
    for b in bad:
        print('problem: ' + b)
    return 1 if bad else 0


def cmd_selftest(_args):
    n = 0

    def ok(cond, what):
        nonlocal n
        n += 1
        if not cond:
            raise SystemExit('selftest failed: ' + what)

    def refuses(fn, what):
        try:
            fn()
        except ma.AtagError:
            ok(True, what)
        else:
            ok(False, what + ' (accepted)')

    def fake(addr=0xbfefc000, inv=None, default=0xbfefc000, off=0x220, size=0x1000, win=ma.Q20_PMEM_FREE):
        z = bytearray(os.urandom(size))
        struct.pack_into('<5I', z, 0x24, ma.ZIMAGE_MAGIC, 0, size, ma.Q20_BC_ZTAG, off)
        struct.pack_into('<I', z, 0x1e0, 0xe1a00000)
        for i in range(0x1a0, 0x220, 4):
            struct.pack_into('<I', z, i, 0xe1a00000)                 # nop
        lo, hi = win
        struct.pack_into('<4I', z, 0x1e4,
                         0xe3003000 | ((lo & 0xf000) << 4) | (lo & 0xfff),
                         0xe3403000 | (((lo >> 16) & 0xf000) << 4) | ((lo >> 16) & 0xfff),
                         0xe3003000 | ((hi & 0xf000) << 4) | (hi & 0xfff),
                         0xe3403000 | (((hi >> 16) & 0xf000) << 4) | ((hi >> 16) & 0xfff))
        struct.pack_into('<4I', z, off, ma.Q20_BC_PARAM_MAGIC, addr,
                         (addr ^ 0xffffffff) if inv is None else inv, default)
        return bytes(z)

    images = [('synthetic', fake())]
    real = os.path.join(HERE, 'out', 'q20_defconfig', 'zImage')
    if os.path.exists(real):
        with open(real, 'rb') as f:
            images.append(('out/q20_defconfig/zImage', f.read()))
    for name, z in images:
        blk = ma.zimage_crumb_block(z)
        ok(blk['intact'] and blk['window'] == ma.Q20_PMEM_FREE, '%s: reading the block and window %r' % (name, blk))
        ok(addr_errors(blk['addr'], blk) == [], '%s: the address it holds is refused' % name)
        ok(describe(z, blk, sha256(with_addr(z, blk, blk['default'])))[1] == [], '%s: must report no problems' % name)
        ok(with_addr(z, blk, blk['addr']) == z, '%s: fixing to the same address gives the same bytes' % name)
        moved = ma.trace_object_layout(0xbff0b000)['crumb']
        ok(moved == 0xbff0c000 and addr_errors(moved, blk) == [], '%s: moved object' % name)
        z2 = with_addr(z, blk, moved)
        diff = [i for i in range(len(z)) if z[i] != z2[i]]
        ok(diff and all(blk['offset'] + 4 <= i < blk['offset'] + 12 for i in diff), '%s: changes lie inside the two words' % name)
        b2 = ma.zimage_crumb_block(z2)
        ok(b2['addr'] == moved and b2['intact'] and b2['default'] == blk['default'], '%s: read back' % name)
        ok(canonical_sha(z2, b2) == canonical_sha(z, blk), '%s: same sha256 with the default put back' % name)
        ok(with_addr(z2, b2, b2['default']) == with_addr(z, blk, blk['default']), '%s: putting it back gives the same bytes' % name)
        ok(describe(z2, b2, 'f' * 64)[1], '%s: did not catch the sha256 of another build' % name)
        # addresses that must be refused
        for bad, what in ((0xbfd00000, 'old address (inside core_dump)'), (0xbf1f7000, 'TOC'), (0xbfefa000, 'last page of the stock objects'),
                          (0xbfefb000, 'loader page (object -0x1000 is a stock object)'), (0xbfefc800, 'unaligned'),
                          (0xbff79000, 'object goes past the end of the free space'), (0xbfff7000, 'ring buffer'),
                          (0xbffff000, 'ramdump descriptor'), (0x2a03f000, 'IMEM'), (0x90000000, 'Linux bank'), (0, '0')):
            ok(addr_errors(bad, blk), '%s: accepted 0x%08x (%s)' % (name, bad, what))
        ok(addr_errors(0xbff78000, blk) == [], '%s: page of an object at the end of the free space' % name)
        # corrupt block
        zc = bytearray(z)
        struct.pack_into('<I', zc, blk['offset'] + 8, blk['inv'] ^ 1)
        bc = ma.zimage_crumb_block(bytes(zc))
        ok(not bc['intact'] and describe(bytes(zc), bc)[1], '%s: did not catch the complement mismatch' % name)
        refuses(lambda: ma.zimage_crumb_block(z[:len(z) - 4]), '%s: truncated zImage' % name)
        refuses(lambda: ma.zimage_crumb_block(z + b'\0\0\0\0'), '%s: zImage with something appended' % name)
        zt = bytearray(z)
        struct.pack_into('<I', zt, 0x30, 0)
        refuses(lambda: ma.zimage_crumb_block(bytes(zt)), '%s: zImage without the tag' % name)
        zt = bytearray(z)
        struct.pack_into('<I', zt, blk['offset'], 0)
        refuses(lambda: ma.zimage_crumb_block(bytes(zt)), '%s: zImage without the block magic' % name)
    # A decompressor with a narrower window: refuse an address outside that window even if it is inside the map of this tool.
    zn = fake(win=(0xbfefb000, 0xbff00000))
    bn = ma.zimage_crumb_block(zn)
    ok(addr_errors(0xbff0c000, bn) and addr_errors(0xbfefc000, bn) == [], 'decompressor window')
    ok(describe(zn, bn)[1], 'did not report a window that differs from that of the tool')
    # set command: one round trip through files
    import tempfile
    with tempfile.TemporaryDirectory() as d:
        src, dst = os.path.join(d, 'zImage'), os.path.join(d, 'zImage.moved')
        z = images[-1][1]
        with open(src, 'wb') as f:
            f.write(z)

        def run(*argv):
            a = build_parser().parse_args(argv)
            saved = sys.stdout, sys.stderr
            sys.stdout = sys.stderr = open(os.devnull, 'w')
            try:
                return a.func(a)
            except ma.AtagError:
                return 2
            finally:
                sys.stdout.close()
                sys.stdout, sys.stderr = saved

        ok(run('show', src) == 0, 'show')
        ok(run('set', src, '--object', '0xBFF0B000', '-o', dst) == 0, 'set --object')
        with open(dst, 'rb') as f:
            zm = f.read()
        ok(ma.zimage_crumb_block(zm)['addr'] == 0xbff0c000, 'set result')
        with open(src, 'rb') as f:
            ok(f.read() == z, 'set touched the input')
        ok(run('set', src, '--addr', '0xBFD00000', '-o', dst) == 1, 'did not refuse a forbidden address')
        for bad_obj in ('0xBFF78000', '0xBFEFA000', '0xBFD00000', '0xBFEFB800'):
            rej = os.path.join(d, 'rejected')
            ok(run('set', src, '--object', bad_obj, '-o', rej) == 1 and not os.path.exists(rej),
               'did not refuse the object address %s' % bad_obj)
        with open(dst, 'rb') as f:
            ok(f.read() == zm, 'refused, but the output changed')
        ok(run('set', src, '--object', '0xBFEFB000', '-o', src) == 2, 'did not stop -o equal to the input')
        ok(run('set', dst, '--default', '--in-place') == 0, 'set --default --in-place')
        with open(dst, 'rb') as f:
            ok(f.read() == with_addr(z, ma.zimage_crumb_block(z), ma.zimage_crumb_block(z)['default']), 'putting back')
    print('selftest passed: %d items (%s)' % (n, ', '.join(nm for nm, _z in images)))
    return 0


def build_parser():
    ap = argparse.ArgumentParser(description='Change the breadcrumb page address of a Q20 zImage',
                                 formatter_class=argparse.RawDescriptionHelpFormatter, epilog=__doc__)
    sub = ap.add_subparsers(dest='cmd', required=True)
    p = sub.add_parser('show')
    p.add_argument('zimage')
    p.add_argument('--build-info', dest='build_info')
    p.set_defaults(func=cmd_show)
    p = sub.add_parser('set')
    p.add_argument('zimage')
    g = p.add_mutually_exclusive_group(required=True)
    g.add_argument('--object', help='physical address of the object bb2droid_trace (the pa= printed by pmem-object reserve)')
    g.add_argument('--addr', help='physical address of the breadcrumb page (= object + 0x1000)')
    g.add_argument('--default', action='store_true', help='back to the build default')
    p.add_argument('-o', '--output')
    p.add_argument('--in-place', dest='in_place', action='store_true')
    p.add_argument('--build-info', dest='build_info')
    p.set_defaults(func=cmd_set)
    p = sub.add_parser('selftest')
    p.set_defaults(func=cmd_selftest)
    return ap


def main():
    args = build_parser().parse_args()
    try:
        return args.func(args)
    except ma.AtagError as e:
        sys.stderr.write('error: %s\n' % e)
        return 2
    except OSError as e:
        sys.stderr.write('error: %s\n' % e)
        return 2


if __name__ == '__main__':
    sys.exit(main())
