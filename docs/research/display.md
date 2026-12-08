<!-- SPDX-License-Identifier: Apache-2.0 -->
<!-- Copyright The bb2droid Authors -->

> Imported from [giannoccarol/blackberry-classic-android](https://github.com/giannoccarol/blackberry-classic-android/blob/3854e107a90749ecff132adb32614dd60ff33756/docs/hardware/display.md), research done on a
> Classic SQC100-1 with BB10 10.3.3.3216 before this fork existed (commit 3854e10). Links to
> tools and raw results point to that repository at that commit. Where bb2droid's own
> documentation says otherwise, bb2droid's is the newer finding.

# Display

Phone: Classic SQC100-1, OS 10.3.3.3216. Date: 2026-12-06.
Sources: `tools/phase1/fbprobe.sh` and `tools/phase1/dsiprobe.py`, read-only, raw output in
[results/fbprobe-sqc100-1-10.3.3.3216.txt](https://github.com/giannoccarol/blackberry-classic-android/blob/3854e107a90749ecff132adb32614dd60ff33756/results/fbprobe-sqc100-1-10.3.3.3216.txt) and
[results/dsiprobe-sqc100-1-10.3.3.3216.txt](https://github.com/giannoccarol/blackberry-classic-android/blob/3854e107a90749ecff132adb32614dd60ff33756/results/dsiprobe-sqc100-1-10.3.3.3216.txt);
BB10's hardware address table (`/proc/boot/libhwio_asic_8960.so`, `HWIOBaseMap`); BB10's
system log. The meaning of each register comes from the MSM8960 kernel
(`drivers/video/msm/mdp4*.c`, `mipi_dsi_host.c`, `arch/arm/mach-msm/clock-8960.c`,
`footswitch-8x60.c`, `include/mach/iommu_hw-8xxx.h`). All rows are **verified** unless marked.

## Blocks

| Block | Physical address | Source |
|---|---|---|
| MMSS clock controller (MMSS_CC) | 0x04000000 | HWIO table |
| MIPI DSI 1 | 0x04700000 | HWIO table |
| MDP 4 (display processor) | 0x05100000 | HWIO table |
| SMMU of MDP port 0 / port 1 | 0x07500000 / 0x07600000 | HWIO table |

## Panel and link

- 720x720. BB10's display driver (`librim_msm_lcd.so.1`, log tag `lcdif`) reports
  `panelId=0x310F`, and skips the panel init when the bootloader's splash is still active.
- **DSI command mode**: `DSI_CTRL` = 0x30000135 (enabled, command mode, data lanes 0 and 1,
  clock lane; bits 28-29 not used by the Linux driver), and MDP's `DISP_INTF_SEL` = 0x8a
  (bit 7: primary output is DSI command mode). The panel keeps the picture in its own
  memory; MDP only sends a frame when BB10 has a new one.
- Standard DCS commands for frame data (DSI +0x40 = 0x00013c2c: write_memory_start 0x2c,
  write_memory_continue 0x3c).

## What is on the screen

One layer, on MDP pipe RGB1. The other pipes hold a 32x32 placeholder with no buffer.

| | Value | Meaning |
|---|---|---|
| Size | 720x720 at 0,0 | source and destination |
| Stride | 2944 bytes | 720 x 4 rounded up to 128 |
| Format | 0x000267ff | 32 bpp, 8 bits per channel, alpha on, tight unpack |
| Unpack pattern | 0x03020001 | bytes in memory B, G, R, A (Linux fbdev: `a8r8g8b8`) |
| Overlay 0 | ROI 720x720, direct out | blended straight into DMA_P, no write-back |
| Buffer | 0x01c00000, later 0x01400000 | I/O virtual addresses: BB10 flips between buffers |

MDP reads memory through its SMMU. All four MDP contexts (two per SMMU) are on
(`SCTLR` 0x3) with the same page table (`TTBR0` 0x81ef8020, `TTBCR` 0). Walking it:
I/O address 0x01400000 is physical **0x8F000000**, one contiguous run of 0x206000 bytes.
That lies in the 11 MiB QNX RAM block 0x8EC00000-0x8F6FFFFF of the
[RAM map](https://github.com/giannoccarol/blackberry-classic-android/blob/3854e107a90749ecff132adb32614dd60ff33756/docs/hardware/ram-map.md). The page table itself sits in ordinary QNX RAM.

## Power while the screen is on

With a still picture BB10 switches MDP and the DSI link clocks off, and the panel goes on
showing the picture from its own memory. MDP registers then read 0x00004000 everywhere (no
bus hang on this phone, but no real values either). They are only readable while something
moves on the screen.

| MMSS_CC register | Still | Moving (two runs) | Bits that change |
|---|---|---|---|
| AHB_EN (+0x008) | 0xd5000002 | 0xd500840a, 0xd508840e | 10 mdp_p_clk, 15 smmu_p_clk, 3, 2, 19 |
| MAXI_EN (+0x018) | 0x040007f9 | 0x058007f9, 0x050007f9 | 23 mdp_axi_clk, 24 |
| MISC_CC (+0x058) | 0 | 0x40 | 6 mdp_vsync_clk |
| MDP_CC (+0x0c0) | 0x80ff0880 | 0x80ff08a5 | 0 mdp_clk, 2 root, 5 |
| DSI1_BYTE_CC (+0x090) | 0x80ff0000 | 0x80ff0005, 0x80ff0000 | 0 byte clock, 2 root |
| DSI1_ESC_CC (+0x0cc) | 0 | 0x5, 0 | 0 escape clock, 2 root |
| MDP_GFS_CTL (+0x190) | 0x31f | 0x31f | MDP power switch stays on |

DSI's register clocks (AHB_EN bits 9 and 18) are on only now and then, in both states.
AHB_EN bits 2, 3 and 19 and MAXI_EN bit 24 are GPU clocks (gfx2d1, gfx3d, gfx2d0,
gmem_axi): BB10 composes its picture on the GPU; the display does not need them.

### All the clocks, 20 s sampled (dsiprobe)

33 distinct MMSS_CC states in 66314 samples. BB10 switches each group on its own:

| Group | Off | On | Registers |
|---|---|---|---|
| MDP registers | AHB_EN bit 10 = 0 | 1 | mdp_p_clk |
| MDP core | MDP_CC 0x80ff0880 | 0x80ff08a5 | enable, root, M/N:D; MDP_NS 0x003ec002, MD1 0x1fa |
| MDP vsync | MISC_CC 0 | 0x40 | mdp_vsync_clk |
| MDP bus | MAXI_EN bit 23 = 0 | 1 | mdp_axi_clk |
| DSI registers | AHB_EN bits 9, 18 = 0 | 1 | dsi1_m_p_clk, dsi1_s_p_clk |
| DSI core | +0x04c 0 | 0x5 | NS +0x054 = 0x3 |
| DSI pixel | +0x130 0x80ff0080 | 0x80ff00a5 | MD +0x134 = 0x1fc, NS +0x138 = 0xfd0003 |
| DSI byte | +0x090 0x80ff0000 | 0x80ff0005 | NS +0x0b0 = 0x1 |
| DSI escape | +0x0cc 0 | 0x5 | NS +0x11c = 0x1000 |

The NS and MD registers (sources and dividers) are the same in every state; only the
enable bits move. MDP's power switch stayed on in all samples.

## DSI PLL and PHY

The DSI PLL is **off** whenever the link clocks are off (`PLL_CTRL_0` = 0, `PLL_STATUS`
bit 0 = 0) and on while they run (`PLL_CTRL_0` = 1, status ready). Its control registers
1-19 read:

| +0x | 204 | 208 | 20c | 210 | 214 | 218 | 21c | 220 | 224 | 228 | 22c | 230 | 234 | 238 | 23c | 240 | 244 | 248 | 24c |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| PLL on | d9 | 71 | da | 00 | 40 | 03 | 62 | 41 | 0f | 07 | 00 | 00 | 00 | 00 | 02 | 00 | 20 | 00 | 01 |
| PLL off | 0e | 30 | c0 | 00 | 40 | 03 | 62 | 40 | 07 | 07 | 00 | 1a | 00 | 00 | 02 | 00 | 20 | 00 | 02 |

The "on" row has the same layout as the PLL tables of the MSM8960 panel drivers in our
kernel tree (feedback divider in +0x204..+0x20c, byte clock divider - 1 in +0x224, DSI
clock divider - 1 in +0x228). Whether +0x230 and +0x24c read back what was written is
**unknown**.

Unchanged between the two states: `DSI_CLK_CTRL` 0x23f, `TRIG_CTRL` 0x4 (DMA trigger by
software, no MDP trigger), PHY control (+0x470.. 0x47, 0, 0, 0x10), strength (0xff, 0,
0x06), timing (+0x440..+0x46c: 85 1e 14 00 43 4c 18 21 22 03 04 a0), regulator
(3, 0xa, 4, 0, 0x20), lane configs, calibration status 1. So the PHY stays configured;
only the PLL and the clocks are switched.

MDP, while drawing: interrupt enable 0x100, status 0x4800; tear check off (+0x20c = 0),
so MDP does not wait for the panel's TE signal; +0x128 = 0x2d0 (720), +0x200 = 0x000500da,
+0x210 = 0x26, +0x21c = 0x2d1 (sync settings, unused while tear check is off).

## Writing from a running BB10 (2026-12-06): do not

Two write tests, raw output in
[results/display-write-tests-sqc100-1-10.3.3.3216.txt](https://github.com/giannoccarol/blackberry-classic-android/blob/3854e107a90749ecff132adb32614dd60ff33756/results/display-write-tests-sqc100-1-10.3.3.3216.txt):

- `kicktest.py` turned on MDP's clocks to send a test picture; MDP still read 0x00004000
  and the test stopped before drawing anything. By the time it undid its writes, AHB_EN
  held a value never seen in the read-only samples.
- `clkdiag.py` set only mdp_p_clk and mdp_clk and read back at once. The writes reach the
  registers, and MDP answers (version 0x04030303) when both are on. But once BB10 rewrote
  AHB_EN whole within microseconds of our write, dropping our bit: BB10's clock driver
  keeps its own copy of these registers. In the same second BB10 logged `Unable to turn ON
  clock: cc_mdp_clk` (qcore) and `MMPM_Request FAILED` (display): our clean-up cleared a
  bit BB10 had set meanwhile. After that BB10 started reading the panel's status over DSI
  every 20 s or so; the panel answered normally, but a few minutes later the screen was
  black, switching on and off, and the USB link to the PC was gone. A forced power-key
  reset (reset cause "user forced", no watchdog) brought the phone back clean: no display
  error in the next boot, root back as usual.

So the display path cannot be tested from BB10 by touching clocks: BB10's clock driver
and ours fight. It can only be tried with QNX stopped on both cores, from the loader.

## What it means for Linux

- Handing over with the display untouched leaves BB10's last picture on the panel.
- To show Linux's own framebuffer, the kernel (or the loader, just before the jump) has to:
  1. turn on the MDP and DSI clocks above, and start the DSI PLL if it is off (write
     control 1-19, then 1 to control 0, wait for status bit 0);
  2. give MDP a buffer it can reach: BB10's SMMU page table is in RAM that Linux will reuse,
     so the plan is to put the MDP SMMU contexts in bypass (`SCTLR` bit 0 off) and write a
     physical address into RGB1's source register (+0x10);
  3. start a frame transfer each time the picture changes, or at a fixed rate: write 0 to
     MDP + 0x0004 (overlay 0 start), as the MSM8960 driver does for DSI command mode
     (`mdp_pipe_kickoff`, `MDP_OVERLAY0_TERM`).
- simplefb then describes that buffer: `classicfb=<phys>,720x720,2944,a8r8g8b8,mdp`; the
  kernel's board file does steps 1-3 when `mdp` is given
  ([phase1/kernel.md](https://github.com/giannoccarol/blackberry-classic-android/blob/3854e107a90749ecff132adb32614dd60ff33756/docs/phase1/kernel.md)). Not tried on the phone yet.
