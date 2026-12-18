<!-- SPDX-License-Identifier: Apache-2.0 -->
<!-- Copyright The bb2droid Authors -->

# Notification LED

The Classic has one multi-colour notification LED at the top right of the front. Upstream issue:
[meowingwhitey/bb2droid#26](https://github.com/meowingwhitey/bb2droid/issues/26). Upstream's driver
(patch 0186) ran on a phone on 2026-12-18 and Android drives the LED with it ("On the phone" below);
the evidence and the earlier driver described further down are kept as they were.

## State

| | |
|---|---|
| Before this work | No kernel driver. The device trees already ship `lights.msm8960` and set `config_intrusiveNotificationLed`, and `init.classic.rc` already handed `/sys/class/leds/{red,green,blue}/brightness` to the system user, but nothing created those nodes |
| This branch | A kernel driver behind `q20_led=` (off by default), a read-only probe for BB10, the Android permissions and labels for the driver's nodes |
| Since patch 0186 | Upstream's driver in place of this branch's: LPG banks 5, 4 and 3 with the gates in `0x12D`, taken from BB10's own LED driver run on a computer, with levels and blinking by the gates. `q20_led=` takes `off`, `probe` or `on` |
| Since 0.3.1 (fork) | `q20_led=on` in the four boot configurations: Android's lights HAL drives the LED. Run on the phone (below) |
| Missing | Hardware blinking by the LPG (the driver blinks by the gates on a timer); a battery or charging light (the lights HAL has none) |

## On the phone

2026-12-18, one Classic SQC100-1, the release kernel and the `standard` image of 0.3.0 with `q20_led=on` on the
command line (candidate 0.3.1-testkeysrc1), two boots:

- The driver's probe lines, the first reading of these registers under Linux, the same in both boots: PMIC model
  `0x0a`; 0x12D `00`, 0x12E `06`; bank enables 0x130 and 0x144 `38` (banks 5, 4, 3); bank select 0x143 `03`; 0x14D `0c`; 0x13C-0x142 of bank 3 `d8 42 c1 00 6a 40 64`. 0x12D was `00` at the handoff, so there were no gate bits of BB10's to clear.
- Each colour written at 255 through `/sys/class/leds/<colour>/brightness` lit the LED (`state`: red bank 5
  value 220, green bank 4 value 80, blue bank 3 value 180, the expected gate bit) and 0 turned it off; no write was
  refused. The user saw the three colours.
- A notification posted with the screen off made Android ask for a blinking light (green and blue at 255, 500 ms
  on, 2000 ms off); the driver blinked it by the gates and the user saw it. With the screen back on the light went
  off. The nodes belonged to `system`, as `init.classic.rc` sets them.
- Before, with 0.3.0 and no `q20_led=`, the LED went on blinking as BB10 had left it for as long as Android ran,
  and `/sys/class/leds` had no notification LED.


Patch 0186 replaced the driver this page describes (patch 0094) with upstream's
`board-q20-led.c` (meowingwhitey/bb2droid, patch 0142 of the branch next/1213). Its register use,
its write filter and the steps to try it on a phone are in
[kernel/msm8960/README.md](../../kernel/msm8960/README.md), section "Notification LED". What
follows about `on,cntl1`, `on,cntl2`, the `path` attribute and the manual path of `0x12D`/`0x12E`
is the earlier driver's and no longer exists; the evidence and the BB10 probe still hold.

## Which hardware drives it

| Evidence | Source | What it says |
|---|---|---|
| BB10 runs a driver named `pmic8921_led`, configured by `led-classic.conf`, which names PMIC8922 registers | [docs/research/hardware-inventory.md](../research/hardware-inventory.md) (BB10 process list and boot image) | The LED hangs off the PMIC. The file itself and the driver binary are not in this repository and were not read for this work |
| No LED controller in BB10's I2C board table | `devices/classic/hardware/i2c-devices.csv`, `gsbi.csv` | Rules out an I2C LED chip as far as the table goes (the camera flash at I2C 8 0x4A is a separate part) |
| The PMIC answers `0x0A` at `0x0E8` | `board-q20-vib.c` (read on the phone) | It is a PM8922 |
| In the Linux 3.4 MSM tree a PM8922 has no PM8921 `LED_0`-`LED_2` sinks (`0x131`-`0x133`) but one RGB driver: `RGB_CNTL1` `0x12D`, `RGB_CNTL2` `0x12E`, bit 2 red, bit 1 green, bit 0 blue, fed by an LPG channel (`0x130`, `0x13C`-`0x147`) | `drivers/leds/leds-pm8xxx.c` (`led_map`, `led_rgb_set`), `drivers/mfd/pm8xxx-pwm.c` | The likely control registers. On the MSM8930 reference board LPG channels 5, 4 and 3 feed red, green and blue (`board-8930-pmic.c`) |
| BB10's own LED API takes any RGB value and seven named colours | BB10 NDK `bps/led.h`, `bb/device/LedColor.hpp` | A three-colour LED |

Conclusion: the LED is driven by the PM8922's RGB driver. **Fairly sure** of the PMIC block
(the BB10 driver name, the PMIC model and the absence of any other candidate agree). **Not
sure** of the details, which are guesses until the probe below has run: that `0x12D` and
`0x12E` are this LED's controls, the bit of each colour, that setting the bits lights the LED
without an LPG channel, and which LPG channel BB10 uses. The keypad backlight block
(`0x270`-`0x27F`, patches 0047 and 0060) drives the keys, not this LED; the probe reads it too,
to rule it out.

## Approach

- **Read first.** `tools/led-probe/bb10-led-state.sh` reads, on stock BB10, the RGB driver, the
  LPG and the keypad backlight registers through `physmem-read` while the LED is dark and while
  BB10 blinks it; the registers that follow the LED are its controls. On Linux,
  `q20_led=probe` reads the same registers at boot and writes nothing.
- **Smallest write.** `q20_led=on` writes bits 2:0 of `0x12D` and `0x12E` only, the manual
  path of `leds-pm8xxx.c`, read-modify-write with every other bit kept as found. It does not
  touch the LPG: programming an LPG channel needs the bank select, the clock, the PWM value and
  the channel enables, and the channel of each colour is not known. `on,cntl1` and `on,cntl2`
  (and the root-only `path` attribute) write only one of the two registers, to find out on the
  phone which one carries the colour.
- **No new HAL.** The kernel names its LEDs `red`, `green` and `blue` and puts `lock`, `grpfreq`,
  `grppwm` and `blink` on their parent device, the attributes `lights.msm8960` already writes on
  boards with `leds-pm8xxx`. The manual path has no brightness level, so a colour is on when it is
  at least half as bright as the brightest of the three (scaled colours keep their hue), and
  blinking is done by a kernel work item.
- **Same patterns as the series.** A file of its own (`board-q20-led.c`) on the SSBI bus that
  `board-q20-tft.c` registers, one register per `msm_ssbi_read()` (patch 0060), a single write
  function that refuses anything else (as `board-q20-vib.c`, patch 0054), a platform device with
  LED class children (as upstream's torch driver), a command-line switch that defaults to off.

## Risks

- A wrong guess for `0x12D`/`0x12E` would set bits 2:0 of some other PM8922 control. These are
  the registers `leds-pm8xxx.c` writes on every PM8922 and PM8038 board, so the risk is small,
  but it is why `on` waits for the probe. Nothing writes the LPG, a regulator, `0x129`/`0x12A`,
  the eMMC, the boot areas or the calibration data.
- An LED left lit: the driver switches it off at start, on reboot and power off. After a hang the
  AP watchdog resets the phone and BB10 sets the LED up again.
- Blinking in software stops while the CPU sleeps. Suspend does not work yet (the kernel is
  held awake), so this does not show today; it will when suspend comes, and then the LPG has to
  blink in hardware.
- The battery and charging light cannot work with `lights.msm8960` (it opens no battery light);
  `config_deviceLightCapabilities` now says so (9 instead of 11).

## What this branch implemented

| Part | Where |
|---|---|
| Kernel driver, `q20_led=off\|probe\|on[,cntl1\|,cntl2]` | patch 0094 (`arch/arm/mach-msm/board-q20-led.c`), `CONFIG_Q20_LED` in both Android configurations: patch 0095. Replaced by upstream's driver in patch 0186 (`q20_led=off\|probe\|on`) |
| Switch known to `make-atags.py`, option recommended by `check-android-config.py`, the file's functions made call-graph roots in `check-image.py` | `kernel/msm8960/` |
| Read-only BB10 probe and its host test | [tools/led-probe](../../tools/led-probe/README.md) |
| `init.classic.rc`: the three brightness files and the four blink attributes to the system user; SELinux label `sysfs_leds` for the LED class devices and the four attributes (`genfs_contexts`, upstream's way since 69d1467; `state` and `regs` keep `sysfs`); `config_deviceLightCapabilities` 9 | both device trees (`devices/classic/android-11/device`, `devices/classic/android/device`) |

Kernel interface with `q20_led=on` (with `probe` only `stats` and `regs` exist):

| Path | |
|---|---|
| `/sys/class/leds/{red,green,blue}/brightness` | 0-255; on when not 0 and at least half the brightest colour |
| `/sys/devices/platform/q20-led/lock` | 1 holds changes back, 0 applies them |
| `/sys/devices/platform/q20-led/grpfreq` | blink period in 50 ms steps |
| `/sys/devices/platform/q20-led/grppwm` | share of the period the LED is on, 0-255 |
| `/sys/devices/platform/q20-led/blink` | 1 blinks, 0 steady |
| `/sys/devices/platform/q20-led/path` | root: `both`, `cntl1`, `cntl2` |
| `/sys/devices/platform/q20-led/stats` | mode, path, the request, the bits shown, counters, the registers as found at boot |
| `/sys/devices/platform/q20-led/regs` | root: the probe registers read now |

## Testing on the phone

What runs: a kernel built from this branch with `q20_android_test_defconfig` (it has the USB
serial root shell and `check-image.py --android --test` must pass), the Android 11 eMMC
development images as used today, started with `tools/host-run/handoff.sh` and a copy of
`devices/classic/boot/development-emmc.json` (outside the repository) with one switch appended.
`physmem-read` is on the phone (`/var/rootdata/bb2droid/`), registered with PathTrust by the
`trust` stage of `tools/register-dump/device-regdump.sh`. Restarting Android returns to BB10 (a
watchdog reset); in the serial root shell that is `reboot`.

**Step 1: BB10, read only (no handoff).**

1. `SUM=$(cksum < bb10/physmem-read/out/physmem-read | awk '{print $1 ":" $2}')`
2. With the LED dark: `ssh <phone> "BB2DROID_LED_PROBE_CKSUM=$SUM sh -s sample dark 5 1" < tools/led-probe/bb10-led-state.sh > dark.txt`
3. Make BB10 light the LED (a new message or missed call with a notification setting that uses
   the LED) and, while it blinks: `ssh <phone> "BB2DROID_LED_PROBE_CKSUM=$SUM sh -s sample blink 40 0" < tools/led-probe/bb10-led-state.sh > blink.txt`
4. Both end in `LEDPROBE VERDICT sample ok`. Compare the `summary` lines:
   - `0x12d` and/or `0x12e` marked `CHANGES` in `blink.txt` and steady in `dark.txt`, with the
     bit of the colour BB10 shows (bit 2 red, 1 green, 0 blue): **confirmed**, go on.
   - Only `0x130`, `0x144` or `0x13c`-`0x142` change: BB10 blinks through an LPG channel (the bit
     that changes in `0x130`/`0x144` is the channel). Steps 2 and 3 still apply; note the channel
     for the LPG work.
   - Nothing of the 26 changes: the LED is driven from elsewhere. **Stop; do not use
     `q20_led=on`.** Report both files.

**Step 2: Linux, read only.** Append `q20_led=probe` to the copied boot configuration and hand
over with the screen lit.

5. In the USB serial root shell: `dmesg | grep 'q20: led'`. Success: `q20: led: as found:
   0x0e8=0x0a 0x12d=...` and a decoded `rgb cntl1 ...` line, then `probe only`. Failure:
   `PMIC model`, `no SSBI bus` or `reading 0x... failed`.
6. `cat /sys/devices/platform/q20-led/regs` twice; the values match the boot line (unless BB10
   left the LED blinking). `ls /sys/class/leds` shows no `red`, `green` or `blue`.
7. `reboot` (back to BB10).

**Step 3: Linux, writes.** Only after step 1 did not end in "stop". Replace the switch by
`q20_led=on`.

8. `dmesg | grep 'q20: led'` ends with `LEDs red, green, blue: bits 2:0 of 0x12D and 0x12E only`.
   The LED is dark.
9. In the shell, one colour at a time, looking at the LED after each line:

   ```sh
   cd /sys/class/leds
   echo 0 > green/brightness; echo 0 > blue/brightness; echo 255 > red/brightness
   echo 0 > red/brightness; echo 255 > green/brightness
   echo 0 > green/brightness; echo 255 > blue/brightness
   echo 255 > red/brightness; echo 255 > green/brightness
   echo 0 > red/brightness; echo 0 > green/brightness; echo 0 > blue/brightness
   cat /sys/devices/platform/q20-led/stats
   ```

   Success: red, green, blue, white, dark, in that order; `stats` shows `errors=0 refused=0` and
   `writes` above 0. Colours swapped: note which, the bit mapping needs changing. Nothing lights:
   `echo cntl1 > /sys/devices/platform/q20-led/path` and repeat the red line, then `cntl2`; note
   which lights, then `echo both > ...path`. If neither does, the LED needs the LPG: stop here.
10. Blinking: `echo 255 > red/brightness; cd /sys/devices/platform/q20-led; echo 40 > grpfreq; echo 64 > grppwm; echo 1 > blink`.
    Success: red, 0.5 s on in every 2 s; `stats` shows `on_ms=500 off_ms=1500`. `echo 0 > blink`
    leaves it steady; `echo 0 > /sys/class/leds/red/brightness` dark.

**Step 4: Android.** Same boot configuration (`q20_led=on`), Android at the launcher.

11. `ls -l /sys/devices/platform/q20-led/` shows `lock`, `grpfreq`, `grppwm` and `blink` owned by
    `system`; `ls -lZ` shows `sysfs_leds`.
12. Settings > Apps > Shell > Notifications: in the channel the next step creates, turn on
    "Blink light" (run the step once first if the channel is not listed yet).
13. Turn the screen off and run `cmd notification post -t LED led_test "LED test"`. Success: the
    LED blinks (white unless the light colour was changed; 0.5 s on, 2 s off by default); `stats`
    shows `blink=1`. Open the notification shade and dismiss it: the LED goes dark.
14. Failure: `logcat -d | grep -i -e light -e led` for HAL errors, and `stats`. Then `reboot`.

Report: `dark.txt`, `blink.txt`, the `q20: led` lines and `stats` of each step, what the LED
showed. They hold register values only; check them all the same before sharing.

## Credits

- Register layout of the PM8922 RGB driver and LPG: `drivers/leds/leds-pm8xxx.c`,
  `drivers/mfd/pm8xxx-pwm.c` and `arch/arm/mach-msm/board-8930-pmic.c` (The Linux Foundation,
  Code Aurora Forum), in the kernel base `LineageOS/android_kernel_sony_msm8x60`.
- Lights HAL: `hardware/qcom-caf/msm8960/display/liblight` (Android Open Source Project, Code
  Aurora Forum), as packaged by LineageOS.
- BB10 driver names and the hardware inventory: the research of
  [giannoccarol/blackberry-classic-android](https://github.com/giannoccarol/blackberry-classic-android)
  (commit 3854e10), imported in [docs/research](../research/hardware-inventory.md).
- The SSBI access, the read-one-register rule, the single guarded write and the probe tooling
  follow meowingwhitey's bb2droid: `board-q20-vib.c` (patch 0054), the keyboard light (patches
  0047, 0060), `bb10/physmem-read` and `tools/audio-probe`; the platform device with an LED class
  child follows upstream's torch driver (upstream patch 0097).
