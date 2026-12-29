<!-- SPDX-License-Identifier: Apache-2.0 -->
<!-- Copyright The bb2droid Authors -->

# Suspend

Upstream issue [#23](https://github.com/meowingwhitey/bb2droid/issues/23). State of
2026-12-08, fork branch `hw/suspend`. Nothing on this page has run on a phone unless it says so.

## What exists today

| Piece | Where | What it does |
|---|---|---|
| Kernel suspend block | patch 0010, `arch/arm/mach-msm/board-q20-awake.c`, `CONFIG_Q20_STAY_AWAKE` (both Android configurations) | Holds the wakelock `q20_no_suspend` from `postcore_initcall` and refuses `PM_SUSPEND_PREPARE`. `q20_suspend=allow` removes both |
| Android suspend block | `devices/classic/android-11/device/rootdir/etc/init.classic.rc` | Writes `q20_android_no_suspend` to `/sys/power/wake_lock` unless `androidboot.q20.suspend=allow` |
| Power key | `board-q20-input.c` (patches 0028, 0042), `androidboot.q20.pwrkey=sleep` | The key is read by polling the PM8922 interrupt status over SSBI every 20 ms (`q20_kbd=full`). With `pwrkey=sleep` it blanks the screen and locks; the kernel stays awake |
| Idle loop | `CONFIG_Q20_NO_WFI` (patch 0006, `board-q20.c`) | Both cores spin in the idle loop at the clock BB10 left: no WFI |
| AP watchdog | `board-q20.c` (`q20_wdt=takeover`) | Bite 45 s after the last pet, petted every 10 s from a kernel timer |
| PMIC watchdog | patches 0012, 0017, `board-q20-tft.c` (`q20_tft=pet`) | PM8922 register 0x2B1; resets 53-54 s after the last kick (seen on the device); kicked every 20 s from a work item. `q20_tft=off` clears its enable bit |
| TrustZone watchdog | patches 0020, 0021, `board-q20-tzwdt.c` (`q20_tz=pet`) | Resets 577-600 s after the last accepted pet (seen on the device); cannot be switched off; petted every 240 s from a timer on CPU0, at the latest 540 s after the last accepted pet |
| Second core | patches 0030, 0031, `platsmp-q20.c` (`q20_smp=`) | CPU1 is released from the loader's park stub and cannot be taken offline again (`CPU_DOWN_PREPARE` is refused) |
| RPM | patch 0041 | One request (the multimedia fabric clock); no RPM driver, no sleep set |
| Suspend path of the tree | `pm-8x60.c`, built because `ARCH_MSM8960` selects `MSM_PM8X60` | `msm_pm_init()` runs on this board too and registers `msm_pm_enter()` at `late_initcall`. `pm-data.c` allows only WFI for suspend, and without RPM resource levels the power collapse branch finds no limits |

## Constraints found in the code

- **CPU1.** Linux suspends only after `disable_nonboot_cpus()`. With `q20_smp=boot` that fails at
  `CPU_DOWN_PREPARE`, so every suspend aborts cleanly before `enter`. A suspend needs
  `q20_smp=off`, or a way to take CPU1 offline into a holding loop in kernel memory (not written;
  `cpu_die()` of 3.4 allows `platform_cpu_die()` to return when the core is brought back).
- **The three watchdogs keep running during any sleep.** All three pets come from kernel timers or
  work items, which stop when interrupts are off and time keeping is suspended. The AP and PMIC
  watchdogs can be serviced by plain register or SSBI writes from any context, so a sleep loop
  can pet them. The TrustZone pet is an smc with a token computed by SHA-256; TrustZone answers
  "interrupted" when an interrupt is pending, so it is not sent with interrupts off. A sleep is
  therefore bounded by the TrustZone deadline: at most about 540 s minus the age of the last pet,
  less a margin. Whether TrustZone's own timer keeps counting while the apps processor is power
  collapsed is not known; treat it as counting.
- **Wake sources.** The GIC's syscore suspend leaves only the interrupts the drivers marked with
  `enable_irq_wake()` enabled. On this board those are, from the code (a guess until the test
  below records them): the USB controller (`msm_otg`, when it enters low-power mode) and the Wi-Fi
  host-wake line through the TLMM summary interrupt (bcmdhd, when Wi-Fi is on). The touch screen
  and trackpad drivers do not mark theirs. The power key, the side keys and the keyboard are no
  wake source: they reach Linux only through the 20 ms poll. The PMIC's interrupt line to the
  SoC is TLMM 104 (`PM8921_INTR_GPIO` of `board-8960-pmic.c`); using it needs the PMIC interrupt
  controller, whose configuration BB10 owns and which `pm8921-core` would rewrite (kept off).
- **RTC alarm.** The PM8922 RTC alarm is BB10's (it can power the phone on) and needs the PMIC
  interrupt controller; `pm8xxx-rtc` is not built. No RTC driver exists, so Android alarms
  cannot wake the phone, and nothing adds the slept time to the clocks. The MPM's 32768 Hz sleep
  clock counter (`msm_timer_get_sclk_ticks()`, read only) runs in every CPU state and serves as
  the timer of a bounded sleep instead.
- **USB.** `msm_otg` refuses system suspend while a USB host is connected (charging detection,
  `msm_otg_suspend()`), so a suspend with the USB serial shell attached fails. Tests have to start
  the suspend in the background and pull the cable.
- **Sleep states.** WFI on MSM8960 also starts the core's SPM program when the SPM is enabled.
  Retention and power collapse need SPM programs, the RPM sleep set (XO shutdown, VDD minimum),
  the MPM for wake interrupts while the GIC is off, and a warm boot address registered with
  TrustZone; that address is BB10's, and a collapsed core would come back into BB10 code. The
  modem, the audio DSP and the RPM keep running as BB10 left them, and their votes keep the
  shared rails and XO on whatever Linux does.

## What suspend can mean here

| Level | What it needs | State |
|---|---|---|
| A. Screen off, cores in WFI, slower polls | WFI with the SPMs known to be off or at clock gating; fewer timer wake-ups while blanked | Upstream bb2droid has it in the test configuration, see below. Not in the fork yet |
| B. Kernel suspend path with a bounded sleep that uses no sleep state | CPU1 offline; the watchdogs serviced from the sleep loop; TrustZone deadline as the bound | This branch: patches 0090, 0091 (test configuration) |
| C. B with WFI in the sleep loop | A wake timer the loop programs itself (the clock event device is shut down during suspend) | Not written. Needs A verified first |
| D. Full suspend to RAM (power collapse, XO off) | SPM programs, RPM sleep set, MPM, TrustZone warm boot address, a power-key wake | Not feasible without taking over hardware BB10 owns; the watchdog deadline of TrustZone stays in any case |

Levels A and C give most of the saving that is reachable: the cores no longer spin at full clock.
Level D's further saving (the SoC's sleep current) is out of reach while BB10 owns the RPM
sleep set and the TrustZone boot address.

