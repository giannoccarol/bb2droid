<!-- SPDX-License-Identifier: Apache-2.0 -->
<!-- Copyright The bb2droid Authors -->

# ram-map

A developer tool, published as it is and not supported. It is not part of the handoff.

`ram-map` is a small BB10 program that prints the physical address map BB10 reports: every
entry of the address-space table in the QNX system page, with start, end and full name
(`/memory/ram/sysram` and so on). It uses only the public `<sys/syspage.h>` interface, needs no
privilege and changes nothing.

Use it when you port to another BB10 phone, or to another hardware revision, to learn which
RAM ranges exist and which ones the boot firmware has reserved. Those ranges decide the memory
layout given to Linux in the boot parameters (`devices/classic/hardware/memory-map.csv` for the Classic,
`kernel/msm8960/make-atags.py`).

## Build

    bash tools/ram-map/build.sh

Inputs are the same as for the tools under `bb10/`: the Android NDK r23c in
`local/android-ndk-r23c`, the BB10 NDK target sysroot in `local/bb10-sysroot`, and the Docker
image `bb2droid-bb10-build` for the linker. Like them it is linked with the project's own start-up
code (`bb10/common`), and the build fails if anything from the BB10 SDK other than the reference
to `libc.so.3` appears in the link map. Output: `out/ram-map`.

## Run

Copy `out/ram-map` to the phone and run it from a shell under BB10; it prints to standard
output:

    Section:asinfo offset:0x.... size:0x.... elsize:0x20
      0000) 0000000000000000-00000000ffffffff o:ffff /memory
      ...

The output describes your own handset. Keep it out of the repository; publish only the layout
facts that hold for the model.
