<!-- SPDX-License-Identifier: Apache-2.0 -->
<!-- Copyright The bb2droid Authors -->

# About this fork

`giannoccarol/bb2droid` is a fork of [meowingwhitey/bb2droid](https://github.com/meowingwhitey/bb2droid).
Everything that makes Android run on the BlackBerry Classic, the handoff from BB10, the
loader and the payload, the kernel and its drivers, the Android device tree and the
installer, is the work of the bb2droid authors upstream. This fork builds on it and does
not replace it; the credits in [README.md](README.md) are theirs and stay as they are.

## What this fork adds

| Goal | Why | State |
|---|---|---|
| **Installation on the internal storage (eMMC)**, no microSD card needed | A Classic without a card, faster storage than the card written through the phone, and a phone that keeps everything in one place | The installer places Android 11 on the eMMC of a phone and the boot chooser starts it; the first release, `0.1.0-testkeys`, is this ([README.md](README.md), Status). [docs/emmc-install.md](docs/emmc-install.md) has the design and the state of each step: [bb10/emmc-map](bb10/emmc-map/README.md) maps and proves the image files in `/var` (stored unencrypted), the test kernel reaches the eMMC behind a write fence, and [android/emmc-init](android/emmc-init/README.md) builds the devices Android mounts |
| **Updating Android from Android**, without a computer | An update with the installer needs a computer, a cable and Development Mode in BB10 each time | An app in the image prepares the update, and BB10, which starts first anyway, puts it in place at the next restart: [docs/update-from-android.md](docs/update-from-android.md). Internal storage only |
| **A desktop installer with a BB10-style interface**, for Linux and Windows | One window that walks through the checks, the installation and the removal, for people who do not use a terminal | Built: [installer/gui/README.md](installer/gui/README.md). Runs the installer of upstream unchanged in its steps; tested against the installer's fake phone, not yet with a phone |
| **A second way into the phone**: Development Mode and a root helper | Phones rooted with a helper such as `/base/bin/__root` and no root SSH key | In the installer's transport (`login_user`, `root_helper`) and in `tools/host-run/devmode-root.py`. On a phone: `bb2droid status`, and a whole handoff driven from Linux (below). An installation has not run this way yet |
| **Android 11 (LineageOS 18.1)** in place of Android 12L | Lighter on 2 GB of RAM and an Adreno 225, and Android 11 does not need the eBPF support that 12L needs on a 3.4 kernel; the kernel base was made for LineageOS 18.1 in the first place | Started on a phone: [android/lineage-18.1/README.md](android/lineage-18.1/README.md), device tree in `devices/classic/android-11/device`. System, vendor and ramdisk images of LineageOS 18.1 build, and started from the eMMC they boot to the launcher (`sys.boot_completed=1`) about 2.5 minutes after the handoff on the first boot. The kernel and everything on the BB10 side stay shared with upstream |

## Run on a phone in this fork

On one BlackBerry Classic SQC100-1 with BB10 10.3.3.3216, rooted with AutoRoot's `btool` and the
root helper `/base/bin/__root`, reached through Development Mode from a Linux computer, on
2026-12-08:

- The two stock programs the installer checks (`bide-msm8x60`, `trustzone-msm8x60`) are byte for
  byte the ones upstream's profile names; every BB10-side tool imports only symbols the phone's
  `libc.so.3` exports.
- `bb2droid status` through the root helper.
- `bb10/emmc-map` with a test file (see the table above).
- The fork's eMMC kernel (patches 0081, 0082): Linux read the eMMC, the write fence refused every
  write outside a sealed allow table and every switch to RPMB, and 16 MiB written by Linux inside
  the table were read back by BB10 through its own file system, with the file's map unchanged.
- Android 11 from the eMMC (2026-12-08): system, vendor and a 6.5 GiB userdata as files in `/var`,
  their map in the ramdisk, the test kernel with `q20_emmc=rw` and `tools/host-run/handoff.sh`.
  The map was accepted, `/system` and `/vendor` mounted read-only, `/data` formatted by Android, and
  the phone reached the launcher with the Adreno driver; the USB serial shell stayed up. It needs
  the screen lit at the handoff (see docs/emmc-install.md).
- A handoff with upstream's loader, payload and the `q20_android_test_defconfig` kernel
  (`tools/host-run/handoff.sh`, `development.json`): loader self-tests and the dry run passed; Linux
  started both cores, took over the PMIC watchdog and the TrustZone watchdog (first pet 28 s after
  BB10's last), drew the boot picture on the panel, reached its first-stage init with the USB serial
  shell, and after 20 s restarted the phone into BB10 through the AP watchdog, as designed. The RAM
  console read back afterwards showed no error.

Since then the installer has installed Android 11 on the internal storage of that phone and the boot chooser has started it; [README.md](README.md), Status, has what ran and when.

Upstream keeps the eMMC out on purpose: it is not write-protected apart from the boot areas,
and it holds BB10 itself and the modem calibration data. The eMMC installation here keeps
BB10 and its data where they are and puts Android in files inside BB10's own user
partition; the kernel is only allowed to write the sectors of those files, and refuses the
boot areas, the calibration data and every other partition in code, before any table says
otherwise. [docs/emmc-install.md](docs/emmc-install.md) explains the design and its risks.

## Roadmap

What did not work when the fork started, in the order it meant to take it on. Several rows have moved since (charging, the speaker and the microphone, the torch, USB): the state of each today is in [README.md](README.md), Status. The state and the issue
numbers are those of upstream's hardware table and tracker (meowingwhitey/bb2droid); the fork
works on them in Android 11 and offers what it finds back upstream.

| Order | Area | State today | What is missing | Upstream issues |
|---|---|---|---|---|
| 1 | Charging control | not working | the charger runs on the limits BB10 left in the PMIC; Linux applies no temperature limits | [#24](https://github.com/meowingwhitey/bb2droid/issues/24) |
| 2 | Thermal read-out | partly | the sensor values are uncalibrated | [#25](https://github.com/meowingwhitey/bb2droid/issues/25) |
| 3 | Suspend | not working | the kernel is held awake; the power key only turns the screen off | [#23](https://github.com/meowingwhitey/bb2droid/issues/23) |
| 4 | USB | partly | only the development serial shell has been seen; adb and MTP are untested (on the internal storage the serial port changes its name when Android sets USB up) | [#37](https://github.com/meowingwhitey/bb2droid/issues/37), [#29](https://github.com/meowingwhitey/bb2droid/issues/29) |
| 5 | Speaker, microphone, headset | not working | the dev images carry an audio HAL for the speaker (test kernel only), not yet run on a phone; no microphone or headset | [#40](https://github.com/meowingwhitey/bb2droid/issues/40), [#41](https://github.com/meowingwhitey/bb2droid/issues/41), [#63](https://github.com/meowingwhitey/bb2droid/issues/63) |
| 6 | Lock screen | partly | PIN and password work; swipe lock is missing in dev images; the stock lock screen of standard images is not verified on a phone | [#45](https://github.com/meowingwhitey/bb2droid/issues/45) |
| 7 | Notification LED | not working | no driver | [#26](https://github.com/meowingwhitey/bb2droid/issues/26) |
| 8 | Calls, SMS, mobile data | not yet tried | upstream's modem driver (test kernel 0160-0178) and QMI RIL (`dev` images with telephony) came in on 2026-12-11; they worked on upstream's phone, not tried on this fork's ([docs/hardware/telephony.md](docs/hardware/telephony.md)) | [#42](https://github.com/meowingwhitey/bb2droid/issues/42) |
| 9 | GPS | not working | depends on the modem | [#42](https://github.com/meowingwhitey/bb2droid/issues/42) |
| 10 | Camera, flash | working | both cameras and the flash since 0.3.8; missing are a focus that works by itself, the whole 8 megapixels, and a try on a Classic with the Samsung sensor at the back ([docs/hardware/camera.md](docs/hardware/camera.md)) | [#43](https://github.com/meowingwhitey/bb2droid/issues/43) |
| 11 | NFC, FM radio, video out | untested | no support written | |
| | Hang watchdog | not there | A hung Android with a live kernel is reset by nothing: the kernel pets its three watchdogs itself, and `q20_wdt_max` is a maximum uptime, not a hang detector ([docs/security.md](docs/security.md), item 11 of the minimum bar). Wanted after the first release: a deadline in the kernel that a small Android service renews while `system_server` answers, with a grace period for the boot, so that pets stop when Android stops; and the hard-lockup detector, which `CONFIG_MSM_WATCHDOG` switches off although its driver never runs on this board. Both need runs on a phone before a release carries them | |
| | Internal storage (eMMC) | fork: Android 11 starts from it | upstream leaves it out by design. In the fork the kernel reaches it behind a write fence; the installer and boot chooser integration is under way ([docs/emmc-install.md](docs/emmc-install.md)) | |

### Next, noted on 2026-12-24

- **The screen on as fast as before.** With `q20_cpufreq=idle` the screen comes on about 0.55 s after the power key, against
  0.26 s at the full clock, because the clock comes back only with the backlight. The kernel sees the key before Android
  does (`q20_so_key()` in `board-q20-screenoff.c`): bring the clock back there, and lower it again when the screen has not
  come on after a few seconds. Measure with `sendevent` on the power key, five tries at each clock.
- **A rear camera that focuses by itself.** The lens moves only when an app asks for it; otherwise it rests at its far end.
  Look for the sharpest place when the camera starts and whenever the scene has changed and is still again (`q20_af_frame()` in
  `camera/v4l2/aaa.c`), and lock at once when an app asks. The measure has to change first: in a room lit by the phone's own
  light it was 630 out of focus, all of it noise, and 700 at the sharpest place, and half of that peak is gone 22 lens codes
  away, while the first pass of the search goes in steps of 93. A second measure on pictures reduced by four or eight has a
  wider peak and less noise.
- **What the screen-off changes save.** The battery level over some hours with the screen off and the cable out, with
  `q20_cpufreq=idle` and without.

## Ideas for later

- **Android as the default system, chosen from either side.** BB10 still boots first (the boot
  areas are permanently write-protected), but when Android is the default the boot chooser starts it
  by itself as soon as BB10 is up, with no question asked. An app on BB10 (upstream's Boot Chooser
  app, extended) and an app on Android show the same choice: which system starts next, once or as
  the default. Linux cannot write BB10's QNX6 file system, so the choice lives in a small file of its
  own in `/var`, mapped with `bb10/emmc-map` like the images and listed in the kernel's write fence:
  Android writes it as raw sectors, BB10's boot chooser reads it through the file system at every
  boot. Open questions: the wait for the TrustZone watchdog's window before each handoff (up to
  about 8 minutes) and how to skip the automatic start when BB10 is needed (a key held at boot, as
  upstream's chooser already allows).

## How this fork works with upstream

- `main` follows `upstream/main` through merges; nothing of upstream is rewritten.
- New files follow upstream's rules ([AGENTS.md](AGENTS.md), [CONTRIBUTING.md](CONTRIBUTING.md)):
  licence headers, English, kernel changes as new patches at the end of the series.
- What upstream may want, the desktop installer and the eMMC support as an option, is offered
  back as pull requests.

## Research brought into the fork

Before this fork, the same Classic model (SQC100-1, BB10 10.3.3.3216) was studied in
[giannoccarol/blackberry-classic-android](https://github.com/giannoccarol/blackberry-classic-android):
the eMMC layout and its write protection, the RAM map, a hardware inventory, the display's
registers and clocks, BB10's boot and root access, and an own loader that stopped QNX on both
cores but never got a kernel started. Those notes are in [docs/research/](docs/research/);
where they and bb2droid's documentation disagree, bb2droid's is the newer finding.

## Credits

- **meowingwhitey and the bb2droid authors**: bb2droid, on which all of this stands.
- Everyone credited in [README.md](README.md) and [THIRD-PARTY-NOTICES.md](THIRD-PARTY-NOTICES.md).
- This fork: giannoccarol.
