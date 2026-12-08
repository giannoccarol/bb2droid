<!-- SPDX-License-Identifier: Apache-2.0 -->
<!-- Copyright The bb2droid Authors -->

> Imported from [giannoccarol/blackberry-classic-android](https://github.com/giannoccarol/blackberry-classic-android/blob/3854e107a90749ecff132adb32614dd60ff33756/docs/phase1/loader.md), research done on a
> Classic SQC100-1 with BB10 10.3.3.3216 before this fork existed (commit 3854e10). Links to
> tools and raw results point to that repository at that commit. Where bb2droid's own
> documentation says otherwise, bb2droid's is the newer finding.

# Phase 1: loader

Goal of the loader: from a running BB10, put a Linux kernel and initramfs in RAM, stop QNX
(both cores, interrupts, MMU, caches, watchdogs) and jump to the kernel.

## What a process can do (verified 2026-12-06, OS 10.3.3.3216)

`tools/phase1/privprobe.py`, run by root as devuser:

```sh
on -u 100:132 -A io,allow,nonroot -A mem_phys,allow,nonroot -e PYTHONHOME=/usr \
    /base/usr/bin/python3.2 /accounts/devuser/privprobe.py
```

| Check | Result |
|---|---|
| Anonymous memory mapped `PROT_EXEC`, our bytes written and called | works: our own code runs |
| `ThreadCtl(_NTO_TCTL_IO)` | works |
| CPU mode before and after `ThreadCtl` (`mrs r0, cpsr`) | **USR** both times (cpsr 0x80000010) |
| `mmap_device_memory` of physical RAM, read-only (0x80281000) | works, reads the `HWIO` table |

The same results came without the `-A` options: a devuser process started by root with
`on` keeps these abilities.

So native code can run, and physical memory is reachable, but I/O privilege does not make
a thread privileged on QNX/ARM: user mode cannot turn off the MMU or caches, or mask
interrupts for the whole CPU.

## Privileged code (verified 2026-12-06)

`tools/phase1/isrprobe.py` attaches a 7-instruction handler to the system clock interrupt
(vector 18) for 0.2 s, from the same kind of process:

```sh
on -u 100:132 -A io,allow,nonroot -A interrupt,allow,nonroot -A mem_lock,allow,nonroot \
    -e PYTHONHOME=/usr /base/usr/bin/python3.2 /accounts/devuser/isrprobe.py
```

| Check | Result |
|---|---|
| `InterruptAttach(18, ...)` with `_NTO_INTR_FLAGS_END` | works |
| Calls in 0.2 s | 200 (the 1 kHz clock tick) |
| CPU mode inside the handler | **SVC** (cpsr 0x20000113) |
| Handler writes to the process's memory | works (the process's address space is mapped) |
| `InterruptDetach`, phone afterwards | works, no reboot |

So the loader can run its own code in the kernel's privileged mode. Its last step can be an
interrupt handler that never returns: mask interrupts, clean the caches, turn the MMU off
from identity-mapped code, and jump to the kernel.

## Second core and watchdogs (read 2026-12-06)

