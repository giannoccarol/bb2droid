#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
# Copyright The bb2droid Authors
"""Draw the bb2droid boot picture: the pixel art the kernel shows on the panel
from the handoff until Android draws its first frame.

The picture is drawn on a small grid (120x120 cells) and scaled by 6 with
nearest-neighbour to the 720x720 panel, so every "pixel" stays a crisp 6x6
block.  Black background, so the panel looks off around the art.

Usage: python3 mklogo.py [out.png]        (needs Pillow; default q20_logo.png
                                           next to this script)

The Android robot is reproduced or modified from work created and shared by
Google and used according to terms described in the Creative Commons 3.0
Attribution License.  No BlackBerry logo is drawn: the keyboard motif is
generic keys.
"""
import os
import sys

from PIL import Image

N = 120          # grid cells per side
SCALE = 6        # 120 * 6 = 720
BG = (0, 0, 0)
GREEN = (61, 220, 132)      # Android green
GREEN_D = (34, 140, 84)
KEY = (58, 62, 70)          # dark key cap
KEY_HI = (92, 98, 110)
WHITE = (236, 240, 244)
GREY = (120, 126, 136)
AMBER = (255, 196, 64)

FONT = {
    'b': ["10000", "10000", "11110", "10001", "10001", "10001", "11110"],
    'd': ["00001", "00001", "01111", "10001", "10001", "10001", "01111"],
    'r': ["00000", "00000", "10110", "11001", "10000", "10000", "10000"],
    'o': ["00000", "00000", "01110", "10001", "10001", "10001", "01110"],
    'i': ["00100", "00000", "01100", "00100", "00100", "00100", "01110"],
    '2': ["01110", "10001", "00001", "00010", "00100", "01000", "11111"],
    '>': ["10000", "01000", "00100", "00010", "00100", "01000", "10000"],
    '_': ["00000", "00000", "00000", "00000", "00000", "00000", "11111"],
    ' ': ["00000"] * 7,
}


def text(img, x, y, s, color, px=1, colors=None):
    """Draw s with the 5x7 font, each font dot px cells, 1 dot between glyphs."""
    for n, ch in enumerate(s):
        g = FONT[ch]
        c = colors[n] if colors else color
        for r, row in enumerate(g):
            for k, bit in enumerate(row):
                if bit == '1':
                    rect(img, x + (n * 6 + k) * px, y + r * px, px, px, c)


def text_w(s, px=1):
    return (len(s) * 6 - 1) * px


def rect(img, x, y, w, h, c):
    for yy in range(y, y + h):
        for xx in range(x, x + w):
            if 0 <= xx < N and 0 <= yy < N:
                img.putpixel((xx, yy), c)


def key(img, x, y, w, h, c=KEY, hi=KEY_HI):
    """A key cap: rounded corners (corner cells left out), a lighter top edge."""
    rect(img, x + 1, y, w - 2, h, c)
    rect(img, x, y + 1, w, h - 2, c)
    rect(img, x + 1, y, w - 2, 1, hi)


def droid_head(img, cx, top, r, color=GREEN, eye=BG):
    """Half-disc head of radius r, antennae, two eyes. Returns the bottom row."""
    base = top + r
    for yy in range(top, base + 1):
        for xx in range(cx - r, cx + r + 1):
            dx, dy = xx - cx + 0.5, base - yy + 0.5
            if dx * dx + dy * dy <= r * r + r:
                img.putpixel((xx, yy), color)
    # antennae: short diagonal lines
    a = max(2, r // 3)
    for i in range(a):
        img.putpixel((cx - r // 2 - i, top - 1 - i), color)
        img.putpixel((cx + r // 2 + i, top - 1 - i), color)
    e = max(1, r // 6)
    ey = top + r // 2
    rect(img, cx - r // 2 - e // 2, ey, e + 1, e + 1, eye)
    rect(img, cx + r // 2 - e // 2, ey, e + 1, e + 1, eye)
    return base


def picture():
    """A square screen frame with the droid and the name, the top key row with
    the trackpad under it, and three rows of keys."""
    img = Image.new("RGB", (N, N), BG)
    # screen frame
    fx, fy, fw = 30, 12, 60
    rect(img, fx, fy, fw, 1, GREY)
    rect(img, fx, fy + fw - 1, fw, 1, GREY)
    rect(img, fx, fy, 1, fw, GREY)
    rect(img, fx + fw - 1, fy, 1, fw, GREY)
    droid_head(img, 60, 30, 16)
    s = "bb2droid"
    w = text_w(s, 1)
    text(img, (N - w) // 2, 58, s, WHITE)
    # top row: two keys, the trackpad, two keys
    ky = fy + fw + 5
    key(img, 26, ky, 12, 6)
    key(img, 40, ky, 12, 6)
    rect(img, 56, ky, 8, 6, KEY)
    rect(img, 58, ky + 2, 4, 2, GREEN)
    key(img, 68, ky, 12, 6)
    key(img, 82, ky, 12, 6)
    # three rows of keys
    for row in range(3):
        for col in range(10):
            key(img, 26 + col * 7, ky + 9 + row * 6, 6, 5)
    return img


def main():
    here = os.path.dirname(os.path.abspath(__file__))
    out = sys.argv[1] if len(sys.argv) > 1 else os.path.join(here, "q20_logo.png")
    big = picture().resize((N * SCALE, N * SCALE), Image.NEAREST)
    # Pixels only: no text chunks, no time stamp.
    big.save(out, format="PNG")
    print("wrote %s (%dx%d)" % (out, big.size[0], big.size[1]))


if __name__ == "__main__":
    main()
