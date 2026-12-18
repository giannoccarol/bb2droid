<!-- SPDX-License-Identifier: Apache-2.0 -->
<!-- Copyright The bb2droid Authors -->

# Status

What works on the BlackBerry Classic (SQC100-1, BB10 10.3.3.3216), how each item was observed,
and the known defects. The short form is the table in the [README](../README.md).

## How to read this page

**State**

- **working**: does what it should in normal use.
- **partly**: works with a restriction or a known defect, named in the notes.
- **not working**: no support written, or written and not functional.
- **untested**: code exists, but its behaviour has not been observed.

Three rows fall outside these four. "not used" (the internal eMMC, the corner dot of the
privacy indicators) marks something left out by design. A row with an empty state cell states
a fact and is not a feature.

**Observed**

- **device**: seen on the phone.
- **host test**: covered by tests that run on the build host against stand-ins, not on the phone.
- **not verified**: neither.

Two limits apply to every "device" entry on this page:

1. All observations come from one phone.
2. They were made with builds that preceded a rename of tool names, on-phone paths, environment
   variables and header magic numbers. The current tree builds, and its BB10-side programs and
   kernel pass their host tests. Compared with the kernels built before the rename, the kernel
   built from `q20_defconfig` is identical, the one from `q20_android_defconfig` differs in one
   line-number constant of a warning macro and in the build ID, and the one from
   `q20_android_test_defconfig`, the configuration that ran on the phone, differs in two such
   constants and in the build ID. The Android images were rebuilt from the current tree, as an
   incremental build on a source checkout made before the rename. Since the rename, one phone has run the installer once, followed by a handoff and an
   Android boot to the setup wizard ([install.md](install.md) says which steps); the rows below
   were not checked again in that run.

The rows marked working were observed with the kernel built from `q20_android_test_defconfig`
and the command line that is now `devices/classic/boot/development.json`, in `dev` images with
the debug ramdisk. That is a development kernel: it opens a root shell on the USB port when it is
started without a ramdisk, it has `/dev/mem`, and it logs the first input events
([security.md](security.md)). The release kernel, `q20_android_defconfig`, has the same drivers
without those test aids and is what `bb10/loader/make-boot-bundle.sh` takes by default; it has
not been booted on a phone. Nothing on this page was observed with it, with a `standard` image
or with the plain ramdisk.

The phone all observations come from has no SIM card. Nothing that needs one (calls, SMS, mobile
data) has been tried.

## Handoff and boot

