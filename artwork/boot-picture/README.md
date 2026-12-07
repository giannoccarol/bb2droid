<!-- SPDX-License-Identifier: Apache-2.0 -->
<!-- Copyright The bb2droid Authors -->
# Boot picture

The pixel art the kernel shows on the panel from the handoff until Android
draws its first frame: a square screen frame with the Android head and
"bb2droid", and under it a top key row with the trackpad and three rows of
keys.

- The Android robot is reproduced or modified from work created and shared by Google and
  used according to terms described in the Creative Commons 3.0 Attribution License.
- No BlackBerry logo is drawn; the keyboard is generic keys.

| File | What it is |
|---|---|
| `q20_logo.png` | the picture, 720×720 (a 120×120 grid, each cell 6×6 pixels), black background; pixel data only |
| `mklogo.py` | draws the picture (needs Pillow): `python3 mklogo.py [out.png]` |
| `gen-logo-header.py` | turns the PNG into the C header `board-q20-display-logo.h` (a palette of up to 16 colours and run-length codes); standard library only |
| `host-draw-test.py` | compiles the kernel's drawing function on the host and compares its 720×720 result with the PNG |

## How it reaches the kernel

The kernel does not read the PNG. A patch of the series in
`kernel/msm8960/patches` adds `arch/arm/mach-msm/board-q20-display-logo.h`,
which is the output of `gen-logo-header.py`, and the display code that
unpacks it (`q20_fb_step_logo()` in `board-q20-display.c`, built by both
Android configurations, `q20_android_defconfig` and
`q20_android_test_defconfig`). To change the picture:

    python3 mklogo.py                      # or edit q20_logo.png by other means
    python3 -I gen-logo-header.py q20_logo.png -o board-q20-display-logo.h
    python3 -I gen-logo-header.py q20_logo.png --preview preview.png

then replace the header in the kernel patch that carries it and rebuild the
kernel. The picture must stay pixel art: one colour per grid cell, at most 16
colours; the colour of the top-left cell fills the rest of the panel.

## Test

    python3 host-draw-test.py

Needs a C compiler. It rebuilds `board-q20-display.c` and the header from the
patch series, checks that the header's palette and data are what
`gen-logo-header.py` makes from `q20_logo.png`, runs the kernel's drawing
function and compares all 518400 pixels with the PNG, and checks that damaged
data is refused. It ends with `host-draw-test OK`. Scratch files go to `out/`.
