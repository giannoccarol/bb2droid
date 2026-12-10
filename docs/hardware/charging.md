<!-- SPDX-License-Identifier: Apache-2.0 -->
<!-- Copyright The bb2droid Authors -->

# Charging control

Upstream issue: [#24](https://github.com/meowingwhitey/bb2droid/issues/24). State on
2026-12-08: the code below exists and its host tests pass; none of it has run on a phone.

> **2026-12-10: upstream's supervisor charges the phone.** The fork took upstream's "charge the way
> BB10 does" (`q20_charge=on`, kernel 0144-0146) in place of running its own `q20_chg=limit`; only
> one of the two may write the charger, and the supervisor refuses to start unless `q20_chg` is
> `leave`. First run on a phone that day (test kernel, `q20_batt=on,rt,adc q20_charge=on`). Read
> 405 s after the boot, battery at 100 %, USB connected:
> - cell 4334 mV, Current 86 mA, AvgCurrent 75 mA, battery 25.2 C (ADC), IBAT_MAX 1075 mA, row 2
>   (18-42 C), CHG_EN 1, VBATDET 4340 mV;
> - counters: polls 40, starts 10, stops 10, end of charge 10, timeouts 0, fails 0, writes 40, write
>   errors 0, refused 0;
> - the ADC read the thermistor and the Classic's battery ID with nothing rejected; the heat
>   protection stayed at normal.
>
> **Found on that run, fixed by 0152:** on a full battery it started a charge about every 40 s. The software end
> of charge stops it 20 s after each start, and two polls later the start condition holds again:
> the start threshold is VDD_MAX - 60 mV = 4290 mV, and this full cell rests at about 4278 mV open
> circuit. Every write is one of BB10's values, but the cell is held near 4.33 V and Android's
> charging state flips with it. Upstream's 0107/0110 behave the same and should hear of it with
> these numbers.
>
> **The fix, kernel patch 0152.** BB10 restarts a charge when a source
> appears or on VBATDET_LOW, so the 4290 mV threshold now counts once per source. After a charge
> has ended by itself the supervisor rests until USB is removed, and starts again only on
> VBATDET_LOW, no sooner than 30 minutes after that end, or at any time with the cell below
> 4220 mV (VBATDET - 60 mV). The 30 minutes are the fork's own guard: a cell that rests just under
> 4280 mV would otherwise still be topped up every minute or two. The decision is in
> `mach/q20_charge_rest.h`; `kernel/msm8960/charge-rest-test.py` runs it on the host with a cell
> that follows the phone's numbers (10 starts in 40 polls without the rest, one with it).
> `/proc/q20_charge` says when it rests and counts `rest_starts`.
>
> **On the phone (2026-12-11, test kernel, battery full, USB connected the whole time):** 103 s
> after the boot `starts 1 stops 1 eocs 1 ... rest_starts 0` and "resting since an end of charge
> 61 s ago"; 1919 s after the boot `polls 191 starts 1 stops 1 eocs 1 timeouts 0 fails 0 writes 4
> write_errors 0 refused 0 rest_starts 0`, resting for 1878 s, cell 4286 mV, VBATDET 4280 mV,
> VBATDET_LOW not set, battery 25.4 C. Past the 30 minutes it stayed at rest because the cell sat
> above VBATDET. Before 0152 the same phone made 10 starts in 405 s. **Not tested:** that taking
> the cable out and putting it back ends the rest. BB10 gave no number to replace the 30 minutes
> with: its battmgr logs only its reset cause, and the strings of battmgr, charge_monitor and
> libchgprof name no recharge timer.
>
> Since kernel patch 0151 the release kernel builds the supervisor too, and `default.json` and
> `default-emmc.json` carry its words. Not tried: a charge from a low battery to its end, the rows
> outside 18-42 C, the 480 minute limit, the fail-safe. The rest of this page is the fork's own
> `q20_chg=limit`, still not run on a phone.

## What exists

- **The charger runs on what BB10 left.** BB10's `battmgr` programs the PM8922 charger and the
  MAX17047/50 fuel gauge and stops with QNX at the handoff. The charger hardware keeps doing what
  it was last told: input current, IBAT_MAX, VDD_MAX, safety timer, temperature comparator
  settings. Linux does not build the vendor charger driver: `check-image.py` and
  `check-android-config.py` keep `CONFIG_PM8921_CHARGER` and the PMIC core off, because the
  vendor driver reprograms everything at probe.
- **Patch 0050** (`arch/arm/mach-msm/board-q20-batt.c`, `CONFIG_Q20_BATT`, in both Android
  configurations since patch 0062):
  - `q20_batt=on[,rt][,adc]`: the gauge on GSBI3 (read only), the charger registers 0x004-0x007,
    0x204, 0x205, 0x210-0x21D, 0x220-0x222 (read only, kept "as found" at boot), with `rt` the
    charger's interrupt status blocks (a block-select write to 0x1C0), with `adc` the XO ADC for
    the battery thermistor, the battery ID and VBAT (writes the ADC arbiter 0x197-0x19B). Power
    supplies `battery` and `usb` for Android's health HAL; `/proc/q20_batt` shows all of it.
  - `q20_thermal=on`: shutdown at SoC 100 C or battery 70 C, emergency restart at 110 C / 75 C.
    The battery levels need `adc`.
  - `q20_chg=guard|stock`: charge control. `guard` only sets CHG_CNTRL bit 1 (CHARGE_DIS);
    `stock` also writes IBAT_MAX and VDD_MAX to the stock band values.
- **Patch 0052**: "battery present" decided the way BB10's charger code decides it.
- **Patch 0003**: a build fix in the vendor charger header; nothing at run time.
- **Limits**: `devices/classic/hardware/charge-limits.tsv` (BB10's values: 4350 mV, 1075 mA in
  the normal band, 425 mA below 18 C and above 42 C, 4000 mV above 42 C, no charging below 6 C
  and from 53 C) and `charge-limits.batt-therm.tsv` (the thermistor curve; the kernel's table is
  its -20 to 100 C part).
- **Boot configurations** (`devices/classic/boot/*.json`): `q20_batt=on,rt q20_thermal=on`, no
  `adc`, no `q20_chg`. So no charger register is written, and Android's battery temperature is
  the gauge's Temperature register, which the gauge does not measure: BB10 wrote the thermistor
  reading into it every minute (CONFIG Tex set), and after the handoff it keeps BB10's last value.
  The battery levels of `q20_thermal=on` do not act without `adc` either.

## What is missing

1. Nothing has been run on a phone: not `adc`, not `guard`, not `stock`. The thermistor
   conversion (circuit 73.2 kOhm / 11 kOhm, BB10's 47 kOhm NTC table) is unverified; the
   thermal read-out work (issue #25) calibrates it.
2. `stock` writes the band values whatever BB10 left, so it can raise IBAT_MAX or VDD_MAX above
   BB10's setting, and `guard` cannot reduce, only stop.
3. Without software end of charge the cell floats at VDD_MAX until the hardware safety timer
   (TCHG, 480 min as tabulated) ends the charge: the comment of patch 0050 says BB10 switches the
   PM8922's own end-of-charge processing off and does it in software. Not verified on a phone.
4. Unknown: what BB10 leaves in COMPARATOR_OVERRIDE 0x20A. The table says BB10 runs with
   `btc_override` (software decides hot and cold); if it leaves the hot and cold comparators
   overridden, the PMIC does not stop on heat by itself after the handoff. Guess, to be read.
5. Unknown: whether the charger watchdog (CHG_TWDOG 0x218) runs. A research note
   ([docs/research/own-loader-attempt.md](../research/own-loader-attempt.md)) saw BB10's watchdog
   process serve a "charger" watchdog whose expiry puts the charger into autonomous mode; which
   register that is, and what autonomous mode programs, is not known. `/proc/q20_batt` shows
   0x218 as found and at every poll, so a change after the handoff is visible.

## Approach

The kernel only ever lowers or stops what BB10 left, never raises it, and stops on any doubt.

- **`q20_chg=limit`** (patch 0085), a fourth value of the existing switch, off unless the command
  line names it. At the start it takes a ceiling from IBAT_MAX and VDD_MAX as found, cut to the
  table (1075 mA, 4350 mV). Every poll (10 s) it applies BB10's temperature bands, each cut to
  the ceiling, rounded down to the register steps; a band that allows less is taken at once,
  one that allows more only 3 C inside it (`hysteresis_temp`). It stops charging (CHARGE_DIS)
  when the charger registers, the charger status, the battery temperature (an accepted reading
  younger than 60 s) or the gauge could not be read on that poll, above 4360 mV (until 4290 mV),
  with a foreign battery ID, a hot SoC, CHGFAIL, outside 6-53 C, and at BB10's software end of
  charge (10-125 mA within 50 mV of VDD_MAX twice; resume 60 mV below). It never clears a stop
  BB10 left, nor one it did not set itself. It needs `q20_batt=on,rt,adc` and falls back to
  `guard` when VDD_SAFE or IBAT_SAFE read above the stock 4360 mV / 1250 mA.
- **Every limit write goes through a gate** that refuses an IBAT_MAX or VDD_MAX value above the
  ceiling; VDD_MAX moves in the 20 mV steps the vendor driver uses while USB is present, read
  back after each write. The registers written are 0x204 bit 1, 0x205 bits 5:0 and 0x220, the
  same as `stock`; no input current, safe limit, timer, comparator or trim register.
- **The decisions are plain arithmetic** in `arch/arm/mach-msm/include/mach/q20_chg_policy.h`,
  so `kernel/msm8960/chg-policy-test.py` compiles the same text on the host and runs it against
  the table and 300000 made-up polls.
- **`chg=stop`** (patch 0086) in `/proc/q20_batt`: sets CHARGE_DIS at once and no mode clears
  it until the next boot. Refused when `q20_chg` was `leave` at boot.
- **`chg_sim=<C x10>`** (patches 0087, 0088, test configuration only, `CONFIG_Q20_CHG_SIM`):
  `limit` decides a second time with that temperature and applies the tighter of the two, so the
  bands and the stops can be tried on the phone without heating or cooling the cell. Android and
  the thermal shutdown keep the real reading.
- **Android**: nothing to change. The AOSP health HAL 2.1 reads the `battery` and `usb` power
  supplies; `status` becomes "Not charging" when CHARGE_DIS stops the current, `health`
  "Overheat" or "Cold" from the thermistor with `adc`. Charging while switched off is BB10's
  (BoardConfig.mk). Lineage's charging-control setting stays hidden
  (`configs/q20-no-lineage-health.xml` of the device tree).

Why not the vendor driver (`pm8921-charger.c`) or `stock`: the vendor driver writes dozens of
charger, trim and comparator registers at probe from platform data that has never been checked
against this phone, and `stock` assumes the band values are right for whatever battery and state
BB10 left. `limit` cannot make the charger push more than BB10 did a moment before the handoff.

The cost: a phone handed over while warm or cool (BB10 at 425 mA) charges at 425 mA for the
whole Linux run, and a phone handed over with charging stopped (full, or stopped by BB10 for a
reason Linux cannot see) does not charge under Linux. Both are safe; a later step can relax the
first once the readings are trusted.

## Risks

- The charger belongs to BB10's configuration. A wrong write could charge above the cell's
  limits. Guarded by the ceiling, the gate (refuses, logs, counts in `/proc/q20_batt`), the
  register read-back and the host test; the remaining risk is that a register does not behave on
  the PM8922 as `pm8921-charger.c` says (guess that it does: same register map, and BB10's values
  decode to the tabulated limits).
- A wrong thermistor reading: `limit` takes a reading only when it agrees with the one before
  within 3 C, and stops when none was accepted for 60 s; it cannot tell a reading that is wrong
  but steady. Stage 1 below compares it with BB10's.
- Nothing here writes the boot areas, the eMMC, the modem calibration data, a regulator, the
  gauge or the PMIC watchdog. The ADC (with `adc`) is the arbiter of the applications processor.
- If Linux stops (hang, panic), the charger keeps the last values, which are at or below BB10's,
  and a watchdog returns the phone to BB10, whose `battmgr` takes over again.
- The hardware safety timer and the over-voltage protection stay as BB10 left them; nothing
  here touches them.
- The decisions run in the battery poll (`q20b_work_fn`, every 10 s by default, `poll=` of
  `q20_batt`). Upstream's patch "slower polls while the screen is blanked" (`q20_screenoff=on`,
  a test-configuration option not yet in this fork's series) stretches that poll to 60 s while
  the backlight is at 0. With it, `limit` would react to a band change or a failed read only
  once a minute and need two minutes for an end of charge; the 3 C rule on the thermistor still
  holds, because the reading is taken in the same poll. When the two are merged, the battery
  poll should keep its normal interval while `q20_chg` is not `leave`, or the phone test should
  keep the screen on. The merge also meets a one-line conflict: both patches change the line
  after `#include <mach/clk-provider.h>` in `board-q20-batt.c`.

## What this branch adds

| Change | Where |
|---|---|
| `q20_chg=limit` and its decisions | patch 0085: `board-q20-batt.c`, `mach/q20_chg_policy.h` |
| `chg=stop` in `/proc/q20_batt` | patch 0086 |
| `chg_sim=` test aid, `CONFIG_Q20_CHG_SIM` | patches 0087 (code), 0088 (test configuration) |
| `make-atags.py` accepts `q20_chg=limit` only with `q20_batt=on,rt,adc` | `kernel/msm8960/make-atags.py` |
| `CONFIG_Q20_CHG_SIM` must be off in `q20_android_defconfig` | `kernel/msm8960/check-android-config.py` |
| Host test of the decisions | `kernel/msm8960/chg-policy-test.py`, `chg-policy-test.c` |
| Read-only probes: charger registers on BB10, a charging watch under Linux | `tools/charge-probe` |

No boot configuration changes: without `q20_chg=limit` on the command line the kernel behaves
as before. The patch numbers are those of this branch and change when it is merged after other
work that also adds patches.

## Phone test

Read it all first. One person stays with the phone for the whole test, which takes about two
hours. Never leave it charging alone.

**Stop at once**, in this order of preference: pull the USB cable (the charger has no input, so
nothing charges whatever any register says); or in the root shell
`echo chg=stop > /proc/q20_batt`; or restart into BB10 (`reboot` in the root shell, or wait
for the watchdog if the shell is gone), where BB10's `battmgr` takes over.

**Abort** the test and pull the cable when: the battery is at 45 C or more
(`linux-charge-watch.sh` prints `ALERT`), the phone feels hot to the touch at the back, the cell
is above 4360 mV, the watch prints any `ALERT`, or anything smells or swells.

Setup: phone out of its case, on a hard non-flammable surface, room at 18-30 C, battery at
30-70 %. A USB cable to the computer (500 mA port) is enough; a wall charger raises the input
current, not the ceiling.

**Images**: the Android 11 `dev` images on the eMMC as for the 2026-12-08 boot (FORK.md), and the
kernel built from `q20_android_test_defconfig` with this branch (patches up to 0088), which
passes `check-image.py --android --test`. The test configuration is needed for `chg_sim=`
(stage 3); stages 1, 2 and 4 also work with `q20_android_defconfig`.

**Boot configurations**: two copies of `devices/classic/boot/development-emmc.json` outside the
repository, made like this (the paths are examples):

```sh
python3 - <<'EOF'
import json
c = json.load(open('devices/classic/boot/development-emmc.json'))
base = c['cmdline'].replace('q20_batt=on,rt', 'q20_batt=on,rt,adc')
assert base != c['cmdline']
json.dump(dict(c, cmdline=base), open('/tmp/q20-chg-stage1.json', 'w'), indent=2)
json.dump(dict(c, cmdline=base + ' q20_chg=limit'), open('/tmp/q20-chg-stage2.json', 'w'), indent=2)
EOF
```

Each handoff is the one of the eMMC boot: `tools/host-run/handoff.sh` with
`KOUT=kernel/msm8960/out/q20_android_test_defconfig`, the eMMC ramdisk, and the stage's file in
place of `development-emmc.json`. The boot bundle step warns that `q20_chg=limit` writes charger
registers; that is expected. Copy the watch to the phone once Android is up:
`tools/host-run/serial-push.sh tools/charge-probe/linux-charge-watch.sh /data/local/tmp/chgwatch.sh`.

### Stage 0: BB10, read only

1. On BB10, with `physmem-read` trusted (see `tools/charge-probe/README.md`):
   `sh -s sample 3 10` of `tools/charge-probe/bb10-charger-state.sh`, once with the cable out
   and once with it in while BB10 shows charging.
2. Success: `model=0x0a`, `vdd_safe_mv` at most 4360, `ibat_safe_ma` at most 1250, `vdd_max_mv`
   at most 4360, `ibat_max_ma` at most 1075, `CHGPROBE VERDICT sample ok`. Keep the `raw`,
   `limits` and `temperature` lines (they hold no identifier). Note `twdog`, `tchg_min` and
   `comp_override` / `shown_bank`: they answer open points 4 and 5.
3. Failure: a safe limit above those values. Stop; `limit` would refuse anyway, but the
   charger is then not set up as the tables say, and that needs looking at first.

### Stage 1: Linux reads, nothing written to the charger

1. Hand over with `/tmp/q20-chg-stage1.json` (`q20_batt=on,rt,adc`, no `q20_chg`), cable in.
2. In the root shell: `cat /proc/q20_batt` and `dmesg | grep -E 'q20: (batt|chg)'`.
3. Success: `adc: ok`, `cal=1`, `temp=` not `INVALID`, `accepted=` within 3 C of the temperature
   BB10 showed before the handoff, `classic=1`, `rejected=` not growing between two reads a
   minute apart; `rt: ok`; the `charger-found:` line equals the stage 0 `raw` line of the
   cable-in run (a register that moved is worth noting, IBAT_MAX may); `chg:` line absent,
   `pmic: ... writes:` shows `204=0 205=0 220=0`.
4. `serial-cmd.sh -c 'sh /data/local/tmp/chgwatch.sh 30 10' 400`. Success: `alerts=0`,
   `temp_c` steady, `cell_ma` positive and at most the IBAT_MAX BB10 left.
5. Failure: `adc: FAILED`, `INVALID`, a temperature far from BB10's, `classic=0`. Do not go on
   to stage 2; restart into BB10 (`reboot`).

### Stage 2: `q20_chg=limit`, 30 minutes

1. Hand over with `/tmp/q20-chg-stage2.json`, cable in.
2. `dmesg | grep 'q20: chg'`. Success: `limit: ceiling <mA> mA / <mV> mV` with the values of
   stage 0 (cut to 1075 / 4350), then `limit: band none -> normal at <T> C`. Failure: `limit
   refused, guard only` (note the reason), or any `refused:` line: pull the cable, restart.
3. `serial-cmd.sh -c 'sh /data/local/tmp/chgwatch.sh 180 10' 1900`. Success: `alerts=0`;
   `q20_chg=limit`, `band=normal`, `charge_dis=0`, `ibat_max_ma` and `vdd_max_mv` at or below
   `ceiling_ma` / `ceiling_mv`, `cell_ma` at most the ceiling, `temp_c` below 42.
4. `cat /proc/q20_batt`: `chg-limit: ... band=normal`, `pmic: refused=0`.

### Stage 3: simulated temperatures (test configuration)

Same boot as stage 2. After each `echo`, wait 20 s, then `cat /proc/q20_batt` (lines
`charger-decoded:`, `chg:`, `chg-sim:`) and
`cat /sys/class/power_supply/battery/current_now`.

1. `echo chg_sim=450 > /proc/q20_batt` (45 C): `chg-sim: temp_dc=450 band=warm`,
   `ibat_max=425mA`, `vdd_max=4000mV` (or lower, if the ceiling is lower); current at most
   about 425 mA, or none when the cell is above 4000 mV (then `last_stop=cell above the band's
   VDD_MAX`, `charge_dis=1`).
2. `echo chg_sim=550 > /proc/q20_batt` (55 C): `charge_dis=1`, `last_stop=battery temperature
   outside 6-53 C`, `current_now` zero or negative within two polls.
3. `echo chg_sim=40 > /proc/q20_batt` (4 C): the same stop.
4. `echo chg_sim=off > /proc/q20_batt`: within two polls `charge_dis=0` again (the stop was set
   by the kernel), `ibat_max` and `vdd_max` back to the ceiling, current flows.
5. Failure: current flowing with `charge_dis=1`, a register above the ceiling, a band that does
   not follow. Pull the cable.

### Stage 4: the stop, then a full charge

1. `echo chg=stop > /proc/q20_batt`. Success: the command returns without error, `chg: ...
   held=1`, `charge_dis=1`, current zero or negative within 10 s; `chg_sim=off` does not undo it.
2. For the full charge, boot again with stage 2's file and the battery at 30-50 %, and run the
   watch for the whole charge, 360 samples at a time
   (`serial-cmd.sh -c 'sh /data/local/tmp/chgwatch.sh 360 10' 3700`), staying with the phone.
3. Success: the current falls as the cell nears VDD_MAX, then `charge_dis=1` with
   `last_stop=end of charge (10 mA < AvgCurrent < 125 mA near VDD_MAX)` and `eocs=1`; Android
   shows full; no `ALERT`; `temp_c` below 42 throughout. When the cell has fallen 60 mV below
   VDD_MAX, charging resumes by itself (`charge_dis=0`).
4. Failure: no end of charge after the current has stayed below 125 mA for several minutes, or
   any `ALERT`. Pull the cable.

**Back to BB10**: `reboot` in the root shell (a watchdog restart into BB10), or wait for the
watchdog when the shell is gone. BB10's `battmgr` programs the charger again at start. Report
the stage 0 lines, the `dmesg` lines and the watch output, filtered as CONTRIBUTING.md says.

## Credits

- The bb2droid authors (meowingwhitey): `board-q20-batt.c` with the gauge, charger, ADC and
  thermal code this work builds on, the `guard` and `stock` modes, and the limit tables taken
  from BB10.
- Register encodings and the VDD_MAX stepping: `drivers/power/pm8921-charger.c` of the
  Qualcomm/CodeAurora msm-3.4 kernel, as carried in the LineageOS `android_kernel_sony_msm8x60`
  base of this series (GPL-2.0).
- The temperature bands follow the JEITA idea (reduced current and voltage when cool or warm, no
  charging when cold or hot) with BB10's own thresholds.
