<!-- SPDX-License-Identifier: Apache-2.0 -->
<!-- Copyright The bb2droid Authors -->

# Thermal read-out

Upstream issue [#25](https://github.com/meowingwhitey/bb2droid/issues/25) ("Calibrate the thermal
sensors"), item 2 of the fork's roadmap. Nothing on this page has been run on a phone: every
value marked "guess" or "chosen" below is one, and the test plan at the end is what settles them.

## What exists

| Part | Where | What it does |
|---|---|---|
| SoC temperature | patch 0050, `arch/arm/mach-msm/board-q20-batt.c` section 3 | Reads the five TSENS sensors (GCC `0x3620`-`0x3640`) every 2 s, read only. BB10 leaves TSENS running with all sensors on and every threshold interrupt off; Linux never writes TSENS (`CONFIG_THERMAL_TSENS8960` stays off because `msm8960_tsens.c` resets it) |
| Code to degrees | same | 30 C + (code - cal) x 0.910 C, the formula and slope of `msm8960_tsens.c` and `board-8960.c`; `cal` is the code the sensor gave at 30 C, one fused byte per sensor |
| Calibration source | same | `q20_tsens_cal=b0,..,b4` on the command line, or with `q20_thermal=...,fuse` the QFPROM bytes `msm8960_tsens.c` reads: `0x00700404 + n`, the spare `0x00700414 + n` winning when not 0. Without either, an **estimate**: 40 C (guess) at the first reading plus the change since |
| Heat protection | same, "Thermal policy" | SoC warm 75, hot 85, critical 100 (orderly shutdown, `reboot -p`; power off is a watchdog bite back to BB10), emergency 110 C (restart without sync). Battery 50, 60, 70, 75 C, only with the thermistor (`q20_batt=on,...,adc`). Entered on two readings in a row, left 5 C lower. With the estimate the SoC levels are applied 10 C lower and never past critical. All levels are **chosen**, not stock (BB10's policy works on virtual sensors) |
| Battery thermistor | same, section 2 | PM8922 XO ADC channel 8, ratiometric, stock circuit and NTC table, only with `adc`. The table equals [`charge-limits.batt-therm.tsv`](../../devices/classic/hardware/charge-limits.batt-therm.tsv) from -20 to 100 C; the TSV's -24 C row repeats the -26 C one, as BB10's table does, and the kernel leaves rows below -20 C out |
| Zones | same | `/sys/class/thermal/thermal_zoneN`, types `tsens_tz_sensor0`..`4` and `q20_battery` (with `adc`), whole degrees C as `msm8960_tsens.c` reports them, no trip points |
| Boot configurations | `devices/classic/boot/*.json` | `q20_thermal=on` and `q20_batt=on,rt`: the SoC runs on the **estimate**, and there is no battery thermistor reading (Android's battery temperature is the last value BB10 wrote into the gauge) |

The PMIC's own over-temperature alarm (`pm8xxx-tm`, `TEMP_ALARM_CTRL` 0x01B: stage thresholds
105, 125, 145 C at the PMIC's default setting) keeps working in hardware; `pm8xxx-tm` itself stays
off because it needs `pm8921-core`, which the configurations keep off. Linux does not read it;
the BB10 probe below does.

## What was missing

1. Nobody knew whether the fuse read works from Linux: it is the first QFPROM read from Linux on
   this phone, at boot, where an abort is a panic. So the boot configurations do not ask for it.
2. Bytes from either source were used as given: one unblown byte, a typing error in
   `q20_tsens_cal=` or a read that returns a constant shifts every SoC level by tens of degrees,
   and with a calibration the emergency restart (no sync) is allowed.
3. No BB10 values to compare with.
4. Android 11 saw no temperature: no Thermal HAL, so the thermal status stays NONE.

## Approach

- **The calibration source is the fuses, read as the stock driver reads them**, with the
  existing `,fuse` word. Nothing new is guessed about their layout: the addresses, the spare
  rule, the slope and the 30 C point are those of `tsens_calib_sensors8960()` and `board-8960.c`.
  What is open is only whether a read from Linux works and returns the real bytes.
- **Check before use** (patch 0089, `board-q20-tsens-cal.c`): the five bytes are refused when a
  byte is 0 or 0xFF, when the emergency threshold (110 C) would need a code above 254, when a
  sensor would read below -30 C or above 125 C, when the sensors would be more than 25 C apart,
  or when the hottest would be more than 15 C below or 75 C above the battery temperature BB10
  last wrote into the gauge (used only while the gauge is in BB10's state). These limits are
  **chosen**. Refused bytes fall back to the estimate, logged and shown, so the guess stays only
  as a marked fallback.
- **A safe first read**: `echo fuse > /proc/q20_batt` reads the ten bytes in kernel mode at run
  time, shows them and what they would give, and never uses them. In the test shell an abort kills
  the shell, not the boot.
- **Two independent reads to compare**: BB10 user mode (`physmem-read`) and Linux kernel mode. On
  this SoC some blocks answer an unprivileged read with a constant (the Krait ACC and SAW2 do), so
  the bytes count only when both agree, or when the kernel's bytes pass the check and give the
  same temperatures as BB10's sensors at the same load.
- **Android**: a Thermal HAL 2.0 in the Android 11 tree that reads the zones (Android has no other
  path to them), switched off until it has been built.

## Do the thresholds still mean what they say

- With accepted bytes a reading is 30 C + (code - cal) x 0.910 C, the levels are applied as
  written (75, 85, 100, 110 C) and the emergency restart becomes possible; with the estimate they
  stay 10 C lower and stop at critical. `tsens-cal-test.py` checks that for every byte the check
  accepts (1 to 166) each level is reachable below code 255 and that the code a level needs is the
  first at or above it.
- Independent of the calibration: the jump filter (a reading 11 codes, 10.01 C, from the one
  before waits for the next), entry on two readings in a row, 5 C hysteresis, and the battery
  levels (thermistor path, untouched).
- `q20_chg=guard` stops charging when the SoC level is "hot" or above: 85 C with accepted bytes,
  75 C on the estimate (patch 0050, unchanged).
- Upstream's patch 0103 (not in the fork's series; it touches `board-q20-batt.c`, and applies on top
  of 0089) polls TSENS every 10 s instead of 2 s while the screen is blanked, with
  `q20_screenoff=on` in its test configuration. Then a level is entered 20 s after it is reached
  instead of 4 s, and a real rise of more than 10 C between two polls is taken only on the poll
  after. Upstream's 0102 (Krait clock switch, test aid, manual `echo 384`) lowers the heat but is
  not tied to the policy: nothing here throttles.

## Risks

- **QFPROM read**: a protection unit may refuse it. Under BB10 that is a fault of `physmem-read`
  (`rc=4`) or a reset into BB10; in the Linux test shell an oops of the shell; at boot with `,fuse`
  a panic, after which the watchdog brings BB10 back. Nothing is written: `q20t_fuse_read()` only
  calls `readb_relaxed`, and a fuse is blown only through the QFPROM blow sequence (blow timer and a
  programming supply), which nothing in the series does. `check-image.py` reviews its `ioremap`.
- **Hardware BB10 owns**: TSENS keeps running as BB10 set it; reading its status registers does not
  change it. The PMIC alarm is read only on BB10.
- **Wrong bytes that pass the check**: possible when every byte is off by the same amount within
  the limits. The BB10 comparison is the defence; until it is done, keep `q20_thermal=on` without
  `,fuse` for daily use.
- **HAL**: not built yet. If it fails, Android has no HAL as today; the kernel's protection does not
  depend on it.

## What this branch implements

| Change | Where |
|---|---|
| Calibration check, run-time fuse read, `tsens_calibration` attribute | patch 0089 (`board-q20-tsens-cal.c`, `board-q20-batt.c`) |
| Host test of the check and of the threshold reachability | `kernel/msm8960/tsens-cal-test.py` |
| `ioremap` of `q20t_fuse_read()` reviewed; `q20_tsens_cal_check` must be in the Android images | `kernel/msm8960/check-image.py` |
| Read-only probes for BB10 and the Linux shell, with a host test | [`tools/thermal-probe`](../../tools/thermal-probe/README.md) |
| Thermal HAL 2.0, `Q20_WITH_THERMAL_HAL ?= false`, sepolicy labels, host test | `devices/classic/android-11/device/thermal/` |

The HAL reports "soc" (type CPU, hottest TSENS zone) and "battery" (type BATTERY, only with
`adc`), every 5 s, and notifies Android when a severity changes. Its thresholds are below the
kernel's so that Android shuts down in order first: SoC light 65, moderate 75, severe 85, critical
92, emergency 95, shutdown 97 C (all 10 C lower while `tsens_calibration` says estimate); battery
45, 50, 60, 63, 65, 67 C (Android's BatteryService shuts down at 68 C, the kernel at 70 C). These
are **chosen** values.

## What the charging work (item 1) may rely on

- Patch 0089 does not touch the battery temperature path: `q20a` (thermistor, `adc`), the 3 C jump
  filter, `q20a_temp_known()` (an accepted reading younger than 60 s) and the `q20_battery` zone are
  as patch 0050 left them.
- Without `adc` the power_supply temperature is the gauge's copy of BB10's last write
  (`temp=... (gauge-stale)` in `/proc/q20_batt`): not a measurement. Charge decisions need `adc`.
- `q20t_level` (the SoC level the guard reads) uses the levels above: chosen values, on the estimate
  until the fuse bytes are confirmed.
- New: `q20t_ref_mdeg()` reads the gauge's temperature register only to check the TSENS bytes.

## Phone test

Every step reads only. Keep a USB cable and the BB10 root shell of
[docs/research/bb10-access.md](../research/bb10-access.md) at hand. Save the outputs on your
computer and read them before sharing (they carry no identifiers, but check).

**A. BB10 (no handoff)**

1. Build `physmem-read` (`bb10/physmem-read/build.sh`), copy it to
   `/var/rootdata/bb2droid/physmem-read`, register it with the `trust` stage of
   `tools/register-dump/device-regdump.sh`.
2. `SUM=$(cksum < bb10/physmem-read/out/physmem-read | awk '{print $1 ":" $2}')`, then with
   `S=tools/thermal-probe/bb10-thermal-state.sh`: `ssh <phone> 'sh -s check' < $S`. Success:
   `VERDICT check ok` and `trust query rc=0`.
3. `ssh <phone> "BB2DROID_THERMAL_PROBE_CKSUM=$SUM sh -s fuses" < $S`. Success: `fuses VERDICT
   usable-looking; kernel word q20_tsens_cal=...`; note the five numbers. Failure: `rc=4`, a
   reset (then `sh -s lastlog` names the address), all bytes 0, or five equal bytes (may be a
   constant: step B decides).
4. Phone idle, screen on, for a minute: `ssh <phone> "BB2DROID_THERMAL_PROBE_CKSUM=$SUM sh -s tsens 5 2 cal=<the five numbers>" < $S`.
   Success: `enable=1 sensors_en=31 trdy=1`, five codes, degrees between ambient and about 50 C
   and within a few degrees of each other, `pmic ... stage=0`.
5. `ssh <phone> 'sh -s pps' < $S`: if an object shows a SoC or battery temperature, note it next to
   step 4 (which object holds BB10's own figure is not known).

**B. Linux test shell (no Android)**

6. Build `q20_android_test_defconfig` from this branch. Make a boot configuration as a local copy
   of `devices/classic/boot/development.json` (do not commit it) with `q20_thermal=ro` in place of
   `q20_thermal=on` and `q20init.hold=600` added, and a boot bundle with
   `BB2DROID_BUNDLE_KERNEL=kernel/msm8960/out/q20_android_test_defconfig BB2DROID_BUNDLE_CONFIG=<the copy>`
   and no `BB2DROID_BUNDLE_RAMDISK`, so the test kernel's own `/init` opens the USB root shell.
7. Right after the handoff, in the USB shell paste `tools/thermal-probe/linux-thermal-state.sh` and
   run `sh linux-thermal-state.sh`. Success: `calibration estimate none`, five `tsens` codes valid,
   within about 3 codes of step 4's.
8. `sh linux-thermal-state.sh fuse`. Success: a `tsens-fuse-now:` line whose bytes equal step 3's,
   `check=ok`, and `would_read_mC=` within a few degrees of step 4. Failure: the shell dies (abort:
   stop here and report), or bytes different from BB10's (report both).
9. `sh linux-thermal-state.sh devmem`: the same bytes and codes read from user mode. Different
   bytes here but equal ones in step 8 mean user-mode reads are not to be trusted on this SoC.
10. Back to BB10: wait for the hold to end, or run `reboot -f` (watchdog bite, BB10 starts).

**C. The fuses at boot**

11. Same as step 6 with `q20_thermal=ro,fuse`. Success: `dmesg | grep 'q20: thermal'` shows
    `fuse calibration ... checked (ok)`, `cat /sys/devices/platform/q20-batt/tsens_calibration`
    says `fuse ok`, the zones read what step 8 predicted. Failure: no shell (panic; the RAM console
    of the next boot has it), or `refused (...)`: report the verdict.
12. Repeat with `q20_thermal=on,fuse`: same output, `/proc/q20_batt` shows `thermal: soc=normal`.

**D. Android 11 (dev image on the eMMC)**

13. Boot with a local copy of `development-emmc.json` carrying `q20_thermal=on,fuse`. In the root
    shell: `sh linux-thermal-state.sh`; success as in step 11.
14. Only after an Android build with `Q20_WITH_THERMAL_HAL=true` succeeded: `lshal | grep thermal`
    lists `android.hardware.thermal@2.0::IThermal/default`, `dumpsys thermalservice` shows HAL
    version 2.0 and the "soc" (and with `adc` "battery") temperatures, the hardware test app's
    Battery & Thermal screen shows status NONE and headroom. Failure: the service restarting in
    `logcat -s android.hardware.thermal@2.0-service.classic`.

When steps 3, 8 and 11 agree, the boot configurations can take `q20_thermal=on,fuse`; that change
is not on this branch.

## Credits

- The TSENS calibration layout, formula and slope: `drivers/thermal/msm8960_tsens.c` and
  `arch/arm/mach-msm/board-8960.c` of the Linux 3.4 MSM tree (Code Aurora Forum, Qualcomm), as
  carried in `LineageOS/android_kernel_sony_msm8x60` (lineage-18.1), the series' base.
- `TEMP_ALARM_CTRL` decoding: `drivers/thermal/pm8xxx-tm.c` of the same tree.
- The TSENS read-out, heat policy, fuse read and battery thermistor this builds on: upstream bb2droid
  patch 0050 by meowingwhitey.
- The HAL's service and callback code: `hardware/interfaces/thermal/2.0/default` of AOSP (Apache-2.0).
