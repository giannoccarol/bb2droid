<!-- SPDX-License-Identifier: Apache-2.0 -->
<!-- Copyright The bb2droid Authors -->

# Vibration

The Classic has one motor with a turning weight on the PM8922's `VIB_DRV` output (PMIC `0x04A`). The kernel's `board-q20-vib.c` offers it as
`/sys/class/timed_output/vibrator`: `enable` takes the time in ms, `vtg_level` the voltage in tenths of a volt (12 to 30; 25 to 30 before
kernel patch 0236). Nothing can turn it backwards, so nothing brakes it.

## What the motor does (2026-12-30)

Measured on this fork's phone, flat on a table, with its own accelerometer (LIS3DSH read over `/dev/i2c-12` at about 1000 samples a second,
4 g range). The number is the highest acceleration of a trial, without the slow part (the mean of the 12 ms around each sample is taken
off), the median of 2 to 5 trials. The noise is about 0.025 g.

One push at 3.0 V:

| Driven for | Peak | Above 0.05 g, from the start of the push |
|---|---|---|
| 6 to 18 ms | noise | never |
| 20 ms | 0.04 g | never |
| 24 ms | 0.07 g | 25 to 28 ms |
| 28 ms | 0.09 g | 25 to 40 ms |
| 32 ms | 0.15 g | 25 to 50 ms |
| 38 ms | 0.24 g | 30 to 65 ms |
| 45 ms | 0.38 g | 26 to 74 ms |
| 55 ms | 0.54 g | 25 to 91 ms |
| 70 ms | 0.69 g | 29 to 111 ms |
| 90 ms | 0.83 g | 28 to 135 ms |
| 110 ms | 0.97 g | 28 to 169 ms |
| 180 ms | 1.10 g | 28 to 236 ms |

A steady vibration, by voltage: 0.78 g at 2.5 V, 0.83 at 2.6, 0.87 at 2.7, 0.91 at 2.8, 0.94 at 2.9, 0.97 at 3.0. Below 2.5 V has not been
measured yet.

What follows from it:

- Up to 0.3.13 every touch was one push of 20 ms, which this sensor can hardly tell from noise.
- BB10's range of voltages changes the strength by a fifth. The length of the push changes it tenfold.
- It takes 25 ms until anything is felt, and what is longer than about 60 ms is felt as a buzz and not as a click (the owner's word on it too).

## The service

`devices/classic/android-11/device/vibrator` is the service of the Lumia 950 and 950 XL (`msft/cityman_mainline`), which began as
davigamer987's of the OnePlus 2, on Android 11's AIDL interface and on `timed_output`. Every effect is one push at 3.0 V whose length gives
its strength; the table above is in `Motor.h`, the strengths are in `Vibrator.cpp`:

| Effect | Light, medium, strong |
|---|---|
| Texture tick (a row of a list) | 24, 26, 30 ms |
| Tick | 26, 30, 35 ms |
| Click (a key, a tap) | 30, 35, 43 ms |
| Heavy click (a long press) | 35, 43, 50 ms |
| Thud | 43, 50, 55 ms |

Medium is Android's default; the setting for the touch vibration picks one of the three. Of 26, 35, 43 and 50 ms, felt
in the hand one after the other, the owner chose 35 ms for a key (2026-12-30). What an app asks for by time is played as such a push
when it is shorter than 90 ms, with 20 ms added, the time in which nothing is felt. Longer vibrations get the voltage for their
strength. A notification without a vibration of its own gives two short beats instead of Android's two of 350 ms (`config.xml` in `overlay`).

`Q20_VIBRATOR_HAL := lineage` builds LineageOS's service again.