### Upstream work this builds on (not merged into the fork yet)

Upstream bb2droid (`meowingwhitey/bb2droid`, main at `c236e73`) has, in its test configuration:

- patches 0092, 0093, commit `ee04551`: "ARM: msm: Q20: WFI in the idle loop after a check of the
  SPMs BB10 left" (`q20_idle=survey|wfi`, `CONFIG_Q20_IDLE`). It writes nothing to the SAW2
  blocks and turns WFI on only when the SPM of each possible core is off or starts at the
  clock-gating program and the L2 SPM is off; `/proc/q20_idle` counts WFI entries and can sample
  TLMM 104. On the phone the survey found all three SPMs off; WFI itself has not run yet;
- patches 0102, 0104, commit `210f703`: "ARM: msm: Q20: Krait clock switch between HFPLL and
  PLL8" (`q20_cpufreq=on`, 1512, 756 or 384 MHz, no voltage write);
- patch 0103, commit `210f703`: "ARM: msm: Q20: slower polls while the screen is blanked"
  (`q20_screenoff=on`), the polls that would keep WFI cores awake.

Level A should come from merging those, not from this branch. Their numbers clash with the fork's
own 0081-0084 (eMMC) and with this work, which the merge renumbered to 0090 and 0091.

## What this branch implemented

Kernel (fork numbering, as merged):

