<!-- SPDX-License-Identifier: Apache-2.0 -->
<!-- Copyright The bb2droid Authors -->

> Imported from [giannoccarol/blackberry-classic-android](https://github.com/giannoccarol/blackberry-classic-android/blob/3854e107a90749ecff132adb32614dd60ff33756/docs/hardware/ram-map.md), research done on a
> Classic SQC100-1 with BB10 10.3.3.3216 before this fork existed (commit 3854e10). Links to
> tools and raw results point to that repository at that commit. Where bb2droid's own
> documentation says otherwise, bb2droid's is the newer finding.

# RAM map

Phone: Classic SQC100-1, OS 10.3.3.3216. Date: 2026-12-06.
Source: QNX system page of the running BB10, `pidin syspage=asinfo` and `pidin syspage=hwinfo`
(collected by `tools/phase0/dump.sh info`). All rows are **verified** unless marked.

2 GiB of RAM, physical 0x80000000-0xFFFFFFFF. Two Krait cores (CPUID 0x511F04D4) at 1512 MHz.

| Start | End | Size | Name in BB10 | What it is |
|---|---|---|---|---|
| 0x80000000 | 0x801FFFFF | 2 MiB | smem | Qualcomm shared memory with the modem and RPM |
| 0x80200000 | 0x8023FFFF | 256 KiB | brl_readram | bootloader data |
| 0x80240000 | 0x80286FFF | small | startup_log, persistdata, bootrommetrics, hwv, mct, bootromdata, osmetrics, hwioconfig | 4 KiB pages handed over by the bootloader |
| 0x8029EAC4 | 0x80343BC7 | 0.6 MiB | startup | QNX startup code |
| 0x80343BC8 | 0x81CC4227 | 25.5 MiB | imagefs / bootram | boot image (`/proc/boot`) |
| 0x81CC5000 | 0x86432FFF | 87.4 MiB | sysram | QNX free RAM |
| 0x86433000 | 0x883FFFFF | 31.8 MiB | (not listed) | **unknown** |
| 0x88400000 | 0x8D3FFFFF | 80 MiB | q6_memory_hole (hwinfo) | modem software |
| 0x8D400000 | 0x8D9FFFFF | 6 MiB | q6_fw | modem firmware |
| 0x8DA00000 | 0x8EBFFFFF | 18 MiB | lpass | audio DSP |
| 0x8EC00000 | 0x8F6FFFFF | 11 MiB | sysram | QNX free RAM |
| 0x8F700000 | 0x8F7FFFFF | 1 MiB | tz | TrustZone |
| 0x8F800000 | 0x8FAFFFFF | 3 MiB | sysram | QNX free RAM |
| 0x8FB00000 | 0x8FDFFFFF | 3 MiB | efs | modem file system cache |
| 0x8FE00000 | 0xBF1F5FFF | 754 MiB | sysram | QNX free RAM |
| 0xBF1F6000 | 0xBF1F6FFF | 4 KiB | reset_info | reset reason |
| 0xBF1F7000 | 0xBFFF6FFF | 14 MiB | preservedmem | kept across warm resets |
| 0xBFFF7000 | 0xBFFFEFFF | 32 KiB | ringbuffer, inactive_ringbuffer | kernel log buffers |
| 0xBFFFF000 | 0xBFFFFFFF | 4 KiB | ramdump | crash dump marker |
| 0xC0000000 | 0xFFFFFFFF | 1 GiB | sysram | QNX free RAM |

Outside RAM: shared IMEM at 0x2A03F008 holds the reset cause.

## What it means for Linux

- The first 256 MiB (0x80000000-0x8FFFFFFF) is mapped 1:1 by QNX (`/memory/1to1`) and holds
  every carve-out shared with the modem, the audio DSP and TrustZone. Linux must keep them
  reserved: smem, q6_memory_hole, q6_fw, lpass, tz, efs.
- The usual MSM8960 kernel address 0x80200000 falls on `brl_readram`. Whether that page is
  still needed after BB10 has booted is **unknown**; the loader can avoid the question by
  placing the kernel higher (for example in 0x8FE00000-0xBF1F5FFF).
- The 31.8 MiB hole at 0x86433000 is not named in the system page. Until we know what uses
  it, Linux treats it as reserved.
- The modem layout differs from Android MSM8960 phones (modem at 0x88400000 here), so a
  stock MSM8960 memory map cannot be reused as is.
