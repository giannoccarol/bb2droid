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
   incremental build on a source checkout made before the rename. Since the rename, one phone has run the installer, the first time as an update, followed by a handoff and an
   Android boot to the setup wizard ([install.md](install.md) says which steps); the rows below
   were not checked again in that run.

The rows marked working were observed with the kernel built from `q20_android_test_defconfig`
and the command line that is now `devices/classic/boot/development.json`, in `dev` images with
the debug ramdisk. That is a development kernel: it opens a root shell on the USB port when it is
started without a ramdisk, it has `/dev/mem`, and it logs the first input events
([security.md](security.md)). The release kernel, `q20_android_defconfig`, has the same drivers
without those test aids and is what `bb10/loader/make-boot-bundle.sh` takes by default; it has
not been booted on a phone. Nothing on this page was observed with it or with a `standard`
image. Where a row names the hardened configuration, it was observed with the test
configuration built with the fragment `kernel/msm8960/hardened.config`, the plain ramdisk and
`devices/classic/boot/hardened.json`. On 2026-12-20 that phone had this configuration in the
form meant for daily use: SELinux enforcing, the user data encrypted, USB debugging and the
developer options off, and on the BB10 side `/var/addons` locked with
[`tools/hardening`](../tools/hardening/README.md) and an SSH server that takes keys only and
listens on the USB network address only.

This fork's phone has had a SIM card since 2026-12-28. Everything about calls, SMS and mobile data was
seen with one card of one operator.

## Handoff and boot