`tools/phase1/cpuprobe.py`, raw output in
[results/cpuprobe-sqc100-1-10.3.3.3216.txt](https://github.com/giannoccarol/blackberry-classic-android/blob/3854e107a90749ecff132adb32614dd60ff33756/results/cpuprobe-sqc100-1-10.3.3.3216.txt).

- QNX runs SMP on both Krait cores (`procnto-smp-instr`); BB10's power manager puts core 1
  to rest when idle (its SPM status changes over time) rather than taking it offline.
- **The clock interrupt goes to core 0 only**: our handler on vector 18 ran 498 times in
  0.5 s, all on core 0. QNX vector numbers are GIC interrupt IDs (vector 18 is GIC ID 18,
  enabled in GICD_ISENABLER0).
- **Every device interrupt targets core 0** (GICD_ITARGETSR); core 1 gets only QNX's IPIs and
  its own timer. GIC: one distributor at 0x02000000, 288 interrupts, 2 CPU interfaces.
- **The Krait power and timer blocks read as constants from a user process**: ACC all 0,
  every SAW2 register 0xa4, the timer block 0 everywhere, counters included. At first
  taken for TrustZone protection; **corrected** after the first real start: read from a
  handler in SVC mode (`tools/phase1/tmrprobe.py`, `svcpeek.py`, raw output in
  [results/svcpeek-sqc100-1-10.3.3.3216.txt](https://github.com/giannoccarol/blackberry-classic-android/blob/3854e107a90749ecff132adb32614dd60ff33756/results/svcpeek-sqc100-1-10.3.3.3216.txt))
  they show real values: running timers, ACC power control 0x80 on both cores, SAW2
  status. Only unprivileged accesses are refused, so Linux sees them.
- **Apps watchdog** (WDT0 of core 0, 0x0208A038): bark time 0x18ff38 (50 s), bite time
  0x1b7f24 (55 s), status counting; WDT1 unused (all 0). BB10's `watchdog` process cannot
  reach it from user mode either: the kick that counts is the one in its bark interrupt
  handler ("Kicked from bark isr"). With QNX stopped nobody kicks, hence the reset of the
  first real start. Kick: write 1 to 0x0208A038, in a privileged mode.
- BB10's `watchdog` process kicks the "AP" (Krait) watchdog and the charger's "thermal" one
  every 40 s; its PMIC watchdog and GPIO "kill switch" are not enabled on this phone. It
  can disable them itself (`-d <mask>`). The charger watchdog does not reset the phone: on
  expiry the charger falls back to autonomous mode (Linux disables it at probe).

Plan for core 1: point an unused device interrupt at core 1 and attach our handler to it;
core 1 then enters our code in SVC mode, like core 0 does with the clock interrupt, and
can be parked there (MMU off, waiting on a flag in reserved memory) right before core 0
jumps.

**Tested** with `tools/phase1/cpu1isr.py`, raw output in
[results/cpu1isr-sqc100-1-10.3.3.3216.txt](https://github.com/giannoccarol/blackberry-classic-android/blob/3854e107a90749ecff132adb32614dd60ff33756/results/cpu1isr-sqc100-1-10.3.3.3216.txt):
GIC interrupt 47 (edge-triggered, non-secure group, free on the Classic) pointed at core 1
and made pending runs our handler **on core 1**. One more call came on core 0 right when
the handler was attached, before the interrupt was pointed at core 1: an old edge latched
on the unused line, delivered as soon as QNX enabled it. So the parking handler must check
the core number (MPIDR) and return at once on core 0. QNX ran on normally after both runs.

## The loader (tools/loader, 2026-12-06: first real start done, see below)

| File | What it is |
|---|---|
| `takeover.S` | the code that stops QNX: two interrupt handlers, 1.4 KB, no literal pools |
| `build.sh` | assembles it with the LineageOS GCC 4.9: `takeover.bin` and entry offsets |
| `plan.py` | memory plan, ATAGS, Linux RAM banks, page table, parameter block (Python 3.2) |
| `loader.py` | runs on the phone; dry run by default, `--go` to really start Linux |
| `crumbs.py` | after a reset, reads how far the last run got |
| `pmemscan.py` | which parts of BB10's preserved memory hold data (read-only) |
| `test_plan.py`, `test_loader.py` | 21 tests on the PC (offsets against the assembly, banks against the carve-outs, overlaps, a full build step with fake allocations) |

### Memory

| Physical | What |
|---|---|
| 0x80200100 | ATAGS (`PHYS_OFFSET` 0x80200000 is fixed in the kernel) |
| 0x80208000-0x81400000 | decompressed kernel (`_end` is 0x8123c2d0 today), kept free |
| 0x82000000 | zImage, copied there and started there |
| 0x83000000 | initramfs, up to 0x86400000 |
| 0x8f000000 | simplefb framebuffer (the board file removes it from Linux RAM) |
| 0xbfe00000 | progress word, in a 1984 KiB block of BB10's preserved memory that BB10 leaves zero; optional |
| QNX gives it | work area: page table, parameters, ATAGS, takeover code |

Linux RAM (ATAG_MEM): 0x80200000-0x86400000, 0x8ec00000-0x8f700000, 0x8f800000-0x8fb00000,
0x8fe00000-0xbf1f6000 and 0xc0000000-0xfffff000, minus the work area (core 1 stays parked
in its code). Left out: smem, the unknown block 0x86433000-0x883fffff, modem, modem
firmware, audio DSP, TrustZone, modem file system cache, reset info, preserved memory, log
buffers. Command line by default: `console=tty0 classicfb=0x8f000000,720x720,2944,a8r8g8b8,mdp
maxcpus=1 loglevel=8 ignore_loglevel rdinit=/init`.

### Sequence

`loader.py` allocates the work area and the zImage and initramfs buffers as physically
contiguous, non-cached memory from QNX (retrying if one lands on a destination), maps the
work area a second time, executable, at a virtual address with the same offset inside its
MiB as its physical address, writes everything and reads it back. With `--go` it waits
(`--delay`, to unplug USB), attaches `cpu1_entry` to GIC 47, sets `P_GO`, and attaches
`cpu0_entry` to the clock interrupt. Then, within a millisecond:

1. **core 0**, in the clock handler: masks interrupts, points GIC 47 at core 1 and makes it
   pending, switches to our page table (RAM 1:1 Normal non-cacheable, peripherals 1:1
   Device, the code's MiB also at its QNX address; TEX remap off) and continues at the
   code's physical address;
2. **core 1**, in the GIC 47 handler: same switch, completes GIC 47, drops the cache lines
   of our buffers, cleans and invalidates its L1, turns its MMU off, says so in `P_PARKED`
   and waits (`wfe`) for a start address in `P_RELEASE`;
3. **core 0** drops the cache lines of our buffers, waits for core 1 (or stops with
   progress 0xe01), completes the clock interrupt in the GIC and clears its active state
   (Linux uses the same interrupt for its timer), turns the distributor off, cleans and
   invalidates L1 and L2, turns its MMU and caches off, copies ATAGS, zImage and initramfs
   and checks each copy against its sum (or stops with 0xe02), invalidates the caches and
   jumps to the zImage with r0 = 0, r1 = 3396, r2 = 0x80200100.

Why the caches are handled that way: from the switch on, no cacheable access is made, so
nothing new enters the caches; what QNX left there is either dropped (lines of our own
buffers, which could otherwise be written back over them) or written back before the
copies (everything else), and the final invalidate leaves the kernel's decompressor clean
caches to turn on.

### Known risks before the first run

- A QNX deadlock: if QNX on core 1 waits for core 0 with interrupts masked when core 0
  stops in our handler, core 1 never takes GIC 47 (progress 0xe01).
- Bus masters QNX leaves running: with a USB cable in, the USB controller keeps writing
  into RAM Linux will use (hence the delay to unplug); an eMMC transfer in flight is cut
  as by a power loss (QNX6 file systems are built to survive that).
- The AP watchdog, if enabled, resets the phone some seconds after QNX stops: a way back
  to BB10, but Linux will have to deal with it.
- Not checked on the phone: the cache set/way operations' behaviour from the non-secure
  side (an invalidate may write back on this core), and whether the progress word's block
  survives a reset untouched.

### Dry run on the phone (2026-12-06)

Raw output in
[results/loader-dryrun-sqc100-1-10.3.3.3216.txt](https://github.com/giannoccarol/blackberry-classic-android/blob/3854e107a90749ecff132adb32614dd60ff33756/results/loader-dryrun-sqc100-1-10.3.3.3216.txt).
With the classic kernel's zImage (4.8 MB) and 2 MiB of random bytes as initramfs:

- QNX gave contiguous memory for everything, and the same addresses on both runs: work
  area 0x86404000 (just above Linux's first bank, so no hole was needed), zImage buffer
  0x9f600000, initramfs buffer 0x9fb00000. No buffer landed on a destination.
- QNX accepts the second, executable mapping of physical memory at an address congruent
  to its physical one (0x11509000), and the code reads back through it.
- Everything written read back the same; QNX ran on untouched.
- The first progress word address (0xbfff6f00) held BB10 data. `pmemscan.py` shows BB10's
  preserved memory is mostly in use; the word moved to 0xbfe00000, inside the largest
  block BB10 leaves zero.

### First real start (2026-12-06)

Raw notes in
[results/loader-first-go-sqc100-1-10.3.3.3216.txt](https://github.com/giannoccarol/blackberry-classic-android/blob/3854e107a90749ecff132adb32614dd60ff33756/results/loader-first-go-sqc100-1-10.3.3.3216.txt).
`go.sh` saw the cable unplugged and the screen on, and started the loader at 17:56:55.

- The screen kept BB10's last picture, frozen; nothing from Linux showed.
- About 40 s later the **apps watchdog** reset the phone (BB10 reset history: "watchdog").
  So QNX had stopped (its `watchdog` process would have kicked it), and the watchdog is
  armed: Linux will have to keep it quiet, or the phone resets about 40 s after the jump.
- On the next boot BB10's `reset_cause` service saw a soft reset and forced a hard one
  ("hard reset following soft reset"): RAM was lost, so the progress word, the work area
  and the copy destinations were all gone. The progress word cannot tell how far a run
  got when the watchdog ends it.

Not known yet: whether core 1 parked, whether the copies and the jump happened, whether
the kernel started and stopped before the screen, or the display path failed.

Next: find the step where it stops by resetting the phone on purpose at a chosen step
(PS_HOLD low, 0x00800820, as the kernel's `msm_restart` does): an immediate reset means the
run got there, a reset some 55 s later (the watchdog) means it stopped before. Now in:
`loader.py --reset-at <progress value>` (takeover.S), `classic_reset=map_io|irq|board|display`
(kernel board file), `classic_reset=user` (`/init`). The loader also kicks the watchdog
right before the jump, and the board file kicks it at map_io and every 10 s.

Second real start, `--reset-at 0x109` (just before the jump): frozen picture, then a
watchdog reset again, about 57 s after the start instead of 47 s the first time. The
loader kicks the watchdog at step 0x107, so the run probably got there (core 1 parked,
caches cleaned, MMU off); then either it stopped between 0x107 and 0x109 (copies and their
sums, final invalidate) or PS_HOLD low does not reset the phone from there. The reset on
purpose now also sets the apps watchdog to bite at once, after PS_HOLD.

Third real start, same step, with the watchdog in the reset: the phone restarted about
10 s after the cable was pulled, and QNX's boot time was 11 s after the loader started
([results/loader-third-go-sqc100-1-10.3.3.3216.txt](https://github.com/giannoccarol/blackberry-classic-android/blob/3854e107a90749ecff132adb32614dd60ff33756/results/loader-third-go-sqc100-1-10.3.3.3216.txt)).
So **takeover.S works up to the jump**: both cores stopped, core 1 parked, caches handled,
copies checked against their sums. PS_HOLD low does not reset the phone from this code;
the watchdog does. What fails is after the jump: the kernel's decompressor, early boot,
or later before the screen. Next: `classic_reset=map_io`, the first board file hook.

Fourth real start, zImage with `classic_reset=map_io`: watchdog reset 66 s after the loader
started (boot time included), so the kernel never reached `map_io` (the first board file
hook, in the middle of `setup_arch`). The stop is between the jump and there: the zImage
decompressor, or the kernel's first steps (CPU and machine lookup, ATAGS, early page
tables). To tell them apart, `loader.py --image` copies the uncompressed Image straight to
0x80208000 and enters it there, without the decompressor.

## Still to solve

- An initramfs with a shell and the USB gadget.
- The second core for Linux: it waits in our loop; the kernel needs a way to release it.
- The display: the panel runs in DSI command mode and BB10 switches MDP's clocks off while
  the picture is still, and MDP reads through an SMMU whose page table is in QNX RAM. What
  Linux has to set up is in [hardware/display.md](https://github.com/giannoccarol/blackberry-classic-android/blob/3854e107a90749ecff132adb32614dd60ff33756/docs/hardware/display.md); the board file
  does it. Nothing in the display clocks can be touched while QNX runs: BB10's clock
  driver rewrites the clock registers from its own copy and fails when they differ
  (tested, see display.md).
