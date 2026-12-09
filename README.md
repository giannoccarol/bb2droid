<!-- SPDX-License-Identifier: Apache-2.0 -->
<!-- Copyright The bb2droid Authors -->

# bb2droid

> **This is a fork** of [meowingwhitey/bb2droid](https://github.com/meowingwhitey/bb2droid),
> maintained by giannoccarol. It adds installation on the internal storage (eMMC) and a
> desktop installer with a BB10-style interface for Linux and Windows: see [FORK.md](FORK.md).
> The status table merges the fork's results with upstream's. Everything else is upstream's
> work and upstream's text, credits included.

## Status

One table for the fork and upstream. "Seen with" says where a row was observed: **11/eMMC** is
the fork's Android 11 (LineageOS 18.1) from the internal storage, run on one Classic SQC100-1 with
BB10 10.3.3.3216 on 2026-12-08, installed with the desktop installer and started by the boot
chooser with the release kernel `q20_android_defconfig`; **12L/card** is upstream's Android 12L
(LineageOS 19.1) from the microSD card, observed with upstream's test kernel
`q20_android_test_defconfig`. How each row was observed: for 11/eMMC
[docs/emmc-install-guide.md](docs/emmc-install-guide.md),
[docs/android11-emmc-test.md](docs/android11-emmc-test.md) and [docs/boot-time.md](docs/boot-time.md);
for 12L/card [docs/status.md](docs/status.md).

| Feature | State | Seen with | Notes |
|---|---|---|---|
| Handoff from BB10 to Linux, both CPU cores | working | 11/eMMC, 12L/card | |
| AP, PMIC and TrustZone watchdogs serviced by Linux | working | 11/eMMC, 12L/card | |
| Release kernel `q20_android_defconfig` | working | 11/eMMC | Booted with the eMMC behind its write fence (patch 0084). The test kernel adds a root shell on the USB port, `/dev/mem` and logging of the first key and touch events ([docs/security.md](docs/security.md)) |
| Installation on the internal storage (installer and desktop installer) | working | 11/eMMC | Android's images are files in BB10's own data partition; BB10 is not changed. A second run changes nothing. On a phone whose app installer does not take the unsigned Boot Chooser app, `--without-app` |
| Installation on the microSD card | working | 12L/card | System, vendor and user data on the card |
| Internal storage (eMMC) | working | 11/eMMC | Only the extents of Android's image files are writable from Linux (`/proc/q20_emmc`, sealed at boot). Upstream does not use the eMMC at all |
| Android boots to the launcher | working | 11/eMMC, 12L/card | From the internal storage 100 s from the switch. From the card about one minute, about three on the first boot |
| Starting Android through the boot chooser | working | 11/eMMC, 12L/card | With its dialog at BB10's start or `boot-chooser.sh go`. AutoRoot's root comes back about 2 min 20 s after BB10 starts, and only then can the chooser ask. From the choice to the switch 2 min 24 s in the measured run; most of it is the wait for the TrustZone watchdog's pet, 0 to 8 minutes depending on when it comes, 4 on average. The map of the image files is checked before the start and right before the switch |
| Automatic start at power-on | partly | 11/eMMC, 12L/card | Android does not write the success marker yet, so the automatic start stops after two attempts ([#3](https://github.com/meowingwhitey/bb2droid/issues/3), [#4](https://github.com/meowingwhitey/bb2droid/issues/4)) |
| Return to BB10 | working | 11/eMMC, 12L/card | By restarting Android. Power-off from Android is untested ([#9](https://github.com/meowingwhitey/bb2droid/issues/9)) |
| Display, backlight, boot picture | working | 11/eMMC, 12L/card | The screen must be on at the handoff ([#7](https://github.com/meowingwhitey/bb2droid/issues/7)); the boot chooser lights it itself before the switch |
| GPU (Adreno 225) | working | 11/eMMC, 12L/card | 60 Hz. Needs the proprietary driver, which you fetch yourself. Software rendering without it |
| Touch screen, keyboard, trackpad, keyboard light | working | 11/eMMC, 12L/card | Every hardware key tried by hand with Android 11. The end key goes to the home screen, as on BB10 (the default since 2026-12-09). A touch on the screen lights the keyboard as a key does (patch 0115, not yet tried on a phone) |
| Quick Settings tiles that open an app | working | 11/eMMC | System UI used to stop on every such tap; a SystemUI patch creates the assist manager on the main thread (`android/patches/frameworks_base-q20-assist-manager-on-the-main-thread.patch`) |
| Media codecs (stock browser, WebView, players) | working | 11/eMMC | The codec list was empty because the OMX service was not declared in the VINTF manifest (`manifest.xml` declares it now), and the Codec2 software decoders could not allocate buffers from the 3.4 kernel's ION (`vendor.prop` takes them from shared memory instead) |
| Wi-Fi | working | 11/eMMC, 12L/card | Needs firmware from your own phone, which the installer copies. With Android 11 the driver is up and scanning; joining a network not yet tried there |
| Bluetooth | working | 11/eMMC, 12L/card | On, off and pairing tried by hand with Android 11. Audio over Bluetooth untested ([#60](https://github.com/meowingwhitey/bb2droid/issues/60)) |
| Vibration | working | 12L/card | |
| Sensors | partly | 12L/card | Values are reported. Orientation and proximity threshold are not calibrated; holster sensor untested ([#44](https://github.com/meowingwhitey/bb2droid/issues/44)) |
| Battery level, voltage, temperature | working | 12L/card | Read-out only |
| Charging control | not working | 12L/card | The charger runs on the limits BB10 left in the PMIC. Linux applies no temperature limits ([#24](https://github.com/meowingwhitey/bb2droid/issues/24)) |
| Thermal read-out | partly | 12L/card | Sensor values are uncalibrated ([#25](https://github.com/meowingwhitey/bb2droid/issues/25)) |
| microSD with Android 11 | untested | | |
| USB | partly | 11/eMMC, 12L/card | The development serial shell works. Turning on USB debugging (adb) in Android 11's developer options restarted the phone into BB10, not yet looked into. MTP untested ([#37](https://github.com/meowingwhitey/bb2droid/issues/37), [#29](https://github.com/meowingwhitey/bb2droid/issues/29)) |
| Lock screen | working | 11/eMMC, 12L/card | Swipe lock tried with Android 11. PIN and password observed on 12L ([#45](https://github.com/meowingwhitey/bb2droid/issues/45)) |
| Suspend | not working | 12L/card | The kernel is held awake. The power key turns the screen off only ([#23](https://github.com/meowingwhitey/bb2droid/issues/23)) |
| Speaker | working | 11/eMMC | Ringtones and media heard from the speaker, with the test kernel `q20_android_test_defconfig` (upstream's audio patches 0099-0113 and the capture fix 0114) and the CAF audio HAL of a `dev` build. The release kernel has no sound card yet ([#40](https://github.com/meowingwhitey/bb2droid/issues/40)) |
| Microphone | working | 11/eMMC | A five-second recording in the Q20 Hardware Test app played back recognisably, with the same test kernel and HAL ([#41](https://github.com/meowingwhitey/bb2droid/issues/41)) |
| Earpiece, headset | not working | 11/eMMC, 12L/card | No path for the earpiece yet; the headset chip is only read ([docs/hardware/audio.md](docs/hardware/audio.md)) |
| Calls, SMS, mobile data | not working | 12L/card | BB10 starts the modem and it keeps running after the handoff, but Linux does not talk to it. No telephony in the build ([#42](https://github.com/meowingwhitey/bb2droid/issues/42)) |
| GPS | not working | 12L/card | Depends on the modem ([#42](https://github.com/meowingwhitey/bb2droid/issues/42)) |
| Camera, flash | not working | 12L/card | ([#43](https://github.com/meowingwhitey/bb2droid/issues/43)) |
| Notification LED | not working | 12L/card | ([#26](https://github.com/meowingwhitey/bb2droid/issues/26)) |
| NFC, FM radio, video out | untested | | No support written |
| SELinux enforcing | not working | 11/eMMC, 12L/card | Permissive ([#35](https://github.com/meowingwhitey/bb2droid/issues/35)) |
| Encryption of user data | not working | 11/eMMC, 12L/card | `/data` is plain ext4, on the card or in its image file ([#38](https://github.com/meowingwhitey/bb2droid/issues/38)) |
| Google apps | untested | | Optional, from a package you supply. Worked in earlier upstream builds |

The work towards the remaining items is in [FORK.md](FORK.md), "Roadmap", and `docs/hardware/`:
built and host-tested, not yet run on a phone.

bb2droid runs Android 12L (LineageOS 19.1, 32-bit ARM) natively on the BlackBerry Classic. The
phone still boots BlackBerry 10 from its internal storage. A loader running under BB10 then stops
QNX and hands the CPU to a Linux 3.4 kernel, and Android starts from a microSD card. This is called
the handoff. Nothing is flashed: the boot chain, the firmware and BB10 itself stay as they are, and
a restart, or a forced reset if Android hangs, brings BB10 back.

How it works: [docs/architecture.md](docs/architecture.md).

## Supported devices

| Device | Firmware | State |
|---|---|---|
| BlackBerry Classic (Q20), model SQC100-1 | BB10 10.3.3.3216 | Supported. The only device this has run on |
| Other Classic models, other firmware versions | | Not supported, not tested. Several values are tied to this exact firmware build |
| Other BB10 phones (Q10, Z10, Z30, Passport, …) | | Not supported. The repository layout is prepared for more devices: see the [porting checklist](docs/porting.md) |

## Risks

Read this before you do anything to a phone.

- **You can lose the phone.** The handoff runs privileged code on hardware it was not made for.
  The project writes nothing to the boot areas, the OS partitions or the modem calibration data.
  It has run on one phone only, which is no guarantee for yours. Rooting the phone, which this
  project requires and does not do for you, reflashes the OS image and carries its own risk.
- **You will lose data.** Rooting with AutoRoot wipes the phone. The microSD card is erased and
  repartitioned. BB10 can no longer use the card for its own files while it holds Android.
- **Charging is not managed by Android.** Linux does not control the charger and applies no
  battery temperature limits. Do not leave the phone charging unattended while it runs Android.
- **Security is weak, on both sides.** A phone rooted with AutoRoot lets any BB10 app become
  root, and it stays that way. The Android image is a `userdebug` build, SELinux is permissive,
  and user data on the card is not encrypted. `dev` images are signed with the public AOSP test
  keys; a `standard` image, signed with the builder's own keys, has not been built yet. The
  development boot configuration opens a root shell on the USB port without authentication. See
  [docs/security.md](docs/security.md).
- **Not reversible by this project:** rooting. Returning to an unrooted phone means reflashing
  stock firmware, which this project does not automate and has not tried. What bb2droid itself
  places on the phone can be removed again: [docs/removal.md](docs/removal.md).
- **No calls.** While Android runs, the phone cannot make or receive calls, emergency calls
  included.

## Getting started

- Installing: [docs/install.md](docs/install.md). An installer exists (`installer/bb2droid`). It
  is tested against a fake phone; on one phone it has run once, as an update of an existing
  card, followed by a handoff and an Android boot to the setup wizard, and removal
  (`installer/bb2droid uninstall`) has run once on that phone. A first installation onto a card
  without the layout has not been run on a device yet.
- Building from source: [docs/building.md](docs/building.md).

## Project state

Pre-release. The repository is public; no release has been published yet, so there are no
images to download. On one phone, once, the installer has installed bb2droid and the phone has
gone through the handoff and booted Android to the setup wizard
([docs/install.md](docs/install.md) says which steps have run on a device). Uninstalling has run
once on that phone, with an earlier version of the installer (before the firmware area and the
hook failsafe were added). The BB10-side programs and the kernel build and pass their host tests.
The Android images that ran in that boot were built from this tree with the documented scripts, as an
incremental build on a source checkout made before the rename; a fresh sync and clean build has
not been run. Built and tested on the computer only, never run on a phone: the release kernel
configuration, the `standard` image flavour with its signing path and plain ramdisk, the
autostart hook's boot-loop failsafe, the Wi-Fi and Bluetooth files taken from the card's firmware
area, Bluetooth in the default build, and the test kernel's audio codec probe. The first release
will be `v0.1.0`.

## Repository layout

| Path | Contents |
|---|---|
| `bb10/` | What runs under BB10: the loader, the payload, the boot chooser and its app, the autostart hook, helper tools |
| `kernel/msm8960/` | The Linux 3.4 kernel as a pinned base commit plus a patch series, with its build and checks |
| `android/` | The LineageOS 19.1 build environment, manifests, carried patches, ramdisk tool, and a host test of the flavours (`android/hosttest/`) |
| `devices/classic/` | Everything specific to the Classic: Android device tree, BB10-side profile, boot configurations, hardware tables, and `android/flavours.json`, the definition of the `standard` and `dev` flavours that the Android build and the release assembly read |
| `devices/_template/` | Skeleton for another device |
| `installer/` | The installer and uninstaller (`installer/bb2droid`), run on a computer; `installer/sdcard/` holds the card layout and write plan |
| `tools/release/` | Release assembly: checks finished build outputs and makes the folder the installer installs from |
| `tools/perf/` | Performance measurements on a phone (boot, app launch, scrolling, memory, CPU, battery) and the computer-side summaries. Developer tool, not supported |
| `tools/` (other folders) | Developer tools. Not needed to run Android, not supported |
| `artwork/` | The boot picture and its generators |
| `docs/` | Documentation |
| `LICENSES/` | Licence texts |

Build inputs that cannot be redistributed live in a git-ignored `local/` folder that you fill
yourself; [docs/building.md](docs/building.md) lists them.

## Licence

- The project's own code, scripts and documentation, and the Android device tree: Apache-2.0.
- The kernel patch series in `kernel/msm8960/patches/`: GPL-2.0-only.
- A patch against another project (`android/patches/`) is under that project's licence.
- Files adapted from other work keep their original notices.

Every source file carries an SPDX identifier or the notice of the work it was adapted from. See
[LICENSE](LICENSE), [LICENSES/](LICENSES/), [NOTICE](NOTICE) and
[THIRD-PARTY-NOTICES.md](THIRD-PARTY-NOTICES.md). The repository contains no BlackBerry firmware,
no GPU driver, no Wi-Fi or Bluetooth firmware and no Google apps.

## Unofficial project

bb2droid is an independent, unofficial project. It is not affiliated with, endorsed by or
supported by BlackBerry Limited, the LineageOS project, Google LLC or Qualcomm. It comes with no
warranty; you use it at your own risk.

BlackBerry and BlackBerry Classic are trademarks of BlackBerry Limited. Android is a trademark of
Google LLC. LineageOS is a trademark of LineageOS LLC. Qualcomm and Adreno are trademarks of
Qualcomm Incorporated. Linux is a trademark of Linus Torvalds. QNX is a trademark of BlackBerry
Limited. All other names belong to their owners and are used here only to identify the hardware
and software involved.

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md). Report security problems as described in
[SECURITY.md](SECURITY.md), not in public issues.

## Credits & Acknowledgements

bb2droid stands on the work of many others. Thank you to:

**Foundations**

- **The Android Open Source Project** – the operating system, and the gralloc module the
  Classic's graphics buffer modules are adapted from.
- **LineageOS** – LineageOS 19.1, and the kernel base tree
  [`LineageOS/android_kernel_sony_msm8x60`](https://github.com/LineageOS/android_kernel_sony_msm8x60).
- **LineageOS-UL** – the forks that keep Android 12L running on a 3.4 kernel without eBPF, and
  the base manifest this build syncs from.
- **The Linux kernel community, Qualcomm / Code Aurora Forum and Sony** – Linux 3.4 and the
  MSM8960 platform, PMIC, display, kgsl and bcmdhd drivers the Classic board support builds on.
- **followmsi** – the MSM8960 display, audio and media HALs for LineageOS 19.1 used by this build,
  and the Nexus 7 (flo) trees that served as the reference for a 3.4-kernel device on 12L.

**Authors of carried Android patches**

- **Roman Stratiienko** – the two `frameworks/base` changes that turn off the stretch overscroll
  and the patterned ripple, effects an Adreno 225 cannot afford.
- **Masahiro Yamada** – the kbuild change that creates the kernel output directory, without
  which the Android build cannot build a 3.4 kernel.
- **Duy Truong** – bracket checking in `SQLiteTokenizer`, needed by current LineageOS providers.
- **Danny Lin** – the app signature spoofing change (forward-ported from work by gudenau). It is
  carried here only so that the build can take it out again.

**BlackBerry 10 groundwork**

- **AutoRoot ([bb10.root.sx](https://bb10.root.sx))** – root access on BB10, which everything
  here starts from, and its add-on start mechanism that the boot chooser uses.
- **[`bb10mt`](https://github.com/bb10root/bb10mt)** – the flashing tool used to root the phone.
- **Preservers of the BlackBerry 10 Native SDK** – the SDK is no longer offered by its maker; the
  BB10-side programs are built against its headers and libraries.

**Binaries and assets** (none are in this repository)

- **Qualcomm** – the Adreno 225 user-space driver and microcode.
- **AdrianDC** – the public Sony vendor repository from which the driver is fetched at pinned
  commits.
- **linux-firmware** – the two Adreno 225 microcode files built into the kernel, with redistribution terms.
- **MindTheGapps** – the optional Google apps package.
- **AuroraOSS** – [Aurora Store](https://gitlab.com/AuroraOSS/AuroraStore) (GPL-3.0), the app store
  the fork's Android 11 image carries; its official release APK is fetched at build time.
- **The DejaVu fonts project, Bitstream and Tavmjong Bah** – the typeface the boot chooser app's
  bitmap font is rendered from.
- **Google** – the Android robot in the boot picture and the app icon. The Android robot is
  reproduced or modified from work created and shared by Google and used according to terms
  described in the Creative Commons 3.0 Attribution License.

**Tools**

- **iw (Johannes Berg and contributors), libnl, wpa_supplicant (Jouni Malinen and
  contributors)** – the Wi-Fi diagnostics ramdisk.
- **BusyBox** – the shell of the test kernel's built-in ramdisk.
- **The Android NDK (LLVM/clang), GNU binutils and GCC 4.9** – the toolchains: clang compiles the
  BB10-side programs, binutils links them, GCC builds the kernel.
- **Unicorn** – the CPU emulator that runs the loader's and the payload's machine code in the
  host tests. **Pillow** – font and picture generation.

**Knowledge**

- **stanw47, *Blackberry-Classic-Research*** – public notes on the Classic's hardware and BB10
  internals.
- **BBAndroids, balika011 and Guizmox** – LineageOS on the BlackBerry Passport: proof that BB10
  hardware can run Android natively.
- **xerpi (vita-baremetal-loader), fail0verflow (ps4-kexec), linux-3ds, linux-wiiu, the
  kexec-hardboot authors, Open Surface RT and mainline4lumia** – prior art in leaving a vendor
  operating system for Linux. No code was taken.
- **aimindseye (SableOS for the Zinwa Q25)** – the idea of scroll keys in the key character map,
  re-implemented here.
- **Solder Party** – the BBQ20KBD schematics, a reference for the keyboard module.
- **Maintainers of 3.4-kernel device trees on Android 12L** (Samsung klte and jf, HTC and Sony
  MSM8960 devices, Exynos 4412 devices) and **phhusson** – configuration choices for old kernels.
- **postmarketOS and the mainline MSM8960 and freedreno developers** – the state of mainline
  support for this SoC and GPU.
- **CrackBerry and XDA forum members** – threads on BB10 firmware and failure modes that shaped
  this project's safety rules.

Licences and required notices of third-party components are in
[THIRD-PARTY-NOTICES.md](THIRD-PARTY-NOTICES.md).