| Feature | State | Observed | Notes |
|---|---|---|---|
| Handoff: stop QNX on both cores, MMU and caches off, enter the kernel | working | device, host test | The loader's and the payload's machine code also runs under a CPU emulator in the host tests |
| The same without a computer on the USB cable | working | device, host test | Since 0.3.10 (kernel 0216). 0.3.9 stood still in its first moments then and came back to BB10 a minute later: five starts of five on the phone on 2026-12-25. With 0216 the phone went to Android both times it was tried that day: once with the cable pulled before the start, and once, after the update to 0.3.10, with the cable pulled 23 seconds into it. A wall charger was not tried ([kernel/msm8960/README.md](../kernel/msm8960/README.md#what-bb10-leaves-running-both-android-configurations-patches-0211-0213-and-0216)) |
| AP watchdog under Linux | working | device | Reprogrammed and petted by the kernel. With `q20_wdt_max=0` a hung Android with a live kernel is never reset |
| PMIC watchdog under Linux | working | device | Paused by the boot chooser before the launch, armed again and petted by the kernel |
| TrustZone watchdog under Linux | working | device | Runs of several hours. Tied to this exact firmware build |
| Second CPU core | working | device, host test | Released from the park page at kernel start. Cannot be taken offline again |
| Kernel log and handoff trace readable after a reset | working | device | In preserved memory, read from BB10 |
| Android boots to the launcher | working | device | About one minute with an existing data partition; about three minutes on first boot. One start on 2026-12-19 stayed at the boot logo: the helper that prepares the `fstab` for `/data` did not return, and the kernel did not panic. The next start of the same image booted. Not explained |
| Setup wizard | working | device | |
| Boot picture and boot animation | working | device | |
| Start from the phone with the boot chooser app | working | device, host test | Start Android pressed in the app, with BB10 unlocked and the chooser armed, ran the handoff and Android booted (upstream's phone, 2026-12-17). For about the first 25 s after the chooser starts at a BB10 boot (`settle_s`) a start request is answered "already running". With the setting `go_confirm=system` one start of Android through the app, confirmed on the system dialog, worked on upstream's phone (2026-12-20). The chooser's logic runs against a fake phone tree in the host tests |
| A launch that backs out because CPU1 did not park, and its repeat (`launch_retries`) | partly | device (the back-out, upstream's phone), host test (the repeat) | The loader can come back before it switches anything, with `HANDOFF-ABORTED-CPU1-NOT-PARKED`; BB10 goes on. Seen on upstream's phone twice (2026-12-19, 2026-12-20), both times with the loader and the boot chooser from before the repeat existed. The second time BB10 showed the chooser's notice "A handoff self-test failed" and the `go` process, started over SSH, kept running: a second request was answered "already running" until BB10 was restarted. The present loader (it prints its scheduling) and the present chooser (it repeats such a launch, up to `launch_retries` times) ran on that phone on 2026-12-20: the steps `info`, `dry`, `mmucycle1` and `dry-mmucycle` of `loader-stage.sh` passed, then rehearsals and three handoffs through the boot chooser, with two releases. No back-out has occurred with them, so the repeat and the lines the loader prints after a back-out have run in host tests only. Whether the present chooser can still be left answering "already running" is not known: after a stop it shows its notice and keeps the run for up to 300 s or until OK is pressed, that code is unchanged, and why the process stayed longer on that day was not found |
| BB10 boots without a chooser (the default) | working | device, host test | With the default `boot_dialog=0` the boot flow judges the previous attempt and ends: no dialog, nothing starts Android. Seen on upstream's phone on 2026-12-17. A phone installed before this became the default keeps `boot_dialog=1` in its settings until `set boot_dialog 0` |
| Chooser dialog at boot, with countdown (option `boot_dialog=1`) | partly | device (dialog), host test | Off by default. Automatic start has not been verified end to end. Without a success marker from Android the chooser stops starting Android by itself after two launches and only asks |
| Autostart hook's boot-loop failsafe | untested | host test | After three starts in a row that did not stay up ten minutes the hook stops starting the boot chain; Volume Down held at boot skips one start. The counting, the limit, the skip key and the root side's confirmation are tested on the computer; none of it has run on a phone. The installer places the hook only on request |
| Marker files between Android and the boot chooser | untested | device (upstream's phone, 12L tree), host test (both sides) | Fork, internal storage: the Android 11 images write the started-fine and next-boot markers of `marker.img` ([emmc-install.md](emmc-install.md)); they do not write the card markers. Upstream's 12L tree, on the card: Android answers the attempt marker with the keyed success marker once it has booted (`q20-boot.sh boot-ok`), if it holds the phone's marker key in `/data/vendor/q20-marker/marker.key`. The installer has the phone copy the key into the last slot of the card's firmware area, and Android copies it from there into that file at boot (`q20-boot.sh marker-key-import`, result in `vendor.q20.marker_key`). Seen on upstream's phone: after an update of an existing installation the first start reported `vendor.q20.marker_key=placed` and `vendor.q20.boot_ok=written` under enforcing, and on the encrypted phone the boot chooser recorded `android-ok (card marker, token verified)` ([data-encryption.md](data-encryption.md)). Android does not write the marker that requests the next system. Automatic start, which these markers are for, has not been verified end to end. None of this has run on this fork's phone |
| Return to BB10 by restarting Android | working | device | A restart is a watchdog reset |
| Updating Android from Android | working | device, host test (both sides) | Fork, internal storage, since 0.3.7. On the phone on 2026-12-24, with a USB cable: a release found on GitHub and downloaded (interrupted and continued), updates of 1, 211 and 900 MiB, one that BB10 was restarted in the middle of, and two that did not start, which BB10 tried once more each and then took back, with nobody at the phone. The user's files and apps were the same after each of them. On 2026-12-25 0.3.10 without the cable, which was in only for the first 23 seconds of the restart. Not tried: a full `/data`, and a phone that goes off while BB10 writes: [update-from-android.md](update-from-android.md) |
| Power-off from Android | working | device, host test (both sides) | `q20_power_off` in the kernel's `board-q20.c` resets the phone into BB10 through the watchdog, as a restart does. Fork, internal storage: Android 11 leaves a power-off request when it shuts down, and the boot chooser has BB10 turn the phone off about four minutes later, or when the cable is unplugged ([bb10/boot-chooser/README.md](../bb10/boot-chooser/README.md), "Power off in Android"). On this fork's phone on 2026-12-24, with a USB cable plugged in: Android's own power-off left the request and BB10 waited for the cable; 11 s after it was unplugged BB10 turned the phone off, and it stayed off until the cable came back. Not yet seen: a power-off without a cable from the start, and a wall charger. On the microSD card, and in releases up to 0.3.6, the phone stays on, and with automatic start Android comes back. A power-off without BB10: [research/persistent-android.md](research/persistent-android.md) |
| Handoff with the screen off | not working | device | The framebuffer registers but the panel stays dark. The boot chooser wakes the screen before the launch |
| The wait before a launch | partly | device | The boot chooser waits for the stock TrustZone watchdog pet, up to one or two periods of eight minutes. About five minutes once on a start from the app (upstream's phone) |
| Boot with `devices/classic/boot/default.json` | untested | not verified | No phone has been booted with `default.json`. Upstream's phone has booted without the USB serial shell switch, with `hardened.json` (2026-12-18; [security.md](security.md), "The hardened configuration"); no other phone has been booted without that switch |
| Boot with the release kernel (`q20_android_defconfig` with the Classic's drivers) | untested | host test | Builds; `check-image.py --android` and `check-android-config.py` pass, and the second core's entry code passes under the emulator. Never booted on a phone |
| Boot with the plain ramdisk (default of `android/ramdisk/mk-q20-ramdisk.py`) | working | device | Seen on one phone with the hardened configuration (2026-12-18, after a first installation on 2026-12-19, and on 2026-12-20): Android boots to the launcher, and adb asks for the computer's key. Every other boot used the debug ramdisk. Not booted with `default.json` |

## Display and graphics

| Feature | State | Observed | Notes |
|---|---|---|---|
| Panel (720×720, DSI command mode) | working | device | Taken over as BB10 left it; no panel reset |
| Page flipping at 60 Hz | working | device | |
| Backlight | working | device | Through the lights HAL. Seen with `lights.msm8960`, which the fork's Android 11 images keep. Upstream's 12L tree has its own HAL since (`lights/`, the default there), which writes the same file; it is in the image that ran on upstream's phone on 2026-12-20, where its LED lights were seen ("Sensors and feedback"); the backlight was not looked at on its own |
| GPU rendering (Adreno 225) | working | device | With the proprietary user-space driver, which is not in this repository, and microcode built into the kernel (observed with the test kernel, the driver inside a `dev` image). Fork: a `standard` image carries no driver file; the installer fetches the driver and Android unpacks it from the firmware area at boot, falling back to software rendering without it. That path is checked on the computer only, not on a phone. The kernels no longer build in `a225p5_pm4.fw`, which the Classic's chip id does not select; such a kernel has not run on a phone yet. Per-process GPU page tables are on. GPU clock 320 MHz since 0.3.13, 192 before, from a second clock source (upstream's kernel work; `q20_gpu_mhz=` takes up to 400 MHz); 128 MHz while the screen is off. All rates ran on this fork's phone on 2026-12-29 ([kernel/msm8960/README.md](../kernel/msm8960/README.md)) |
| Memory (RAM) | partly | device | One boot of 2026-12-18: four bits of two page-cache pages of libc turned from 1 to 0 (the blocks on the internal storage were right), the network stack crashed with SIGILL and `system_server` restarted every 40 s. Cleared by a restart; cause unknown; not seen in other boots |
| Software rendering | working | device | The fallback without the driver. Slow |
| Frame rate of the system UI | partly | device | The GPU composes every layer and is limited by fill rate. Measured on the image before the changes named here: pulling the notification shade 46 ms a frame (median; 97 % of the frames late), opening the app drawer 23 ms, launcher pages and scrolling in Settings 16 to 17 ms. Upstream's 12L tree now removes layers and passes (no `ScreenDecorOverlay` windows, a notification shade that is opaque while it is pulled, an opaque launcher under All apps, a wallpaper that is never scaled, whole-window redraw on the GPU path); those changes have not run on a phone. The fork's Android 11 images have the ones Android 11 can read (an opaque scrim and an opaque window for the shade, by `persist.sysui.opaque_shade_scrim`; the wallpaper never scaled; whole-window redraw on the GPU path; the home and the apps used most compiled in full), in 0.3.0. One boot of its `standard` image (2026-12-18): ten pulls of the shade 506 frames, 21.5 % late, median 7 ms, 95th percentile 27 ms (gfxinfo); no measurement of the earlier image on the same phone to compare with |
| Corner dot while the microphone or the camera is in use | not used | | 12L tree only (Android 11 has no such dot). Switched off by a SystemUI overlay (`config_enablePrivacyDot`): its two full-screen windows cost GPU time in every frame. The privacy chip in the status bar and in the quick settings remains |
| WebView on the GPU (browser, web pages in apps, video) | partly | device (upstream's phone), host test | Upstream's 12L tree: the stock WebView (Chromium 158) refuses an OpenGL ES 2.0 context for its GPU information, so every WebView draws in software and video stays black while its sound plays (seen on the phone). The image's WebView is changed to allow ES 2.0 and is the only WebView provider, so Google's WebView cannot replace it (`devices/classic/android/device/webview`). WebGL, WebGL 2 and WebGPU are off for web pages. Seen on upstream's phone on 2026-12-19: the built-in browser showed a page, with SELinux enforcing. Drawing on the GPU and video were not recorded then. Each WebView update needs the change made again. Fork, Android 11: the same change, found again in LineageOS 18.1's Chromium 156 (`devices/classic/android-11/device/webview/`), in the image since 2026-12-10; not yet tried |
| Display and GPU IOMMU | not working | device | Switched off; the GPU uses its own MMU |
| Display interrupt masks | partly | not verified | Written without a lock on SMP. Found by review; no failure observed |

## Input

| Feature | State | Observed | Notes |
|---|---|---|---|
| Touch screen | working | device | Since kernel 0200 the controller's jitter filter is at 4 (BB10: 1), in use on this fork's phone on 2026-12-24 |
| Keyboard | working | device | All keys, including the top-row keys, tested with the hardware test app |
| Keyboard backlight | working | device | |
| Trackpad | partly | device | Two modes, set in the Q20 keys app or by `persist.q20.trackpad.mode`. "Keys" (the default): the kernel (patch 0151) sends arrow keys, one per 26 counts of movement, on the input device `q20-trackpad-keys`. "Pointer": an arrow on the screen, the click taps where it points. The kernel and the vendor image must be updated together. Seen on the phone on 2026-12-18: the keys device is registered, the mode and the threshold are applied at boot, setting the property changes the kernel's `mode` file, no SELinux denial for it, and the app shows its two trackpad rows. Movement was exercised by injecting key events. Not seen on a phone: steps from a finger in Keys mode, movement and click in Pointer mode, the guard time after typing. Before this change the trackpad worked as Android's trackball navigation |
| Power and volume keys | working | device | The middle volume key toggles silent mode |
| Assignable special keys (key-mapping app) | working | device | Runs through a root helper; see [security.md](security.md) |
| Typing on the home screen opens app search | working | device | A launcher patch |
| Launcher on the square screen | working | device | Density 193 (720x720 is 597x597 dp). A launcher patch lays the square screen out as portrait and the device overlay gives a grid of 5 columns by 4 rows. Seen on the phone on 2026-12-18: hotseat at the bottom, five columns, All apps at full width, key focus visible. The first start with the new grid resets the home screen layout once |
| Settings with the trackpad and the keyboard | working | device | Seen on the phone on 2026-12-18: a subpage (Display) opens with its header collapsed, a ring marks the focused row, the list scrolls to its last row and back; typing on the homepage moves focus to the matching row and hides the header. On the homepage the first arrow down puts the ring on the first row with the header still shown, further rows hide the header, focus reaches the last row and comes back, and the trackpad click opens the focused row's page. Not tried: the other keys of the type-ahead (search keys, Home, End) |
| Keys on the focused notification | untested | not verified | A SystemUI patch: Space expands or collapses, D, Backspace and Delete dismiss, M shows the menu of a long press. Not seen working on a phone: in a short test on 2026-12-18 trackpad down showed no focus mark on a notification and Space and D had no visible effect, but the test notifications did not appear, so nothing follows from it |
| Lock screen | partly | device | PIN and password work (seen before the density change). At density 193 the PIN pad has new dimensions from a device overlay, and typing on the hardware keyboard opens the PIN or password entry (a SystemUI patch); neither has been seen on a phone, no screen lock was set in the test. In `dev` images swipe lock is switched off by a device overlay and cannot be chosen. `standard` images leave that overlay out and keep the stock lock screen; not verified on a phone |

## Connectivity

| Feature | State | Observed | Notes |
|---|---|---|---|
| Wi-Fi (BCM4334) | working | device | Association, DHCP, DNS, HTTP. Needs firmware and calibration data from your own phone. The firmware and calibration file come from the phone's own BB10: the installer copies them into the card's firmware area, Android checks them against `/vendor/etc/q20-firmware.txt` at boot and places them in a read-only tmpfs. Not yet run on a phone in this form (before: files in the vendor image). Uses a locally administered address generated on the phone. Regulatory power limits and LTE coexistence are not configured. The driver is a debug build and the supplicant logs verbosely. The calibration files of the five Classic variants are known since 2026-12-23; before, a phone other than the SQC100-1 had no Wi-Fi In one start on 2026-12-24 every join on a 5 GHz network failed while 2.4 GHz worked; the starts after it, with 0.3.6 and with 0.3.7, joined the same network at once. Cause not known, a restart cleared it |
| Wi-Fi tethering | untested | not verified | Out of scope so far |
| Bluetooth (BCM4334, UART) | partly | device | In the default image (`Q20_WITH_BLUETOOTH` on), radio off after a fresh installation. Patch file from the card's firmware area; without a valid one libbt runs the chip on its ROM firmware (quality unknown). Seen working once with the patch (on, used, off), with an earlier build that had the patch file in the vendor image; pairing, data and LE not recorded. The default-on image and the patch from the firmware area have not run on a phone ([#60](https://github.com/meowingwhitey/bb2droid/issues/60)) |
| Bluetooth audio | untested | not verified | The A2DP software path is configured. There is no other audio |
| USB serial shell | working | device | Development boot configuration and `dev` images only; a `standard` image never starts it (not verified on a phone). Root, no authentication |
| adb, MTP, USB tethering | working | device | The init rules exist. adb with the USB serial switch off, seen on upstream's phone with the hardened configuration (plain ramdisk): adb reached a computer as the user shell, with that computer's key on the phone beforehand (2026-12-18), and the dialog that asks about a new computer's key was accepted on the phone (2026-12-19); never used that way on this fork's phone. Twice on 2026-12-20 a USB link on upstream's phone came back only after the cable was plugged in again: once BB10's USB network right after a restart of BB10, once adb under Android. The cause has not been looked into. On this fork's phone on 2026-12-29 a file went there and back over MTP unchanged and a computer used the phone's internet over the cable; on 2026-12-30 a computer saw it over adb after a start without a cable (fork, since 0.3.14; [hardware/usb.md](hardware/usb.md)). adb beside the serial shell (upstream's 12L tree only, `dev` images with `androidboot.q20.usb=acm`; the Android 11 tree does not have it): the switch of the gadget to serial port + adb was typed into a phone's serial shell on 2026-12-17, after boot had completed, and `adb devices`, `adb shell` and `adb push` then worked from macOS with the serial port still answering. The init rule and the helper that do the same at boot (`q20-acm-adb`), adbd as root and the watcher's handling of it have not run on a phone |
| USB host | not working | not verified | |
| Mobile network: calls, SMS, data | partly | device, host test | On this fork's phone since 2026-12-28 with the release kernel and the `standard` flavour (`q20_modem=data`, `q20_modem_allow=wms,voice,head,mode,pin`, `q20_audio_voice=on` in the default boot configurations; [telephony.md](hardware/telephony.md)). Seen: SIM read, registration on LTE, the fall to 3G for a call and the return to LTE 12 s after it, a call with its voice in the earpiece, an SMS sent. Mobile data over LTE with the APN that Android found by itself, with a computer on the cable. Android asks for the PIN. Not tried: an incoming call, the speakerphone in a call, a received SMS, mobile data without that cable. Airplane mode ends mobile data and leaves the modem connected. The modem driver and the RIL are upstream's (2026-12-11), where data, SMS and calls had worked before. No VoLTE. An emergency number is dialled like any other, never tried on a network: do not rely on it |
| GPS | not working | | Depends on the modem |
| NFC | partly | device (this fork's phone) | Fork, since 0.3.13: the controller (Broadcom BCM20795) starts under Android, can be switched off and on, and looks for tags (on the phone on 2026-12-29). The phone does not act as a card ([docs/hardware/nfc-fm-video-out.md](hardware/nfc-fm-video-out.md)) |
| FM radio, video out | untested | | No support written |

## Power

| Feature | State | Observed | Notes |
|---|---|---|---|
| Battery level, voltage, temperature, presence | working | device | Read-out matched BB10's |
| Charging | partly | device | The battery charges on BB10's own limits. Seen on this fork's phone: near the top of the charge, with its end. Not seen: a charge from a low battery to the end |
| Charging control | partly | device (this fork's phone) | The kernel starts and stops a charge as BB10 does (`q20_charge=on`, fork 0144-0146 and 0152, from upstream), with BB10's temperature bands, tabulated in `devices/classic/hardware/charge-limits.tsv`. Of the bands only 18-42 °C has been seen. After a start without a cable it charges since 0.3.14 (fork 0235, on the phone on 2026-12-30), with 500 mA from the USB input at most until the next start. Not shown to be safe for long, unattended charging |
| Low-voltage and over-temperature shutdown | untested | not verified | Implemented in the battery and thermal board code; never triggered |
| Thermal sensors | working | device | Values are read (five of the chip and the battery; 36 to 40 °C and 30 °C on 2026-12-30); the calibration offsets are guesses |
| CPU frequency scaling | partly | device (this fork's phone) | Both cores stay at the clock BB10 left, measured at about 1.5 GHz; on 2026-12-24 one handoff left them at 1242 MHz, on 2026-12-29 others at 594, 384 and 1026 MHz. Since then the loader waits for full speed and kernel 0223 makes up for what is missing (on 2026-12-29 it took both cores from 1242 to 1512 MHz in one start and had nothing to do in the next). Since 0.3.13 the cores have three speeds while the screen is on, 1620, 1512 and 1026 MHz, each with its voltage (kernel 0228, 0229; the highest one only in a chip of the fast PVS column); there is still no driver for the kernel's own cpufreq governors, and what the speeds do to the battery has not been measured. Since 2026-12-23 `q20_cpufreq=idle` takes them to 384 MHz while the screen is off (kernel 0202, 0204), run on this fork's phone on 2026-12-24 |
| Suspend | not working | | The kernel holds a wakelock and refuses suspend. The power key turns the screen off and locks. Instead, parts of the phone rest while the screen is off (`q20_standby=`, upstream's 0154 and 0159, the fork's 0220 to 0222), by default since 2026-12-29: panel, L2 clock and core voltage went down and came back on the phone that day, with the cable in. The touch controller refused at first; with 0221 all four went down and came back in five screen-offs without a failure. The saving is not measured ([how to](hardware/suspend.md#screen-off-on-battery)) |

## Storage

| Feature | State | Observed | Notes |
|---|---|---|---|
| microSD: system, vendor, user data | working | device | DMA transfers with a fallback to programmed I/O. User data persists across boots |
| Encryption of user data | untested | device (upstream's phone) | 12L tree only (upstream's; the Android 11 images of this fork do not have it, their `data-grow` step fills the partition the footer would need); nothing has been encrypted on this fork's phone. Plain ext4 unless the user starts encryption. Android's full-disk encryption (dm-crypt, `encryptable=footer`), offered in Settings on a card formatted by an image that leaves the 16 KiB footer room; a card formatted earlier is left as it is and behaves as before. Upstream's phone, once (2026-12-19): a nearly empty `/data` was encrypted from Settings with a screen-lock password set, and the phone has started from it since, with the password prompt at each start. Starting it restarts the phone into BB10; Android has to be started again for the encryption pass. Three times on that phone (once on 2026-12-19, twice on 2026-12-20, all with the hardened configuration) the start-up prompt took the right password and then showed "Decryption unsuccessful"; each time the phone was restarted and the same password opened the data. A patch to vold (`android/patches/system_vold-q20-fde-password-check-holds.patch`) has since booted three times on that phone by the ordinary path; none of the paths it adds has run, and whether the fault is gone is not known. Not seen: the default password, a `/data` with much data, the shrink of an older installation, a failure during the encryption pass. Once, the lock screen did not accept the password from the physical keyboard and accepted it from the on-screen one (not explained). [data-encryption.md](data-encryption.md) has the limits, the procedure and the open questions ([#38](https://github.com/meowingwhitey/bb2droid/issues/38)). The kernel has no support for file-based encryption |
| Internal eMMC | not used | | By design, not a defect. The controller is never registered |
| Card written by the installer, through the phone | partly | device, host test | One phone: an update that replaced system and vendor on a card that already had the layout; a first installation that erased the whole card, through the installer's window (2026-12-19); and, twice on that day, an update over it. Cards are not written through a card reader on the computer |
| The card's first partition under BB10 after a handoff | partly | device | BB10 has reported "memory card full" after a handoff: `df` gives 100 % for the card's first partition, which holds no files, and a write of 64 KiB to it works, so the space is not really used. The likely cause, from reading and not confirmed on a phone: the handoff stops QNX with the partition mounted, and BB10 mounts it with `fsi=use,fat=lazy`, so the free count stored on the partition is not valid at the next BB10 boot. No fix yet |
| TRIM / discard | untested | not verified | |

## Sensors and feedback

| Feature | State | Observed | Notes |
|---|---|---|---|
| Accelerometer, gyroscope, magnetometer | working | device, host test | On this fork's phone under Android 11 (2026-12-30, a test program that reads them as an app does): all three gave 20 to 60 values a second, and so did Android's rotation, gravity and orientation sensors made from them. Flat on a table the accelerometer showed 0.6, 0.3 and 9.6 m/s² and the gyroscope less than 0.03 rad/s. The magnetometer is not calibrated (416 uT where the Earth has about 50), so a compass app is off. The direction of the other axes is not verified. The gyroscope feature is declared (`android.hardware.sensor.gyroscope`). The magnetometer's calibration attribute (`cal`, with the chip serial) is readable by root only. The sensors HAL has a host test against a fake sysfs; the root-only attribute has not run on a phone |
| Light, proximity | working | device | Values move. On this fork's phone on 2026-12-30: 0.4 lux in a dark room, proximity "far" (5 cm) with nothing in front of it. Proximity seemed to do its work in a call there (its owner's impression, 2026-12-28), with the near and far values of the driver (300 and 220 counts), which were not measured |
| Holster (hall) switch | untested | not verified | The input device registers |
| Vibration | working | device | Since 0.3.14 the fork's own service, with short touches measured on this motor ([hardware/vibration.md](hardware/vibration.md)). On this fork's phone on 2026-12-30 the accelerometer's spread went from 0.02 to 0.86 m/s² while it ran and back to 0.02 |
| Notification LED | working | device | Upstream's driver (patch 0186) with `q20_led=on` in the boot configurations since 0.3.1: each colour lit and turned off, and a notification blinked it with the screen off (2026-12-18). No battery or charging light ([hardware/notification-led.md](hardware/notification-led.md)). The driver is off unless the command line has `q20_led=probe` (reads and logs the registers) or `q20_led=on`; in this fork the four boot configurations and `hardened.json` have `q20_led=on` (upstream's `development.json` has not, for lack of room under the 1024-byte limit of the command line). Seen on upstream's phone with the hardened configuration (2026-12-20), with the driver as upstream has it now, here patch 0186 with 0195 (the bank on the 32 kHz clock, started, then the value written): the LED lit blue while the camera was in use and went dark when the camera closed; the LED screen of the hardware test app set red, green, blue and white directly, each as named; and the lights were also right on a boot where BB10 handed over with its LED off. A green blink for a notification with the screen off was seen once, on an earlier build of the same driver. What had kept the LED dark, found on that phone with a debugging kernel's raw register files: the banks light on the 32 kHz clock (PMIC 0x140 = `40`) and stay dark with the 19.2 MHz clock BB10's driver sets (`6A`), and a value lights only when it is written while the bank runs; why the fast clock does not reach the LPG after the handoff is not known. The values at full are red `36`, green `26`, blue `26`, close to white together by eye; the period of the PWM is not established. Not seen on a phone: the LED going dark at a restart, and BB10's LED after a restart into BB10. The attention and battery lights were not recorded. The lights HAL of upstream's 12L tree (`lights/`) shows on the one LED, in this order, the camera and microphone light, the notification light (blinking as the framework asks), the attention light and the battery light, and LineageOS is told of an RGB notification and battery light that can blink. The host test covers the HAL's choice among the four and what it writes. `kernel/msm8960/README.md` has the registers ([#26](https://github.com/meowingwhitey/bb2droid/issues/26)) |
| LED while the camera or the microphone is in use | partly | device (camera, upstream's phone) | Upstream's 12L tree: the Q20 keys app, which now stays running, is told by the system when any app's use of the camera or the microphone starts and ends and asks the lights HAL for a steady light that takes the LED over until the use ends: blue for the camera, magenta for the microphone, white for both. Seen on upstream's phone with the hardened configuration (2026-12-20): blue while the camera was in use, dark when the camera closed. Not seen: magenta for the microphone. White for both, and the two rows of the app that switch each light off (`persist.q20.led.camera`, `persist.q20.led.mic`), were not recorded. A phone call lights nothing. Needs the LED itself (the row above) |

## Audio and camera

| Feature | State | Observed | Notes |
|---|---|---|---|
| Speaker, earpiece, microphone | working | device | Speaker and microphone: see the README. Earpiece: the voice of a call, on this fork's phone since 2026-12-28 (kernel 0169-0172, the CAF HAL's voice patches, `q20_audio_voice=on`) |
| Headset jack and detection | not working | | |
| Camera, flash | working | device, host test | Fork, Android 11, since 0.3.8: both cameras give a preview, photos and video in the camera app (Snap), with the flash (on the phone since 2026-12-24, rear OV8835, front MT9D015). Up to 0.3.8 the rear one focuses only when the picture is touched, and its photos have 6 megapixels; since 0.3.9 it focuses by itself and takes all 8 (on the phone on 2026-12-25). What is missing is in [camera.md](hardware/camera.md). The torch works (README). On upstream's phone (12L tree, `dev` images with the test kernel and `q20_cam=v4l2`) the stock camera app now has a layout for a square window and keys (Space, Enter and the trackpad click as shutter, trackpad up and down zoom, G opens the filmstrip, the filmstrip's buttons take no key focus), seen on 2026-12-18 with kernel patch 0197 (upstream 0152): the preview fills the width with the shutter bar below; Space, Enter, the trackpad click and a tap each saved a picture; trackpad right no longer slides into the filmstrip and G opens it; the zoom on trackpad up and down was not checked by eye. The rear camera's capture node reported the wrong Bayer order (GBRG), so red objects were blue in the preview; with GRBG (kernel patch 0194, upstream's change to its 0112, here 0157) red objects are red in the camera app's preview on that phone (2026-12-20). Stills were not checked for it. Five open and close cycles delivered frames each time with no `alloc_contig_range` failure. Two states BB10 can hand over (the RPM request word of L16 at 0; PLL2 left running) made the camera unusable on that day, one with a kernel panic; patch 0197 (upstream 0152) handles both, and neither has occurred again, so those two paths have not run on a phone |

## Android system

| Feature | State | Observed | Notes |
|---|---|---|---|
| SELinux | partly | device | Permissive with `default.json` and `development.json`. Enforcing from boot with `hardened.json`, with the device policy and its domains for the project's helpers: seen on one phone (2026-12-18), and on 2026-12-19 with no domain of that policy permissive by declaration ([security.md](security.md), "Moving to enforcing" and "The hardened configuration"). The build ignores neverallow checks |
| Verified boot | not working | | None. The boot state is reported as `orange` |
| Stopping and restarting services (`stop`, `restart`, `ctl.stop`, shutdown's kill of services, the kill of an app's process group) | untested | device (at run time only), host test | Upstream's 12L tree only; the Android 11 tree does not have the mount. Did nothing on every 12L image built before this change: Android 12L finds the processes through cgroup v2, which the 3.4 kernel lacks. `init.classic.rc` now mounts a cgroup v1 hierarchy in its place at `early-init`. The same mount typed into a root shell after boot made `stop` and `start` of a service started after it work (2026-12-17, permissive). The mount from init, a boot with it, apps' groups, enforcing mode and shutdown have not run on a phone |
| Build type | | | `userdebug`. `dev` images are signed with the public AOSP test keys; `standard` images with the builder's own keys, which the build requires. No `standard` image has been built yet |
| Google apps (MindTheGapps) | untested | device (earlier builds) | Sign-in, Play Store and app installs worked, and the account survived restarts. Off by default; you supply the package. One of the two release folders now assembled carries them ("Release assembly" below) |
| Third-party messaging apps | untested | device (start only) | Apps install and start. Message delivery and push notifications were not confirmed |
| Hardware test app | working | device | `tools/hwtest-app`, in every image of both flavours as `/system/system_ext/priv-app/Q20HwTest`, built by the Android build. A privileged app for the one permission with which its LED screen sets the LED directly (`CONTROL_DEVICE_LIGHTS`). Seen on one phone (2026-12-20): that screen set red, green, blue and white directly, which only the copy the Android build makes, with the permission, can do. The other screens were run on a phone as a separately installed APK |

## Builds and tests

| Item | State | Notes |
|---|---|---|
| BB10-side programs build | working | Built twice from empty output folders with identical results |
| Kernel builds, three configurations | working | Building twice, in separate build folders, gave identical output for each of the three, on one host |
| Host tests | working | All pass on the maintainer's host. The `tzwdt-state` test needs three stock files from your own phone and is skipped without them |
| Android build from this tree | partly | Incremental builds only, on a source checkout made before the rename. Images from such a build booted to the setup wizard on one phone. Later `dev` builds with the flavour definition, signed through the key-folder path with the public AOSP test keys (`BB2DROID_SIGNING_KEYS=aosp-test`), wrote their build record; on this fork's phone those images have not been booted. `dev` images in a release made by `tools/release/assemble.py` have booted on upstream's phone: the hardened configuration (2026-12-18) and, signed with keys made by `android/build/make-keys.py`, a first installation (2026-12-19). A fresh sync and a clean build have not been run |
| `standard` image (own keys, plain ramdisk, no USB root shell, no logcat copy, stock lock screen and setup wizard) | untested | Not built yet. Its rules are enforced by the build and by `tools/release/assemble.py` and checked by host tests only. `default.json` and `default-emmc.json` meet its rules for the command line since 2026-12-11. It can be signed with own keys or, as a release that says so, with the public AOSP test keys ([security.md](security.md), item 1 of the minimum bar) |
| Docker images from the Dockerfiles in this tree | untested | |
| Installer | partly | `installer/bb2droid`. On one phone: an installation as an update of an existing card (`dev` flavour), then a handoff and an Android boot to the setup wizard; a first installation through the installer's window (`gui`, which runs `go`; 2026-12-19, a `dev` release with `hardened.json`), in which the card was written from the release and the phone's own firmware files, the Boot Chooser app was installed and Android started and booted to the launcher; and, twice on that day, an `install` of a newer release over that installation, which wrote only the 61 MiB that had changed and kept the Android user data. While the card was written the USB link dropped when BB10's screen locked; the same command with `--break-lock` went on. Not run on a phone: the window as corrected after that run, the path on which the installer starts BB10's installer daemon itself, and the `standard` flavour. Uninstalling has run once on that phone (an earlier installer version) |
| Release assembly | working | `tools/release/assemble.py` makes the installer's release folder from build outputs; host test. With today's inputs only a `dev` folder can be made: a `standard` one needs a `standard` image with its build record and a boot configuration without the refused switches. The release folders are now assembled from the test kernel built with `hardened.config`, `hardened.json` and the plain ramdisk, with Google apps from the maintainer's own package (not for publication); that is the form that runs on the phone. A folder without Google apps from the present sources has not been booted on a phone: the first one assembled on 2026-12-20 still held the Google apps of the build before it, because the product output had not been cleaned, and `release-info.txt` said so (`not_for_publication=Google apps`) |
| Released images | | None yet |

## Known defects, in one list

1. Android writes the success marker only when it holds the phone's marker key. The installer
   leaves the key in the card's firmware area and Android takes it from there at boot, seen on
   one phone. Automatic start (an option, with the chooser dialog at boot) has still not been
   verified end to end; without a success marker it disables itself after two launches ([#3](https://github.com/meowingwhitey/bb2droid/issues/3); unattended start:
   [#4](https://github.com/meowingwhitey/bb2droid/issues/4)).
2. A handoff with the screen off leaves the panel dark
   ([#7](https://github.com/meowingwhitey/bb2droid/issues/7)).
3. Only the test kernel configuration has booted Android. It has `/dev/mem`, a built-in root
   shell for the case that no ramdisk is passed, and the input event log. Built with the
   fragment `kernel/msm8960/hardened.config` it has no `/dev/mem` and no input event log, and
   one phone has booted it that way (2026-12-18; on 2026-12-19 also without the built-in
   ramdisk and its shell). The release
   configuration `q20_android_defconfig` has the same drivers without them and is the boot bundle
   script's default, but has not been booted on a phone
   ([#13](https://github.com/meowingwhitey/bb2droid/issues/13),
   [#14](https://github.com/meowingwhitey/bb2droid/issues/14)). Both have proprietary microcode
   built in ([#15](https://github.com/meowingwhitey/bb2droid/issues/15),
   [#16](https://github.com/meowingwhitey/bb2droid/issues/16)).
4. Every boot but those of the hardened configuration used the debug ramdisk. The ramdisk tool
   now makes the plain ramdisk by default; one phone has booted with it, with `hardened.json`
   (2026-12-18, 2026-12-19, 2026-12-20)
   ([#31](https://github.com/meowingwhitey/bb2droid/issues/31)).
5. Charging is not controlled by Linux
   ([#24](https://github.com/meowingwhitey/bb2droid/issues/24)).
6. No suspend ([#23](https://github.com/meowingwhitey/bb2droid/issues/23)).
7. Thermal sensors are uncalibrated
   ([#25](https://github.com/meowingwhitey/bb2droid/issues/25)).
8. Swipe lock is unavailable in `dev` images; `standard` images keep the stock lock screen, not
   verified on a phone ([#45](https://github.com/meowingwhitey/bb2droid/issues/45)).
9. Sensor orientation is not verified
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
12. After a handoff BB10 can say "memory card full". `df` shows the card's first partition at
    100 % with no files on it, and a write to it works: the space is not really used. Likely
    cause, by reading only: QNX is stopped with the partition mounted, and BB10 mounts it with
    `fsi=use,fat=lazy`, so the stored free count is stale at the next BB10 boot. No fix yet.
13. On an encrypted phone the start-up prompt has three times said "Decryption unsuccessful"
    after the right password (2026-12-19 once, 2026-12-20 twice, hardened configuration). The
    data was intact each time: do not press the reset button, restart and type the password
    again. A patch to vold is in the tree; whether it ends the fault is not known
    ([data-encryption.md](data-encryption.md)).
14. A launch can back out with CPU1 not parked (seen twice). After the second one the boot
    chooser's `go` process stayed and answered every new request "already running" until BB10
    was restarted. The repeat of such a launch has not run on a phone, and it is not known
    whether the present chooser can still be left in that state ("Handoff and boot").
15. Twice on 2026-12-20 a USB link needed the cable plugged in again: BB10's USB network
    right after a restart of BB10, and adb under Android. Not looked into.

The "not working" rows of the status table in the [README](../README.md) link their issues
there. Three "not working" rows of this page have no issue yet: display and GPU IOMMU, USB host
and verified boot.