- **0090** `ARM: msm: Q20: bounded test suspend (q20_suspend=test)`:
  `board-q20-sleep-test.c`, `CONFIG_Q20_SUSPEND_TEST`, and `q20_suspend=test[,<s>][,auto]` in
  `board-q20-awake.c`. It replaces `msm_pm_enter()` at `late_initcall_sync`. After
  `echo mem > /sys/power/state` the kernel freezes user space and suspends every driver; then
  CPU0 polls with interrupts off:
  - at most `<s>` seconds (default 10, at most 300; `/sys/kernel/q20_suspend/seconds`), timed by
    the MPM sleep clock counter;
  - never closer than 60 s to the TrustZone watchdog's latest pet (`q20_tz_sleep_budget_ms()`);
  - AP watchdog pet and PMIC watchdog kick every 5 s (`q20_wdt_pet_now()`,
    `q20_tft_suspend_kick()`, the same writes as their timers);
  - ends early on a pending interrupt of the GIC's wakeup set, and records that set.

  After it the slept time goes into the wall clock and `CLOCK_BOOTTIME`
  (`timekeeping_inject_sleeptime()`) and moves the TrustZone pet schedule back
  (`q20_tz_slept()`, which sends no pet). A suspend with CPU1 online is refused in `begin()`.
  The wakelock stays unless `auto` is given, so Android does not start suspends by itself. Suspend
  stays refused until the test path is installed. Nothing is written to a SAW2, the RPM, the MPM,
  the TLMM or the PMIC (apart from the existing 0x2B1 kick); the TrustZone data formats are
  unchanged. The CPU spins, so this saves no power: it is the frame for level C.
- **0091** `ARM: configs: q20_android_test_defconfig: bounded test suspend, pm_test`:
  `CONFIG_Q20_SUSPEND_TEST` and `CONFIG_PM_DEBUG` (`/sys/power/pm_test`) in the test configuration
  only. `q20_android_defconfig` is unchanged.

Checks: `check-image.py` treats `q20_slp_*` as roots, reviews their GIC reads and requires the test
aid in the test kernel and its absence from the release kernel; `check-android-config.py` lists
both options as test aids; `make-atags.py` refuses `q20_suspend=test` for a kernel without the
option. Android needs no change for these tests.

## Risks

- A sleep loop that never ends: the AP watchdog (45 s) and, if the loop stops petting, the PMIC
  watchdog reset the phone into BB10. This is the same outcome as any kernel hang.
- Driver suspend and resume callbacks have never run on this board. A driver that touches
  hardware on suspend (the display, the SD and eMMC hosts, Wi-Fi, USB) may leave it in a state
  it cannot resume from. The eMMC host's suspend sends card commands (sleep or deselect, cache
  flush); whether the fork's write fence (`board-q20-emmc.c`) passes them is not checked. Run the
  first tests without the eMMC registered. A failing resume of the storage under Android means a
  reset with unwritten data, as with any crash.
- `q20_suspend=allow` (existing) would run `msm_pm_enter()`, a WFI with whatever SPM program BB10
  left and no wake source set up. Do not use it.
- A reset during the test is a watchdog reset; BB10 boots again normally.

## Phone test

Needs a test-configuration kernel of this branch (`kernel/msm8960/build.sh
q20_android_test_defconfig`), the USB serial root shell, and a boot configuration copied into
`local/` (git-ignored) from `devices/classic/boot/development.json` (step 1) or
`development-emmc.json` (step 3), with `q20_smp=boot` replaced by `q20_smp=off` and
`q20_suspend=test,10` added. Start the handoff the usual way, for example
`tools/host-run/handoff.sh` with that file (its `KOUT` default is the test configuration).
Back to BB10 at any time: `reboot` in the shell (a watchdog bite), or hold the power key for about
15 seconds.

1. **Without Android** (no ramdisk, so the test kernel's busybox shell opens; add
   `q20init.hold=1800`, leave `q20_emmc` out). In the shell:

   ```
   dmesg | grep -E 'q20: (suspend test|autosuspend|tz:|tft:)'
   cat /sys/power/state /sys/kernel/q20_suspend/seconds
   echo freezer > /sys/power/pm_test; echo mem > /sys/power/state; echo rc=$?
   ```

   Success: `q20: suspend test: installed in place of msm_pm_enter()` at boot, `/sys/power/state`
   lists `mem`, and the freezer test returns after 5 s with `rc=0`. Failure: `system suspend
   refused` (the path was not installed), or no return (the reset into BB10 follows).
2. **Devices and the sleep, still without Android.** The cable has to come out (step "USB" above):

   ```
   echo none > /sys/power/pm_test
   setsid nohup sh -c 'sleep 20; echo mem > /sys/power/state' >/dev/null 2>&1 </dev/null &
   ```

   Pull the cable within 20 s, wait one minute, plug it in, and when the shell is back:

   ```
   cat /sys/kernel/q20_suspend/last
   dmesg | grep -E 'q20: suspend test|PM: |Freezing|Restarting|q20: tz:' | tail -40
   cat /sys/devices/platform/q20-tz-wdt/stats
   cat /sys/devices/platform/msm_ssbi.0/q20-tft-wdt/stats
   ```

   Success: `ended_by=time` with `slept_ms` close to 10000 (or `ended_by=interrupt` with a GIC
   number: note it, it is a wake source), the wakeup set listed, `q20: tz: ... ms of sleep
   counted`, the TrustZone stats still `petting` with `failed=0`, and the phone still running 15
   minutes later (longer than the TrustZone deadline). Repeat with `echo 120 >
   /sys/kernel/q20_suspend/seconds`. Failure: no shell after re-plugging and a reset into BB10;
   then read the RAM console from BB10 (`tools/host-run/ramconsole.sh`) and look for the last
   `PM:` and `q20:` lines.
