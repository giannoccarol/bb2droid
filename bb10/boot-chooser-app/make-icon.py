#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
# Copyright The bb2droid Authors
"""Draws the app icon (90x90 RGBA PNG: the Classic home screen shows icons at most 90 pixels wide and high)
with the standard library only, on a 110-unit canvas: an Android-green rounded tile (light top, darker bottom)
with the white head of the Android robot and a white two-way arrow under it (BB10 <-> Android). 4x4
supersampling for smooth edges.

The Android robot is reproduced or modified from work created and shared by Google and used according to terms
described in the Creative Commons 3.0 Attribution License.

usage: make-icon.py OUT.png
"""
import struct
import sys
import zlib

W = H = 90
UNIT = 110.0 / W   # shapes below are in 110-unit coordinates
SS = 4
# A light, saturated tile: a dark tile disappears into the dark BB10 home screen at 90 px.
TILE_TOP = (72, 228, 146)
TILE_BOTTOM = (40, 190, 112)
WHITE = (255, 255, 255)
EYE = (40, 190, 112)


def inside_rrect(x, y, x0, y0, x1, y1, r):
    if x < x0 or x > x1 or y < y0 or y > y1:
        return False
    cx = min(max(x, x0 + r), x1 - r)
    cy = min(max(y, y0 + r), y1 - r)
    return (x - cx) ** 2 + (y - cy) ** 2 <= r * r


def seg_dist(px, py, ax, ay, bx, by):
    dx, dy = bx - ax, by - ay
    t = max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / (dx * dx + dy * dy)))
    qx, qy = ax + t * dx, ay + t * dy
    return ((px - qx) ** 2 + (py - qy) ** 2) ** 0.5


def color_at(x, y):
    """Colour of one sample point (110-unit canvas), None = transparent."""
    if not inside_rrect(x, y, 5, 5, 105, 105, 22):
        return None
    # head: upper half disc, centre (55, 60), radius 27
    hx, hy, hr = 55.0, 60.0, 27.0
    if y <= hy and (x - hx) ** 2 + (y - hy) ** 2 <= hr * hr:
        for ex in (44.5, 65.5):  # eyes
            if (x - ex) ** 2 + (y - 47.0) ** 2 <= 3.6 ** 2:
                return EYE
        return WHITE
    # antennae
    if seg_dist(x, y, 40, 36, 32, 24) <= 2.4 or seg_dist(x, y, 70, 36, 78, 24) <= 2.4:
        return WHITE
    # two-way arrow under the head: shaft y=80, heads at both ends
    if seg_dist(x, y, 36, 80, 74, 80) <= 2.6:
        return WHITE
    for (tx, sx) in ((27.0, 1.0), (83.0, -1.0)):
        u = (x - tx) * sx
        if 0 <= u <= 12 and abs(y - 80) <= u * 8.5 / 12:
            return WHITE
    t = (y - 5) / 100.0
    return tuple(int(TILE_TOP[i] + (TILE_BOTTOM[i] - TILE_TOP[i]) * t) for i in range(3))


def main():
    if len(sys.argv) != 2:
        sys.exit('usage: make-icon.py OUT.png')
    rows = bytearray()
    for py in range(H):
        rows.append(0)
        for px in range(W):
            acc = [0, 0, 0, 0]
            for sy in range(SS):
                for sx in range(SS):
                    c = color_at((px + (sx + 0.5) / SS) * UNIT, (py + (sy + 0.5) / SS) * UNIT)
                    if c is not None:
                        acc[0] += c[0]
                        acc[1] += c[1]
                        acc[2] += c[2]
                        acc[3] += 255
            n = SS * SS
            a = acc[3] // n
            if a:
                cov = acc[3] / 255
                rows += bytes((int(acc[0] / cov), int(acc[1] / cov), int(acc[2] / cov), a))
            else:
                rows += b'\0\0\0\0'

    def chunk(kind, data):
        return struct.pack('>I', len(data)) + kind + data + struct.pack('>I', zlib.crc32(kind + data) & 0xffffffff)

    png = b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('>IIBBBBB', W, H, 8, 6, 0, 0, 0))
    png += chunk(b'IDAT', zlib.compress(bytes(rows), 9)) + chunk(b'IEND', b'')
    with open(sys.argv[1], 'wb') as f:
        f.write(png)


if __name__ == '__main__':
    main()
