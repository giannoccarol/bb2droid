# SPDX-License-Identifier: Apache-2.0
# Copyright The bb2droid Authors
#
# The kernel's boot picture: turns one PNG into board-q20-display-logo.h (palette + RLE),
# the header a patch of the kernel series (kernel/msm8960/patches) adds next to
# board-q20-display.c.  Runs under Python 2.7 and 3 with the standard library only (no PIL).
#
# Usage:
#   python gen-logo-header.py <png> -o <header>          write the header
#   python3 -I gen-logo-header.py <png> --check <header> is the header made from that PNG
#                                                        byte-identical to the file?
#   python3 -I gen-logo-header.py <png> --preview <out.png>
#                                                        unpack the header's data again and draw
#                                                        the 720x720 screen (what the kernel will
#                                                        draw; also compared pixel by pixel with
#                                                        the input PNG)
#
# Input: an 8-bit PNG (grey, RGB, palette, grey+alpha, RGBA; not interlaced).  Alpha is dropped.
#   - 720x720 pixel art (a 120x120 grid x 6): reduced to its grid, with the largest s for which
#     the picture is made of s x s blocks of one colour.
#   - a small grid picture (e.g. 120x120): used as the grid as it is.
#   One grid cell is cell x cell pixels on the panel; cell is the largest integer for which the
#   grid fits 720x720 (--cell lowers it).  The picture is centred; the rest is palette colour 0.
# Colours: at most 16.  Palette colour 0 = the colour of the top-left cell (the background).
#   The others by number of cells, most first; ties by value.
# RLE: the grid is read top to bottom, left to right.  One byte = (colour << 4) | n.
#   n = 1..15: n cells of that colour.  n = 0: v + 16 cells, v being the LEB128 number that follows.
# The kernel unpacks it in q20_fb_step_logo() of board-q20-display.c (same format, with range checks).
#
# The picture in use: q20_logo.png, drawn by mklogo.py.  The Android robot is reproduced or
# modified from work created and shared by Google and used according to terms described in the
# Creative Commons 3.0 Attribution License.  No BlackBerry logo is drawn.  To change the picture, replace the PNG, regenerate the header
# and put it into the kernel patch that carries board-q20-display-logo.h.
from __future__ import print_function

import argparse
import io
import os
import struct
import sys
import zlib

PANEL = 720
MAX_COLORS = 16


def die(msg):
    sys.stderr.write('gen-logo-header: %s\n' % msg)
    sys.exit(1)


# ---- PNG reading ----------------------------------------------------------------------------

def _paeth(a, b, c):
    p = a + b - c
    pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
    if pa <= pb and pa <= pc:
        return a
    if pb <= pc:
        return b
    return c