| Feature | State | Observed | Notes |
|---|---|---|---|
| Handoff: stop QNX on both cores, MMU and caches off, enter the kernel | working | device, host test | The loader's and the payload's machine code also runs under a CPU emulator in the host tests |
| AP watchdog under Linux | working | device | Reprogrammed and petted by the kernel. With `q20_wdt_max=0` a hung Android with a live kernel is never reset |
| PMIC watchdog under Linux | working | device | Paused by the boot chooser before the launch, armed again and petted by the kernel |
| TrustZone watchdog under Linux | working | device | Runs of several hours. Tied to this exact firmware build |
| Second CPU core | working | device, host test | Released from the park page at kernel start. Cannot be taken offline again |
| Kernel log and handoff trace readable after a reset | working | device | In preserved memory, read from BB10 |
| Android boots to the launcher | working | device | About one minute with an existing data partition; about three minutes on first boot |
| Setup wizard | working | device | |
| Boot picture and boot animation | working | device | |
| Start from the phone with the boot chooser app | working | device, host test | Start Android pressed in the app, with BB10 unlocked and the chooser armed, ran the handoff and Android booted (upstream's phone, 2026-12-17). For about the first 25 s after the chooser starts at a BB10 boot (`settle_s`) a start request is answered "already running". The chooser's logic runs against a fake phone tree in the host tests |
| BB10 boots without a chooser (the default) | working | device, host test | With the default `boot_dialog=0` the boot flow judges the previous attempt and ends: no dialog, nothing starts Android. Seen on upstream's phone on 2026-12-17. A phone installed before this became the default keeps `boot_dialog=1` in its settings until `set boot_dialog 0` |
| Chooser dialog at boot, with countdown (option `boot_dialog=1`) | partly | device (dialog), host test | Off by default. Automatic start has not been verified end to end. Without a success marker from Android the chooser stops starting Android by itself after two launches and only asks |
| Autostart hook's boot-loop failsafe | untested | host test | After three starts in a row that did not stay up ten minutes the hook stops starting the boot chain; Volume Down held at boot skips one start. The counting, the limit, the skip key and the root side's confirmation are tested on the computer; none of it has run on a phone. The installer places the hook only on request |
| Marker files between Android and the boot chooser | untested | host test (both sides) | Fork, internal storage: the Android 11 images write the started-fine and next-boot markers of `marker.img` ([emmc-install.md](emmc-install.md)); they do not write the card markers. Upstream's 12L tree, on the card: Android answers the attempt marker with the keyed success marker once it has booted (`q20-boot.sh boot-ok`), if it holds the phone's marker key in `/data/vendor/q20-marker/marker.key`. Nothing places the key there yet, so on an installed phone no marker is written. Android does not write the marker that requests the next system. Not run on a phone |
| Return to BB10 by restarting Android | working | device | A restart is a watchdog reset |
| Power-off from Android | not working | source | It restarts the phone into BB10: `q20_power_off` in the kernel's `board-q20.c` resets through the watchdog, as a restart does; with automatic start Android comes back. Not run on a phone. Ways out in [research/persistent-android.md](research/persistent-android.md) |
| Handoff with the screen off | not working | device | The framebuffer registers but the panel stays dark. The boot chooser wakes the screen before the launch |
| The wait before a launch | partly | device | The boot chooser waits for the stock TrustZone watchdog pet, up to one or two periods of eight minutes. About five minutes once on a start from the app (upstream's phone) |
| Boot with `devices/classic/boot/default.json` | untested | not verified | No phone has been booted without the USB serial shell switch |
| Boot with the release kernel (`q20_android_defconfig` with the Classic's drivers) | untested | host test | Builds; `check-image.py --android` and `check-android-config.py` pass, and the second core's entry code passes under the emulator. Never booted on a phone |
| Boot with the plain ramdisk (default of `android/ramdisk/mk-q20-ramdisk.py`) | untested | not verified | Every boot so far used the debug ramdisk |

## Display and graphics

| Feature | State | Observed | Notes |
|---|---|---|---|
| Panel (720×720, DSI command mode) | working | device | Taken over as BB10 left it; no panel reset |
| Page flipping at 60 Hz | working | device | |
| Backlight | working | device | Through the lights HAL |
| GPU rendering (Adreno 225) | working | device | With the proprietary user-space driver, which is not in this repository, and microcode built into the kernel (observed with the test kernel, the driver inside a `dev` image). Fork: a `standard` image carries no driver file; the installer fetches the driver and Android unpacks it from the firmware area at boot, falling back to software rendering without it. That path is checked on the computer only, not on a phone. The kernels no longer build in `a225p5_pm4.fw`, which the Classic's chip id does not select; such a kernel has not run on a phone yet. Per-process GPU page tables are on. GPU clock 192 MHz. Higher rates from a second clock source, up to 400 MHz, can be chosen with a boot switch (`q20_gpu_mhz=`, upstream's kernel work); they are compiled only and have not run on a phone. The test kernel can also change the rate without a boot (`echo rate <MHz> > /proc/q20_gpu`, for measuring; compiled only) |
| Memory (RAM) | partly | device | One boot of 2026-12-18: four bits of two page-cache pages of libc turned from 1 to 0 (the blocks on the internal storage were right), the network stack crashed with SIGILL and `system_server` restarted every 40 s. Cleared by a restart; cause unknown; not seen in other boots |
| Software rendering | working | device | The fallback without the driver. Slow |
| Frame rate of the system UI | partly | device | The GPU composes every layer and is limited by fill rate. Measured on the image before the changes named here: pulling the notification shade 46 ms a frame (median; 97 % of the frames late), opening the app drawer 23 ms, launcher pages and scrolling in Settings 16 to 17 ms. Upstream's 12L tree now removes layers and passes (no `ScreenDecorOverlay` windows, a notification shade that is opaque while it is pulled, an opaque launcher under All apps, a wallpaper that is never scaled, whole-window redraw on the GPU path); those changes have not run on a phone. The fork's Android 11 images have the ones Android 11 can read (an opaque scrim and an opaque window for the shade, by `persist.sysui.opaque_shade_scrim`; the wallpaper never scaled; whole-window redraw on the GPU path; the home and the apps used most compiled in full), in 0.3.0. One boot of its `standard` image (2026-12-18): ten pulls of the shade 506 frames, 21.5 % late, median 7 ms, 95th percentile 27 ms (gfxinfo); no measurement of the earlier image on the same phone to compare with |
| Corner dot while the microphone or the camera is in use | not used | | 12L tree only (Android 11 has no such dot). Switched off by a SystemUI overlay (`config_enablePrivacyDot`): its two full-screen windows cost GPU time in every frame. The privacy chip in the status bar and in the quick settings remains |
| Display and GPU IOMMU | not working | device | Switched off; the GPU uses its own MMU |
| Display interrupt masks | partly | not verified | Written without a lock on SMP. Found by review; no failure observed |

## Input

| Feature | State | Observed | Notes |
|---|---|---|---|
| Touch screen | working | device | |
| Keyboard | working | device | All keys, including the top-row keys, tested with the hardware test app |
| Keyboard backlight | working | device | |
| Trackpad | working | device | |
| Power and volume keys | working | device | The middle volume key toggles silent mode |
| Assignable special keys (key-mapping app) | working | device | Runs through a root helper; see [security.md](security.md) |
| Typing on the home screen opens app search | working | device | A launcher patch |
| Lock screen | partly | device | PIN and password work. In `dev` images swipe lock is switched off by a device overlay and cannot be chosen. `standard` images leave that overlay out and keep the stock lock screen; not verified on a phone |

## Connectivity

| Feature | State | Observed | Notes |
|---|---|---|---|
| Wi-Fi (BCM4334) | working | device | Association, DHCP, DNS, HTTP. Needs firmware and calibration data from your own phone. The firmware and calibration file come from the phone's own BB10: the installer copies them into the card's firmware area, Android checks them against `/vendor/etc/q20-firmware.txt` at boot and places them in a read-only tmpfs. Not yet run on a phone in this form (before: files in the vendor image). Uses a locally administered address generated on the phone. Regulatory power limits and LTE coexistence are not configured. The driver is a debug build and the supplicant logs verbosely |
| Wi-Fi tethering | untested | not verified | Out of scope so far |
| Bluetooth (BCM4334, UART) | partly | device | In the default image (`Q20_WITH_BLUETOOTH` on), radio off after a fresh installation. Patch file from the card's firmware area; without a valid one libbt runs the chip on its ROM firmware (quality unknown). Seen working once with the patch (on, used, off), with an earlier build that had the patch file in the vendor image; pairing, data and LE not recorded. The default-on image and the patch from the firmware area have not run on a phone ([#60](https://github.com/meowingwhitey/bb2droid/issues/60)) |
| Bluetooth audio | untested | not verified | The A2DP software path is configured. There is no other audio |
| USB serial shell | working | device | Development boot configuration and `dev` images only; a `standard` image never starts it (not verified on a phone). Root, no authentication |
| adb, MTP | untested | not verified | The init rules exist. Never used with the USB serial switch off. adb beside the serial shell (upstream's 12L tree only, `dev` images with `androidboot.q20.usb=acm`; the Android 11 tree does not have it): the switch of the gadget to serial port + adb was typed into a phone's serial shell on 2026-12-17, after boot had completed, and `adb devices`, `adb shell` and `adb push` then worked from macOS with the serial port still answering. The init rule and the helper that do the same at boot (`q20-acm-adb`), adbd as root and the watcher's handling of it have not run on a phone |
| USB host | not working | not verified | |
| Mobile network: calls, SMS, data | untested | host test | Upstream's modem driver (test kernel 0160-0168, 0173-0178, `q20_modem=data`) and QMI RIL (`libril-q20`, `dev` images with `Q20_WITH_TELEPHONY=true`) came in on 2026-12-11: on upstream's phone data, SMS and calls with audio worked that day, on this fork's phone nothing of it has run. The release kernel and the `standard` flavour have none of it ([telephony.md](hardware/telephony.md)). Before: BB10 starts the modem and it keeps running after the handoff, but Linux did not talk to it. Emergency calls are not possible. The test phone has no SIM card, so none of this has been tried. `tools/modem-probe` is a read-only check of the modem's shared-memory state before and after the handoff. On BB10 a modem without a SIM showed no change in any watched value over 36 minutes, so the probe can detect crash or stop markers after the handoff but cannot prove the modem alive |
| GPS | not working | | Depends on the modem |
| NFC, FM radio, video out | untested | | No support written |

## Power

| Feature | State | Observed | Notes |
|---|---|---|---|
| Battery level, voltage, temperature, presence | working | device | Read-out matched BB10's |
| Charging | partly | device | The battery charges: the charger keeps running on the limits BB10 left in the PMIC |
| Charging control | not working | | Linux does not program the charger and applies no temperature bands. Not shown to be safe for long, unattended charging. The intended limits are tabulated in `devices/classic/hardware/charge-limits.tsv` |
| Low-voltage and over-temperature shutdown | untested | not verified | Implemented in the battery and thermal board code; never triggered |
| Thermal sensors | partly | device | Values are read; the calibration offsets are guesses |
| CPU frequency scaling | not working | device | Both cores stay at the clock BB10 left, measured at about 1.5 GHz |
| Suspend | not working | | The kernel holds a wakelock and refuses suspend. The power key turns the screen off and locks. Upstream's standby while blanked (test kernel 0154, 0159, `q20_standby=`) came in on 2026-12-11, not run on this fork's phone |

## Storage

| Feature | State | Observed | Notes |
|---|---|---|---|
| microSD: system, vendor, user data | working | device | DMA transfers with a fallback to programmed I/O. User data persists across boots |
| Encryption of user data | untested | not verified | 12L tree only (upstream's; the Android 11 images of this fork do not have it, their `data-grow` step fills the partition the footer would need). Plain ext4 unless the user starts encryption. Prepared and checked on the computer only: Android's full-disk encryption (dm-crypt, `encryptable=footer`), offered in Settings on a card formatted by an image that leaves the 16 KiB footer room; a card formatted earlier is left as it is and behaves as before. Nothing has been encrypted on a phone. [data-encryption.md](data-encryption.md) has the limits, the maintainer procedure and the open questions ([#38](https://github.com/meowingwhitey/bb2droid/issues/38)). The kernel has no support for file-based encryption |
| Internal eMMC | not used | | By design, not a defect. The controller is never registered |
| Card written by the installer, through the phone | partly | device, host test | One phone, once: an update that replaced system and vendor on a card that already had the layout. A first installation that erases a whole card has run only against the fake phone of the host test. Cards are not written through a card reader on the computer |
| TRIM / discard | untested | not verified | |

## Sensors and feedback

| Feature | State | Observed | Notes |
|---|---|---|---|
| Accelerometer, gyroscope, magnetometer | partly | device, host test | Values move. Axis orientation is not verified. The gyroscope feature is declared (`android.hardware.sensor.gyroscope`). The magnetometer's calibration attribute (`cal`, with the chip serial) is readable by root only. The sensors HAL has a host test against a fake sysfs; the feature declaration and the root-only attribute have not run on a phone |
| Light, proximity | partly | device | Values move. The proximity threshold is not calibrated |
| Holster (hall) switch | untested | not verified | The input device registers |
| Vibration | working | device | |
| Notification LED | working | device | Upstream's driver (patch 0186) with `q20_led=on` in the boot configurations since 0.3.1: each colour lit and turned off, and a notification blinked it with the screen off (2026-12-18). No battery or charging light ([hardware/notification-led.md](hardware/notification-led.md)) |

## Audio and camera

| Feature | State | Observed | Notes |
|---|---|---|---|
| Speaker, earpiece, microphone | not working | | Out of date for the speaker and the microphone, which work: see the README. Upstream's earpiece and call voice (test kernel 0169-0172, the CAF HAL's voice patches, `dev` images with telephony) came in on 2026-12-11, not run on this fork's phone. Before: a stub audio HAL is installed so that the system starts. The test kernel can look for the codec over SLIMbus (`q20_audio=probe`); not yet run on a phone. No sound path |
| Headset jack and detection | not working | | |
| Camera, flash | not working | host test | Upstream's capture driver (test kernel 0156-0158, 0166, `q20_cam=v4l2`) and camera HAL3 (`Q20_CAMERA_HAL=camera`, `dev` only) came in on 2026-12-11, not run on this fork's phone ([camera.md](hardware/camera.md)). The torch works (README) |

## Android system

| Feature | State | Observed | Notes |
|---|---|---|---|
| SELinux | not working | device | Permissive. A device policy with domains for the project's helpers is written and builds, but has not run on a phone ([security.md](security.md), "Moving to enforcing"). The build ignores neverallow checks |
| Verified boot | not working | | None. The boot state is reported as `orange` |
| Stopping and restarting services (`stop`, `restart`, `ctl.stop`, shutdown's kill of services, the kill of an app's process group) | untested | device (at run time only), host test | Upstream's 12L tree only; the Android 11 tree does not have the mount. Did nothing on every 12L image built before this change: Android 12L finds the processes through cgroup v2, which the 3.4 kernel lacks. `init.classic.rc` now mounts a cgroup v1 hierarchy in its place at `early-init`. The same mount typed into a root shell after boot made `stop` and `start` of a service started after it work (2026-12-17, permissive). The mount from init, a boot with it, apps' groups, enforcing mode and shutdown have not run on a phone |
| Build type | | | `userdebug`. `dev` images are signed with the public AOSP test keys; `standard` images with the builder's own keys, which the build requires. No `standard` image has been built yet |
| Google apps (MindTheGapps) | untested | device (earlier builds) | Sign-in, Play Store and app installs worked, and the account survived restarts. Off by default; you supply the package |
| Third-party messaging apps | untested | device (start only) | Apps install and start. Message delivery and push notifications were not confirmed |
| Hardware test app | working | device | `tools/hwtest-app`, in every image of both flavours as `/vendor/app/Q20HwTest`, built by the Android build. Run on a phone as a separately installed APK; the copy the Android build makes has not been run on a phone yet |

## Builds and tests

| Item | State | Notes |
|---|---|---|
| BB10-side programs build | working | Built twice from empty output folders with identical results |
| Kernel builds, three configurations | working | Building twice, in separate build folders, gave identical output for each of the three, on one host |
| Host tests | working | All pass on the maintainer's host. The `tzwdt-state` test needs three stock files from your own phone and is skipped without them |
| Android build from this tree | partly | Incremental builds only, on a source checkout made before the rename. Images from such a build booted to the setup wizard on one phone. Later `dev` builds with the flavour definition, signed through the key-folder path with the public AOSP test keys (`BB2DROID_SIGNING_KEYS=aosp-test`), wrote their build record; their images have not been booted. A fresh sync and a clean build have not been run |
| `standard` image (own keys, plain ramdisk, no USB root shell, no logcat copy, stock lock screen and setup wizard) | untested | Not built yet. Its rules are enforced by the build and by `tools/release/assemble.py` and checked by host tests only. `default.json` and `default-emmc.json` meet its rules for the command line since 2026-12-11. It can be signed with own keys or, as a release that says so, with the public AOSP test keys ([security.md](security.md), item 1 of the minimum bar) |
| Docker images from the Dockerfiles in this tree | untested | |
| Installer | partly | `installer/bb2droid`. On one phone, once: an installation as an update of an existing card (`dev` flavour), then a handoff and an Android boot to the setup wizard. Uninstalling has run once on that phone (an earlier installer version); a first installation has run only against a fake phone in the host test |
| Release assembly | working | `tools/release/assemble.py` makes the installer's release folder from build outputs; host test. With today's inputs only a `dev` folder can be made: a `standard` one needs a `standard` image with its build record and a boot configuration without the refused switches |
| Released images | | None yet |

## Known defects, in one list

1. Android writes the success marker only when it has been given the phone's marker key by hand,
   and that has not run on a phone, so automatic start (an option, with the chooser dialog at
   boot) disables itself after two launches ([#3](https://github.com/meowingwhitey/bb2droid/issues/3); unattended start:
   [#4](https://github.com/meowingwhitey/bb2droid/issues/4)).
2. A handoff with the screen off leaves the panel dark
   ([#7](https://github.com/meowingwhitey/bb2droid/issues/7)).
3. Only the test kernel configuration has booted Android. It has `/dev/mem`, a built-in root
   shell for the case that no ramdisk is passed, and the input event log. The release
   configuration `q20_android_defconfig` has the same drivers without them and is the boot bundle
   script's default, but has not been booted on a phone
   ([#13](https://github.com/meowingwhitey/bb2droid/issues/13),
   [#14](https://github.com/meowingwhitey/bb2droid/issues/14)). Both have proprietary microcode
   built in ([#15](https://github.com/meowingwhitey/bb2droid/issues/15),
   [#16](https://github.com/meowingwhitey/bb2droid/issues/16)).
4. Every boot so far used the debug ramdisk. The ramdisk tool now makes the plain ramdisk by
   default; no phone has been booted with it
   ([#31](https://github.com/meowingwhitey/bb2droid/issues/31)).
5. Charging is not controlled by Linux
   ([#24](https://github.com/meowingwhitey/bb2droid/issues/24)).
6. No suspend ([#23](https://github.com/meowingwhitey/bb2droid/issues/23)).
7. Thermal sensors are uncalibrated
   ([#25](https://github.com/meowingwhitey/bb2droid/issues/25)).
8. Swipe lock is unavailable in `dev` images; `standard` images keep the stock lock screen, not
   verified on a phone ([#45](https://github.com/meowingwhitey/bb2droid/issues/45)).
9. Sensor orientation and proximity threshold are uncalibrated
   ([#44](https://github.com/meowingwhitey/bb2droid/issues/44)).
10. The autostart hook is placed only on request (`installer/bb2droid install --with-autostart`,
    and only on a phone without a hook). It now has a boot-loop failsafe, tested on the computer
    only; placing it by default waits until the failsafe has been verified on a phone
    ([#1](https://github.com/meowingwhitey/bb2droid/issues/1)). The sticky bit on
    `/var/rootdata` that the boot chooser and the failsafe need is set by the installer.
11. With the test kernel, the first kernel log lines record key presses and touch reports. The
    release kernel has no such log (not verified on a phone). Both boot configurations still ask
    for logcat lines to be copied into the kernel log, which only a `dev` image does
    ([#21](https://github.com/meowingwhitey/bb2droid/issues/21)).

The "not working" rows of the status table in the [README](../README.md) link their issues
there. Four "not working" rows of this page have no issue yet: display and GPU IOMMU, USB host,
CPU frequency scaling and verified boot.
