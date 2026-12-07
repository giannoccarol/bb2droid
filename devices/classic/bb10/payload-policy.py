# SPDX-License-Identifier: Apache-2.0
# Copyright The bb2droid Authors
"""PER-DEVICE PROFILE of the BB10-side tools (Python side).

  Device:    BlackBerry Classic (Q20), SQC100-1, MSM8960
  Firmware:  BB10 10.3.3.3216

The memory policy bb10/payload/make-payload.py applies to every blob it builds: which physical
addresses a blob may never write, where the trace object must lie, and which RAM the Linux
kernel is given. make-payload.py loads this file from devices/$DEVICE/bb10 (DEVICE defaults to
classic). The C tools take the same values from device-profile.h next to this file, and
make-payload.py's self-test compares the two. Another phone or firmware needs its own copy with
its own values (devices/_template/bb10 has an empty skeleton).

Where the values come from: the RAM map in devices/classic/hardware/memory-map.csv.
"""
RAM_LO, RAM_LAST = 0x80000000, 0xFFFFFFFF
# (first, last, what is there): ranges a blob must never write. The loader checks the same four.
HARD_DENY = [
    (0x00000000, 0x7FFFFFFF, "not RAM: MMIO, IMEM page 0x2A03F000"),
    (0x80000000, 0x8FDFFFFF, "SMEM, boot data, QNX image, q6_fw, lpass, tz, efs"),
    (0xBF1F6000, 0xBF1F7FFF, "reset_info page and preservedmem TOC"),
    (0xBFFFF000, 0xBFFFFFFF, "ramdump descriptor page"),
]
PMEM_TAIL = (0xBFEFB000, 0xBFFF6FFF)          # tail of the BB10 preserved-memory area that the stock software leaves unused
RING_HALVES = (0xBFFF7000, 0xBFFFB000)        # the two halves of the stock log ring in preserved memory
RING_LEN = 0x4000
# QNX system RAM below the Linux banks (devices/classic/hardware has the RAM map): where the
# stock trustzone manager's SCM buffer can be. Its address differs from boot to boot
SCM_WINDOWS = [(0x81CC5000, 0x86432FFF), (0x8EC00000, 0x8F6FFFFF), (0x8F800000, 0x8FAFFFFF)]
SCM_DENY = 1                                  # index in HARD_DENY of the range those windows are cut out of
LINUX_BANKS = [(0x90000000, 0xBF0FFFFF), (0xC0000000, 0xFFFFFFFF)]   # the two memory banks the Linux kernel is given (ATAG_MEM)