def read_png(path):
    """(width, height, rows); rows[y][x] = (r, g, b)"""
    data = bytearray(io.open(path, 'rb').read())
    if bytes(data[:8]) != b'\x89PNG\r\n\x1a\n':
        die('%s: not a PNG' % path)
    pos, ihdr, plte, idat = 8, None, None, bytearray()
    while pos < len(data):
        n = struct.unpack('>I', bytes(data[pos:pos + 4]))[0]
        kind = bytes(data[pos + 4:pos + 8])
        body = data[pos + 8:pos + 8 + n]
        pos += 12 + n
        if kind == b'IHDR':
            ihdr = struct.unpack('>IIBBBBB', bytes(body))
        elif kind == b'PLTE':
            plte = [tuple(body[i:i + 3]) for i in range(0, len(body), 3)]
        elif kind == b'IDAT':
            idat += body
        elif kind == b'IEND':
            break
    if ihdr is None:
        die('%s: no IHDR' % path)
    w, h, depth, ctype, _comp, _filt, interlace = ihdr
    if interlace:
        die('%s: interlaced PNGs are not accepted' % path)
    chans = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}.get(ctype)
    if chans is None:
        die('%s: colour type %d is not accepted' % (path, ctype))
    if depth != 8 and not (ctype in (0, 3) and depth in (1, 2, 4)):
        die('%s: bit depth %d (colour type %d) is not accepted' % (path, depth, ctype))
    if ctype == 3 and plte is None:
        die('%s: palette PNG without PLTE' % path)
    raw = bytearray(zlib.decompress(bytes(idat)))
    bpp = max(1, chans * depth // 8)
    stride = (w * chans * depth + 7) // 8
    rows, prev, p = [], bytearray(stride), 0
    for _y in range(h):
        ft = raw[p]
        line = bytearray(raw[p + 1:p + 1 + stride])
        p += 1 + stride
        for i in range(stride):
            a = line[i - bpp] if i >= bpp else 0
            b = prev[i]
            c = prev[i - bpp] if i >= bpp else 0
            if ft == 1:
                line[i] = (line[i] + a) & 0xff
            elif ft == 2:
                line[i] = (line[i] + b) & 0xff
            elif ft == 3:
                line[i] = (line[i] + ((a + b) >> 1)) & 0xff
            elif ft == 4:
                line[i] = (line[i] + _paeth(a, b, c)) & 0xff
            elif ft != 0:
                die('%s: unknown filter %d' % (path, ft))
        prev = line
        if depth == 8:
            px = [tuple(line[x * chans:x * chans + chans]) for x in range(w)]
        else:
            per = 8 // depth
            mask = (1 << depth) - 1
            px = [((line[x // per] >> (8 - depth * (x % per + 1))) & mask,) for x in range(w)]
        out = []
        for v in px:
            if ctype == 3:
                if v[0] >= len(plte):
                    die('%s: index %d outside the palette' % (path, v[0]))
                out.append(plte[v[0]])
            elif ctype in (0, 4):
                g = v[0] * 255 // ((1 << depth) - 1)
                out.append((g, g, g))
            else:
                out.append(tuple(v[:3]))
        rows.append(out)
    return w, h, rows


def write_png(path, w, h, rows):
    raw = bytearray()
    for r in rows:
        raw.append(0)
        for c in r:
            raw.extend(c)

    def chunk(kind, body):
        return (struct.pack('>I', len(body)) + kind + body +
                struct.pack('>I', zlib.crc32(kind + body) & 0xffffffff))
    with io.open(path, 'wb') as f:
        f.write(b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('>IIBBBBB', w, h, 8, 2, 0, 0, 0)) +
                chunk(b'IDAT', zlib.compress(bytes(raw), 9)) + chunk(b'IEND', b''))


# ---- grid and RLE ----------------------------------------------------------------------------

def block_size(w, h, rows):
    """the largest s for which the picture is made of s x s blocks of one colour"""
    best = 1
    for s in range(2, min(w, h) + 1):
        if w % s or h % s:
            continue
        ok = True
        for y in range(h):
            r, top = rows[y], rows[y - y % s]
            if r != top:
                ok = False
                break
            for x in range(0, w, s):
                c = r[x]
                for k in range(x + 1, x + s):
                    if r[k] != c:
                        ok = False
                        break
                if not ok:
                    break
            if not ok:
                break
        if ok:
            best = s
    return best


def make_grid(path, cell_max):
    w, h, rows = read_png(path)
    s = block_size(w, h, rows) if (w > PANEL // 2 or h > PANEL // 2) else 1
    gw, gh = w // s, h // s
    grid = [[rows[y * s][x * s] for x in range(gw)] for y in range(gh)]
    cell = min(PANEL // gw, PANEL // gh)
    if cell_max:
        cell = min(cell, cell_max)
    if cell < 1:
        die('%s: the %dx%d grid is larger than the %dx%d panel' % (path, gw, gh, PANEL, PANEL))
    return w, h, s, gw, gh, cell, grid


def make_palette(grid):
    count = {}
    for r in grid:
        for c in r:
            count[c] = count.get(c, 0) + 1
    if len(count) > MAX_COLORS:
        die('%d colours (at most %d): reduce the picture to pixel art first' % (len(count), MAX_COLORS))
    bg = grid[0][0]
    rest = sorted((c for c in count if c != bg), key=lambda c: (-count[c], c))
    pal = [bg] + rest
    return pal, count


def rle(grid, pal):
    index = dict((c, i) for i, c in enumerate(pal))
    flat = [index[c] for r in grid for c in r]
    out, i = bytearray(), 0
    while i < len(flat):
        j = i
        while j < len(flat) and flat[j] == flat[i]:
            j += 1
        run = j - i
        if run < 16:
            out.append((flat[i] << 4) | run)
        else:
            out.append(flat[i] << 4)
            v = run - 16
            while True:
                b = v & 0x7f
                v >>= 7
                out.append(b | (0x80 if v else 0))
                if not v:
                    break
        i = j
    return out


def unrle(data, cells, ncolors):
    """unpack by the rules of the kernel's q20_fb_step_logo() (same checks); one palette index per cell"""
    flat, p = [], 0
    while p < len(data) and len(flat) < cells:
        idx, run = data[p] >> 4, data[p] & 15
        p += 1
        if not run:
            v, shift = 0, 0
            while True:
                if p >= len(data) or shift > 21:
                    raise ValueError('LEB128 overrun at byte %d' % p)
                b = data[p]
                p += 1
                v |= (b & 0x7f) << shift
                shift += 7
                if not b & 0x80:
                    break
            run = v + 16
        if idx >= ncolors or run > cells - len(flat):
            raise ValueError('bad token at byte %d' % (p - 1))
        flat.extend([idx] * run)
    if len(flat) != cells or p != len(data):
        raise ValueError('data ends at cell %d of %d, byte %d of %d' % (len(flat), cells, p, len(data)))
    return flat


def header_text(path, args):
    w, h, s, gw, gh, cell, grid = make_grid(path, args.cell)
    pal, count = make_palette(grid)
    data = rle(grid, pal)
    unrle(data, gw * gh, len(pal))
    # The comment is the one the header carries in the kernel patch series, word for word, so
    # that --check can compare whole files.  It names no path outside the kernel tree.
    out = []
    out.append('/* SPDX-License-Identifier: GPL-2.0-only */')
    out.append('/* Copyright The bb2droid Authors */')
    out.append('/*')
    out.append(' * BlackBerry Classic (Q20): the picture q20_fb=takeover puts on the panel')
    out.append(' * (step "logo" of board-q20-display.c).  Generated from the project\'s')
    out.append(' * boot picture artwork: regenerate it, do not edit the codes.')
    out.append(' *')
    out.append(' *   source  %d x %d pixels' % (w, h))
    out.append(' *   grid    %d x %d cells (%d x %d source pixels each), %d x %d panel pixels' %
               (gw, gh, s, s, cell, cell))
    out.append(' *           each, centred on the %d x %d panel, the rest in colour 0' % (PANEL, PANEL))
    out.append(' *   data    %d colours, %d bytes of run-length codes for %d cells' %
               (len(pal), len(data), gw * gh))
    out.append(' *')
    out.append(' * Codes, cells left to right and top to bottom: one byte (colour << 4) | n,')
    out.append(' * n = 1..15 cells of that colour; n = 0: the LEB128 number v that follows,')
    out.append(' * v + 16 cells.')
    out.append(' *')
    out.append(' * The picture is "bb2droid" pixel art.  The Android robot is reproduced or')
    out.append(' * modified from work created and shared by Google and used according to')
    out.append(' * terms described in the Creative Commons 3.0 Attribution License.')
    out.append(' */')
    out.append('#ifndef Q20_DISPLAY_LOGO_H')
    out.append('#define Q20_DISPLAY_LOGO_H')
    out.append('')
    out.append('#define Q20_LOGO_W\t\t%d\t/* cells */' % gw)
    out.append('#define Q20_LOGO_H\t\t%d' % gh)
    out.append('#define Q20_LOGO_CELL\t\t%d\t/* panel pixels per cell side */' % cell)
    out.append('#define Q20_LOGO_COLORS\t\t%d' % len(pal))
    out.append('')
    out.append('/* 0xRRGGBB; colour 0 is the background */')
    out.append('static const u32 q20_logo_palette[Q20_LOGO_COLORS] = {')
    for i, c in enumerate(pal):
        out.append('\t0x%02x%02x%02x,\t/* %d: %d cells */' % (c[0], c[1], c[2], i, count[c]))
    out.append('};')
    out.append('')
    out.append('static const u8 q20_logo_rle[%d] = {' % len(data))
    for i in range(0, len(data), 12):
        out.append('\t' + ' '.join('0x%02x,' % b for b in data[i:i + 12]))
    out.append('};')
    out.append('')
    out.append('#endif')
    return '\n'.join(out) + '\n', (w, h, s, gw, gh, cell, grid, pal, data)


def parse_header(text):
    """for --preview: read size, palette and data back from the header"""
    import re
    d = dict((m.group(1), int(m.group(2))) for m in re.finditer(r'#define Q20_LOGO_(\w+)\s+(\d+)', text))
    pal_s = text.split('q20_logo_palette[Q20_LOGO_COLORS] = {')[1].split('};')[0]
    pal = [int(m.group(1), 16) for m in re.finditer(r'0x([0-9a-f]{6}),', pal_s)]
    rle_s = text.split('q20_logo_rle[')[1].split('{', 1)[1].split('};')[0]
    data = bytearray(int(m.group(1), 16) for m in re.finditer(r'0x([0-9a-f]{2}),', rle_s))
    return d, pal, data


def render(d, pal, data):
    flat = unrle(data, d['W'] * d['H'], d['COLORS'])
    cell = d['CELL']
    x0 = (PANEL - d['W'] * cell) // 2
    y0 = (PANEL - d['H'] * cell) // 2
    bg = pal[0]
    rgb = [(v >> 16 & 0xff, v >> 8 & 0xff, v & 0xff) for v in pal]
    rows = [[rgb[0]] * PANEL for _ in range(PANEL)]
    for i, idx in enumerate(flat):
        if not idx:
            continue
        gx, gy = i % d['W'], i // d['W']
        for y in range(y0 + gy * cell, y0 + gy * cell + cell):
            r = rows[y]
            for x in range(x0 + gx * cell, x0 + gx * cell + cell):
                r[x] = rgb[idx]
    del bg
    return rows


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('png')
    ap.add_argument('-o', '--output')
    ap.add_argument('--check')
    ap.add_argument('--preview')
    ap.add_argument('--cell', type=int, default=0, help='upper limit for the panel pixels per cell side (default: as large as fits)')
    ap.add_argument('--source-name', help='accepted for compatibility and ignored: the header comment names no source file')
    args = ap.parse_args()
    text, info = header_text(args.png, args)
    w, h, s, gw, gh, cell, grid, pal, data = info
    if args.output:
        with io.open(args.output, 'w', encoding='ascii', newline='\n') as f:
            f.write(text if isinstance(text, type(u'')) else text.decode('ascii'))
    if args.check:
        have = io.open(args.check, 'r', encoding='ascii').read()
        if have != text:
            die('%s: differs from the header made from %s' % (args.check, args.png))
    if args.preview:
        d, pal2, data2 = parse_header(io.open(args.check or args.output, 'r', encoding='ascii').read()
                                      if (args.check or args.output) else text)
        rows = render(d, pal2, data2)
        write_png(args.preview, PANEL, PANEL, rows)
        if (w, h) == (PANEL, PANEL):
            _w, _h, src = read_png(args.png)
            bad = sum(1 for y in range(PANEL) for x in range(PANEL) if src[y][x] != rows[y][x])
            if bad:
                die('the preview differs from the source in %d pixels' % bad)
            print('preview %s: all 720x720 pixels equal the source %s' % (args.preview, args.png))
    print('logo: %s %dx%d -> grid %dx%d (block %d), cell %d, %d colours, %d bytes' %
          (args.png, w, h, gw, gh, s, cell, len(pal), len(data)))


if __name__ == '__main__':
    main()