3. **Under Android** (dev image on the eMMC, `development-emmc.json` with the two changes, and
   `androidboot.q20.stayon=0`). Repeat step 2 from the Android root shell with the screen off. Then
   add `,auto` to `q20_suspend=` and `androidboot.q20.suspend=allow`, unplug, turn the screen off
   with the power key and leave it for an hour: Android now suspends by itself, every sleep ends
   after 10 s at most, and the count in `last` grows. Success: no reset, the clock in the status
   bar still right afterwards, the screen wakes with the power key held until it lights (up to
   10 s: the key is no wake source). A night in this mode is the issue's test, but it saves no
   power yet.
4. **Power draw** (needs upstream's 0092-0104 merged for a difference). `tools/perf/run.sh <label>
   battery PERF_BATT_MODE=start`, unplug, then `PERF_BATT_MODE=collect` after re-plugging, once
   for the plain test kernel, once with `q20_idle=wfi`, once with `q20_idle=wfi q20_screenoff=on`.
   Compare with `python3 tools/perf/perf.py compare`. A suspend test alone must not change the
   drain (the CPU spins).

Report back: the `last` line, the wakeup set, the TrustZone stats, and where a failing run stopped.

## Screen off on battery

State of 2026-12-29. A tester's Classic with the fork's Android 11 lasts about 12 hours with the screen off, a third to a half of
what BB10 gives. The phone does not sleep: the kernel stays awake on purpose (above), and what BB10 switched off at every
screen-off stays as it was. Real sleep is the way to BB10's figures (about 7 mA from its rated standby); until then, what
can be had is to put the parts that are still running at rest one by one.

### Measured so far, not on this fork's phone

- Upstream, 2026-12-09: about 255 mA with the screen off and no cable, before the clock switch.
- lvdanseni's fork, night of 2026-12-28 ([their standby ledger](https://github.com/lvdanseni/bb2droid/blob/e703c54/docs/standby.md)): 189 mA on average with LTE and Wi-Fi on, with a
  floor of 160 to 180 mA and jumps to 200 to 360 mA every 5 to 10 minutes. The same page has the rule that matters
  for every measurement: with a cable in, the gauge reads the charger, not the phone.

### What still runs, read in the logs of this fork's phone and in the stock kernel

| Part | With the screen off, up to 0.3.11 | What the stock kernel wants | Part of `q20_standby=` |
|---|---|---|---|
| Cores | 384 MHz (`q20_cpufreq=idle`), WFI, 100 to 170 wake-ups per second each | the same, and power collapse | release |
| L2 cache | HFPLL, up to 1350 MHz | PLL8, 384 MHz, whenever both cores are at 384 MHz | `l2` |
| Voltage of the cores | 1100 or 1150 mV, for the full clock | 850 to 950 mV at 384 MHz | `volt` |
| Multimedia fabric | 222 MHz. The RPM of this firmware has two states, 3.375 and 222 MHz: any request but 0 gives 222 | 0 kHz when nobody needs it | `mmfab` |
| Touch controller | scans for a finger | sensor sleep | `touch` |
| Panel | on, showing black | Display Off, Sleep In | `panel` |

`q20_mmfab=76800`, which the GPU needs, is itself what raises the fabric in the starts where BB10 left no request (6 of 13). Whether 0 kHz
lowers it was open: on lvdanseni's phone the RPM acknowledged 0 kHz and the clock stayed at 222 MHz.

### Tried on this fork's phone, 2026-12-29, one part at a time with the cable in

| Part | Result |
|---|---|
| `l2` | four rests and wakes, no failure, the longest wake 30 us |
| `volt` | 1150 mV (VCTL 0xa4) to 950 mV (0x94) and back, no failure, the longest wake 1.3 ms |
| `panel` | four rests and wakes, no failure, the picture came back clean. The wake takes 67 to 75 ms |
| `touch` | failed with -5 and switched itself off, two mistakes in 0220: BB10 leaves the controller's NoSleep bit on, which overrides the sleep mode, and the Configured bit reads back as 0. Corrected in 0221; by hand over I2C the controller took the new value. With 0221 in the release kernel it rested and woke in five screen-offs the same day, together with the three above, without a failure; the longest wake 14 ms |
| `mmfab` | the same as on lvdanseni's phone: 0 kHz acknowledged, 222 MHz kept. A wake of the GPU then cost 88 ms |

Since patch 0222 the release kernel has the first four on by default. `mmfab` is left out, it saves nothing and costs time.

None of the savings is known. No figure should be written here or in a release note before the measurement below.

### Measuring it

One start of the phone, about 80 minutes on battery, with the battery between 40 and 90 %. The release kernel has what it needs since
0.3.12: `all` is then what that kernel rests by itself, and it is on again at the end. `PERF_SB_PARTS="all panel touch l2 volt all"` takes
69 minutes and leaves out `mmfab`. A part that is not on by default is tried with the test kernel (`q20_android_test_defconfig`) and a boot bundle made
from a copy of `devices/classic/boot/development.json` with `q20_standby=mmfab` added (named in `BB2DROID_BUNDLE_CONFIG`).

1. First with the cable in, one part at a time: `echo touch=on > /proc/q20_standby`, then turn the screen off and on ten times.
   The picture must come back clean, the touch screen must answer at once, and the file must show no failure. Then `touch=off` and the
   same with `panel`, `l2` and `volt`. A part that fails is left out of the next step (`PERF_SB_PARTS`).
2. `tools/perf/run.sh standby standby PERF_SB_MODE=start`, then unplug the cable within three minutes. The phone turns its screen off
   and measures: base, one part, base, the next part and so on, then those that were on before together and Wi-Fi off. Leave it alone; a phase with the screen on is not counted.
3. When the screen comes back on by itself, plug the cable in and run
   `tools/perf/run.sh standby standby PERF_SB_MODE=collect`. `standby.<part>_saves_ma` compares each part with the base phases on both
   sides of it, and `standby.<part>_bases_apart_ma` says how far those two are from each other: a saving smaller than that is not one.

A part that turns out to save nothing, or that causes trouble in daily use, comes out of `CONFIG_Q20_STANDBY_DEFAULT` again.

### After that

- The votes for the other buses (EBI1, system and applications fabric), from `/proc/q20_clk`, which the measurement records.
- Wi-Fi: power save and the packet filter while the screen is off (lvdanseni's bcmdhd patches are a starting point).
- Panel Sleep In: upstream saw noise on the whole panel at every wake; lvdanseni's fork uses it.
- Real sleep. Alex Nguyen (vietsman) is porting BB10's own power manager (branch `suspend` of their fork, 2026-12-18), so far
  tested on a computer only. lvdanseni's first real suspend ended in a crash of the RPM.

## Next steps

1. Merge upstream's idle, clock and screen-off patches and measure level A.
2. Level C: program one hardware timer (the GPT of CPU0, which the suspended clock event leaves
   off) as the wake source of the sleep loop and let it execute WFI between the 5 s pets, once
   WFI in the idle loop has run on the phone.
3. A power-key wake: poll the PMIC interrupt status from the sleep loop (the input driver's read),
   or find out with upstream's TLMM 104 sampling whether BB10 leaves the power-key interrupt
   routed to the SoC.
4. CPU1 offline into a holding loop in kernel memory, so that suspend works with `q20_smp=boot`.

## Sources

The analysis reads the base kernel tree (`LineageOS/android_kernel_sony_msm8x60`, Linux 3.4:
`pm-8x60.c`, `pm-data.c`, `cpuidle.c`, `spm-v2.c`, `board-8960.c`, `timer.c`,
`gic.c`, the suspend core `suspend.c`, `msm_otg.c`), the bb2droid
patch series and documentation by meowingwhitey and the bb2droid authors, upstream's idle survey
results (commit `ee04551`), and the research notes of
[giannoccarol/blackberry-classic-android](https://github.com/giannoccarol/blackberry-classic-android)
(`docs/research/own-loader-attempt.md`: BB10 rests core 1 through its SPM; 288 GIC interrupts). "Screen off on battery" also
rests on the standby work of [lvdanseni/bb2droid](https://github.com/lvdanseni/bb2droid) ([standby ledger](https://github.com/lvdanseni/bb2droid/blob/e703c54/docs/standby.md) and kernel patches of 2026-12-29: the night's
measurement, the rule about the cable, the fabric request that is acknowledged without effect) and of
[vietsman/bb2droid](https://github.com/vietsman/bb2droid) ([the port of the power manager](https://github.com/vietsman/bb2droid/blob/suspend/docs/powermgr-port.md)).
