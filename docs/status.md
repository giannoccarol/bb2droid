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

Two rows fall outside these four. "not used" (the internal eMMC) marks something left out by
design. A row with an empty state cell states a fact and is not a feature.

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
   constants and in the build ID. The current tree has not run on a phone, and the Android
   images have not been rebuilt from it.

The rows marked working were observed with the kernel built from `q20_android_test_defconfig`
and the command line that is now `devices/classic/boot/development.json`. That is a development
kernel: it opens a root shell on the USB port when it is started without a ramdisk, and it has
the GPU microcode built in ([security.md](security.md)). `bb10/loader/make-boot-bundle.sh` takes
another configuration, `q20_android_defconfig`, unless it is told otherwise.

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
| Start from the phone with the boot chooser app | working | device, host test | The chooser's logic runs against a fake phone tree in the host tests |
| Chooser dialog at boot, with countdown | partly | device (dialog), host test | Automatic start has not been verified end to end. Android does not write the success marker, so after two launches the chooser stops starting Android by itself and only asks |
| Marker files between Android and the boot chooser | not working | host test (BB10 side) | The BB10 side is implemented. Nothing in the Android image writes or reads the markers |
| Return to BB10 by restarting Android | working | device | A restart is a watchdog reset |
| Power-off from Android | untested | not verified | |
| Handoff with the screen off | not working | device | The framebuffer registers but the panel stays dark. The boot chooser wakes the screen before the launch |
| The wait before a launch | partly | device | The boot chooser waits for the stock TrustZone watchdog pet, up to one or two periods of eight minutes |
| Boot with `devices/classic/boot/default.json` | untested | not verified | No phone has been booted without the USB serial shell switch |
| Boot with a non-debug ramdisk (`--no-debug`) | untested | not verified | |

## Display and graphics

| Feature | State | Observed | Notes |
|---|---|---|---|
| Panel (720×720, DSI command mode) | working | device | Taken over as BB10 left it; no panel reset |
| Page flipping at 60 Hz | working | device | |
| Backlight | working | device | Through the lights HAL |
| GPU rendering (Adreno 225) | working | device | With the proprietary user-space driver, which is not in this repository, and microcode built into the test kernel. Per-process GPU page tables are on. GPU clock 192 MHz |
| Software rendering | working | device | The fallback without the driver. Slow |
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
| Lock screen | partly | device | PIN and password work. Swipe lock is switched off by a device overlay and cannot be chosen |

## Connectivity

| Feature | State | Observed | Notes |
|---|---|---|---|
| Wi-Fi (BCM4334) | working | device | Association, DHCP, DNS, HTTP. Needs firmware and calibration data from your own phone. Uses a locally administered address generated on the phone. Regulatory power limits and LTE coexistence are not configured. The driver is a debug build and the supplicant logs verbosely |
| Wi-Fi tethering | untested | not verified | Out of scope so far |
| Bluetooth (BCM4334, UART) | partly | device | On/off and use observed. Not in the default build (`Q20_WITH_BLUETOOTH=true`). Needs a firmware patch file from your own phone |
| Bluetooth audio | untested | not verified | The A2DP software path is configured. There is no other audio |
| USB serial shell | working | device | Development boot configuration only. Root, no authentication |
| adb, MTP | untested | not verified | The init rules exist. Never used with the USB serial switch off |
| USB host | not working | not verified | |
| Mobile network: calls, SMS, data | not working | | The modem is not started. No telephony in the build |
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
| Suspend | not working | | The kernel holds a wakelock and refuses suspend. The power key turns the screen off and locks |

## Storage

| Feature | State | Observed | Notes |
|---|---|---|---|
| microSD: system, vendor, user data | working | device | DMA transfers with a fallback to programmed I/O. User data persists across boots |
| Encryption of user data | not working | | Plain ext4. The kernel has no support for file-based encryption |
| Internal eMMC | not used | | By design, not a defect. The controller is never registered |
| Card written through a card reader on the Mac | untested | host test | The layout and plan code have a self-test. The phone's card was written through BB10 |
| Card written through BB10 over SSH | working | device | |
| TRIM / discard | untested | not verified | |

## Sensors and feedback

| Feature | State | Observed | Notes |
|---|---|---|---|
| Accelerometer, gyroscope, magnetometer | partly | device | Values move. Axis orientation is not verified |
| Light, proximity | partly | device | Values move. The proximity threshold is not calibrated |
| Holster (hall) switch | untested | not verified | The input device registers |
| Vibration | working | device | |
| Notification LED | not working | | No kernel driver in the series |

## Audio and camera

| Feature | State | Observed | Notes |
|---|---|---|---|
| Speaker, earpiece, microphone | not working | | A stub audio HAL is installed so that the system starts. No codec driver |
| Headset jack and detection | not working | | |
| Camera, flash | not working | | |

## Android system

| Feature | State | Observed | Notes |
|---|---|---|---|
| SELinux | not working | device | Permissive. The build ignores neverallow checks |
| Verified boot | not working | | None. The boot state is reported as `orange` |
| Build type | | | `userdebug`, signed with the public test keys |
| Google apps (MindTheGapps) | untested | device (earlier builds) | Sign-in, Play Store and app installs worked, and the account survived restarts. Off by default; you supply the package |
| Third-party messaging apps | untested | device (start only) | Apps install and start. Message delivery and push notifications were not confirmed |
| Hardware test app | working | device | A developer tool, `tools/hwtest-app`. Not in the default image |

## Builds and tests

| Item | State | Notes |
|---|---|---|
| BB10-side programs build | working | Built twice from empty output folders with identical results |
| Kernel builds, three configurations | working | Building twice gave identical output for `q20_defconfig`. Not checked for the two Android configurations |
| Host tests | working | All pass on the maintainer's host. The `tzwdt-state` test needs three stock files from your own phone and is skipped without them |
| Android build from this tree | untested | Not re-run since the tree was reorganised |
| Docker images from the Dockerfiles in this tree | untested | |
| Installer | not working | Does not exist yet |
| Released images | | None yet |

## Known defects, in one list

1. The Android side of the card markers is missing, so automatic start disables itself after two
   launches.
2. A handoff with the screen off leaves the panel dark.
3. Only the test kernel configuration boots Android. It has `/dev/mem`, a built-in root shell
   for the case that no ramdisk is passed, and proprietary microcode built in.
4. The default ramdisk tool output is a debug ramdisk.
5. Charging is not controlled by Linux.
6. No suspend.
7. Thermal sensors are uncalibrated.
8. Swipe lock is unavailable.
9. Sensor orientation and proximity threshold are uncalibrated.
10. The boot chooser needs `/var/rootdata` protected by hand and the autostart hook placed by
    hand.
11. The first kernel log lines record key presses and touch coordinates.

Each of these, and each "not working" row, is meant to have an issue in the tracker.
